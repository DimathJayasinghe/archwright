<!-- scenario: S-21 | agent: claude | variant: skill | run: 1
     date: 2026-12-02 | exit: 0 | seconds: 232 | skill: 6755f1f
     prompt: Our online course platform (Python API, PostgreSQL, Stripe for payments) needs a "gift a course"
feature: a buyer pays for a course, the recipient gets an email with a claim link, and the
recipient claims it into their account. Plan how this feature should work, from how the parts
communicate down to how each endpoint handles a request. -->

I'm designing this as a **Feature design** at standard depth. The answer assumes an existing Python monolith, PostgreSQL, Stripe Checkout and a background job runner. Labeled assumptions fill the gaps, and the three questions at the end list the defaults I chose.

**Summary**
- Stripe's signed webhook is the only thing that marks a gift as paid. The success-page redirect never does. The link email goes out after the database commit, through an outbox table and the worker.
- The claim link holds a 256-bit token in the URL fragment. The server stores only a hash of it. Claiming needs a logged-in account and a locked row update, so a gift can be claimed exactly once.
- No new infrastructure is needed. Peak load is about 0.03 gift requests per second, so you add one module, two tables and two jobs to what you already run.

Follows: Stripe webhook best practices (verify signature, deduplicate events, acknowledge fast), the Transactional Outbox pattern, Idempotency-Key for POST requests, OWASP guidance on secret tokens in URLs and on rate limiting, and a modular monolith.

## 1. Requirements served

```text
F1  Buyer picks a course, enters recipient email, name, optional message, optional send date
F2  Buyer pays the course price through Stripe; price is snapshotted at checkout
F3  After payment, recipient gets an email with a claim link (now, or at the chosen date)
F4  Recipient opens the link, sees course + sender + message, logs in or signs up, claims it
F5  Claim creates an enrollment in the recipient's account; a gift is claimable exactly once
F6  Buyer sees gift status, can resend or correct the recipient email until it is claimed
F7  Refunds and chargebacks invalidate an unclaimed gift or revoke a claimed enrollment

N1  Zero gifts paid-but-never-delivered: every paid gift reaches "delivered" or an alert
N2  Zero double claims, zero claims of unpaid or refunded gifts
N3  Immediate gifts: paid -> email accepted by provider in p95 < 5 min
N4  Claim endpoint p95 < 300 ms
N5  Claim link unguessable (>= 128 bits); links do not leak through logs or Referer headers

A1  ~1,000 paid orders/day today; gifts ~5% of orders; holiday peak 10x
A2  Existing purchases use Stripe Checkout and an orders table (inferred; see question 1)
A3  A background job runner and a transactional email provider already exist
A4  Gifts do not expire (some regions regulate gift-card expiry; see question 3)

Non-goals: gift cards with a cash balance, bundles of several courses, gifting a subscription,
sending one gift to several recipients, physical delivery.
```

**Napkin math**

```text
Gifts/day, normal : 1,000 orders x 5%            = 50/day
Gifts/day, peak   : 50 x 10                      = 500/day
Peak hour         : 500 x 20% in one hour        = 100/h = 100 / 3,600 = 0.03 per second
Stripe calls      : 1 session create per gift    = 0.03 per second
Emails            : 1 send + up to 2 reminders   = 1,500/day at peak
Storage           : 500 gifts/day x 365 x ~1 KB  = ~180 MB/yr even if every day were peak
-> Forces nothing new: one Postgres, the existing worker, polling the outbox every 5 s is enough.
   The hard parts are correctness (N1, N2) and abuse, not load.
```

## 2. Architecture and communication

```text
┌ Buyer browser                        ┌ Recipient browser
│ gift form, success page              │ claim page (token kept in URL #fragment)
└──────────────                        └──────────────
   │ C1 POST /gifts, GET /gifts/{id}      │ C7 POST /gift-claims/lookup, /redeem
   │    sync HTTPS                        │    sync HTTPS
   │ C3 pays on Stripe-hosted page ───────────────────────────────►┌ Stripe
   ▼                                      ▼                        │ Checkout, Radar
┌ Course API (existing Python monolith)                            └──────────
│ gifts module · payments module · enrollments module
│   ── C2 create Checkout Session, sync ──────────────────────────► Stripe
│   ◄─ C4 webhook checkout.session.*, charge.refunded, async ───── Stripe
└──────────────
   │ C5 SQL, one transaction per request, sync
   ▼
┌ PostgreSQL (existing)
│ orders, gifts, enrollments, stripe_events, outbox
└──────────────
   ▲ C6 poll outbox, FOR UPDATE SKIP LOCKED, async
┌ Worker (existing job runner)
│ gift email sender · payment reconciler · claim reminders
│   ── C8 reconciler fetches stale sessions, sync ────────────────► Stripe
└──────────────
   │ C9 send email, sync HTTPS
   ▼
┌ Email provider ── C10 bounce/complaint webhook, async ──► Course API
```

```text
#    From -> To            Style  Protocol    Timeout Retry           Idempotent by      On failure
C1   Buyer -> API          sync   HTTPS JSON  10 s    client 1x       Idempotency-Key    show error
C2   API -> Stripe         sync   HTTPS       8 s     2x, backoff     Stripe idem key    503, gift
                                                                      gift-checkout-{id}   stays pending
C3   Buyer -> Stripe       sync   redirect    -       user            Checkout session   abandoned
C4   Stripe -> API         async  webhook     2 s ack Stripe retries  stripe_events PK   non-2xx ->
                                                                      + signature          Stripe retries
C5   API -> Postgres       sync   SQL pool    2 s     none            transaction        503
C6   Worker -> Postgres    async  outbox poll 5 s     next poll       outbox row id      retry
C7   Recipient -> API      sync   HTTPS JSON  10 s    client 1x       natural (claimed   show error
                                                                      by same user = ok)
C8   Worker -> Stripe      sync   HTTPS       8 s     next run        read only          alert
C9   Worker -> Email       sync   HTTPS       5 s     5x backoff      gift_id:version    DLQ, alert
C10  Email -> API          async  webhook     2 s ack provider        provider event id  provider retries
```

There is no message broker. The outbox table plus the worker you already run covers 0.03 per second (D5).

## 3. Feature sheet

```text
Feature: Gift a course                                     requirements F1-F7, N1-N5
Actors     : buyer (create, pay, view, resend), recipient (view, claim), support (refund),
             Stripe (payment events), email provider (bounces)
Rules      : price snapshotted at checkout; paid only via webhook (D1); one claim per gift;
             claim needs a logged-in account, any email (D2); recipient may not already own
             the course; buyer may edit email only before claim; resend rotates the link
Data       : orders (existing, kind='gift'), gifts, enrollments UNIQUE(user_id, course_id),
             stripe_events(event_id PK), outbox
States     : see state diagram below
Endpoints  : POST /gifts, GET /gifts, GET /gifts/{id}, POST /gifts/{id}/resend,
             POST /webhooks/stripe, POST /webhooks/email,
             POST /gift-claims/lookup, POST /gift-claims/redeem
Events     : gift.paid, gift.resend, gift.claimed, gift.refunded (all via outbox)
Jobs       : gift email sender, payment reconciler (hourly), claim reminders (daily)
Edge cases : E1-E14 below
```

**Data model**

```sql
CREATE TABLE gifts (
  id                 uuid PRIMARY KEY,
  order_id           uuid NOT NULL UNIQUE REFERENCES orders(id),
  buyer_user_id      uuid NOT NULL REFERENCES users(id),
  course_id          uuid NOT NULL REFERENCES courses(id),
  recipient_email    citext NOT NULL,
  recipient_name     text   NOT NULL CHECK (length(recipient_name) <= 100),
  message            text            CHECK (length(message) <= 500),   -- plain text only
  deliver_at         timestamptz NOT NULL,                             -- UTC; now() if immediate
  status             text NOT NULL,          -- see state diagram
  amount_minor       bigint NOT NULL,        -- snapshot, e.g. cents
  currency           char(3) NOT NULL,
  stripe_session_id  text UNIQUE,
  token_version      int  NOT NULL DEFAULT 0,   -- D3: bump = old link dies
  token_hash         bytea UNIQUE,              -- sha256(token); NULL until paid
  delivered_at       timestamptz,
  claimed_by_user_id uuid REFERENCES users(id),
  claimed_at         timestamptz,
  created_at         timestamptz NOT NULL DEFAULT now(),
  updated_at         timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX gifts_buyer_idx   ON gifts (buyer_user_id, created_at DESC);
CREATE INDEX gifts_pending_idx ON gifts (created_at) WHERE status = 'pending_payment';

ALTER TABLE enrollments ADD COLUMN source  text NOT NULL DEFAULT 'purchase';  -- or 'gift'
ALTER TABLE enrollments ADD COLUMN gift_id uuid REFERENCES gifts(id);
-- enrollments must already have UNIQUE (user_id, course_id); add it if it does not.

CREATE TABLE stripe_events (event_id text PRIMARY KEY, type text, received_at timestamptz);
-- outbox: reuse the existing one if you have it; else (id, topic, payload jsonb,
-- available_at, attempts, done_at, last_error)
```

**State diagram (gifts.status)**

```text
                 C4 session.expired / async_payment_failed
 pending_payment ─────────────────────────────────────────► abandoned | payment_failed
       │ C4 checkout.session.completed (payment_status=paid)
       │    or async_payment_succeeded
       ▼
     paid ── email sender, provider 2xx ──► delivered ── POST /gift-claims/redeem ──► claimed
       │                                     │    ▲                                      │
       │                     C10 hard bounce │    │ POST /gifts/{id}/resend          C4 refund or
       │                                     ▼    │ (new email or same)              dispute lost
       │                               delivery_failed                                   ▼
       │                                     │                                        revoked
       └──── C4 charge.refunded ─────────────┴────────────────► refunded   (enrollment removed)
             (from paid, delivered, delivery_failed)
```

Each transition has exactly one cause. The success-page redirect causes no transition at all (D1).

## 4. Request flows

**Purchase and delivery**

```text
Buyer        API                 Postgres            Stripe            Worker      Email
  │ POST /gifts │                    │                  │                  │          │
  │────────────►│ BEGIN; insert order(pending), gift(pending_payment); COMMIT          │
  │             │───────────────────►│                  │                  │          │
  │             │ create Checkout Session (idem key gift-checkout-{id},    │          │
  │             │   metadata.gift_id, amount snapshot)  │                  │          │
  │             │──────────────────────────────────────►│                  │          │
  │             │ save session id    │                  │                  │          │
  │◄────────────│ 201 {checkout_url} │                  │                  │          │
  │ pays on Stripe page ───────────────────────────────►│                  │          │
  │◄─ redirect to /gifts/{id}/thanks (page polls GET /gifts/{id}) ─────────│          │
  │             │◄── webhook checkout.session.completed ─│                  │          │
  │             │ verify sig; BEGIN; insert event id; lock gift; paid;     │          │
  │             │ token_version=1, token_hash; outbox gift.paid; COMMIT    │          │
  │             │───────────────────►│                  │                  │          │
  │             │── 200 ────────────────────────────────►│                  │          │
  │             │                    │◄── poll outbox (deliver_at <= now) ─│          │
  │             │                    │                  │  derive token,   │          │
  │             │                    │                  │  send, key       │─────────►│
  │             │                    │                  │  gift_id:version │◄── 202 ──│
  │             │                    │◄── gift delivered; outbox done ─────│          │
```

**Claim**

```text
Recipient            Web app                     API                         Postgres
  │ open /gift#t=TOKEN │                          │                            │
  │───────────────────►│ read fragment, keep in sessionStorage, strip from URL │
  │                    │ POST /gift-claims/lookup {token}                      │
  │                    │─────────────────────────►│ sha256(token) -> gift      │
  │                    │◄─ course, sender, message, state=claimable ──────────│
  │ click "Claim"      │ not logged in -> login/signup, return to /gift        │
  │───────────────────►│ POST /gift-claims/redeem {token} (session cookie)     │
  │                    │─────────────────────────►│ BEGIN; lock gift; checks;  │
  │                    │                          │ insert enrollment; claimed;│
  │                    │                          │ outbox gift.claimed; COMMIT│
  │                    │                          │───────────────────────────►│
  │                    │◄─ 200 {course_url} ──────│                            │
  │◄── go to course ───│                          │                            │
```

## 5. Endpoint cards

```text
POST /gifts                                              F1, F2; D1, D4
Auth       : logged-in buyer with verified email (else 403 email_unverified)
Input      : header Idempotency-Key (required, uuid); body {course_id, recipient_email,
             recipient_name, message?, deliver_at?}; max 4 KB
Limits     : 10 gifts/h and 30/day per buyer; 3/day per recipient email; 429 + Retry-After
Steps      : 1 validate: email syntax; name <= 100; message <= 500, plain text, control
               chars stripped; deliver_at absent or within [now, now + 365 d]   -> 400
             2 idempotency lookup; if stored response exists, return it
             3 load course; must be published and giftable                    -> 404 / 409
               course_not_giftable; price + currency from the buyer's price list
             4 BEGIN
             5   insert order(kind='gift', status=pending, amount snapshot)
             6   insert gift(status=pending_payment, deliver_at = given or now())
             7   insert idempotency row (state=in_progress)
             8 COMMIT
             9 Stripe create Checkout Session (outside any transaction), Stripe idempotency
               key "gift-checkout-{gift_id}", metadata.gift_id, client_reference_id =
               order_id, price_data = snapshot, success_url /gifts/{id}/thanks,
               cancel_url /courses/{slug}                -> timeout/5xx: retry 2x, then 503
            10 UPDATE gifts SET stripe_session_id; store response under idempotency key
Response   : 201 {gift_id, checkout_url}
Side effects: none; nothing is emailed until the webhook says paid
Errors     : 400, 401, 403 email_unverified, 404 course, 409 course_not_giftable, 429, 503
Retry safe : yes. Same Idempotency-Key -> same gift row -> same Stripe key -> same session
Budget     : p95 < 1.5 s (dominated by Stripe, ~1 call)
Observe    : gift_id, course_id, outcome; metric gifts_created{outcome}
```

```text
POST /webhooks/stripe                                    F2, F7, N1; D1
Auth       : Stripe-Signature over the RAW body with the endpoint secret; 5 min tolerance
             -> 400 on failure (never parse JSON before verifying)
Steps      : 1 verify signature
             2 BEGIN
             3 INSERT INTO stripe_events(event_id) ON CONFLICT DO NOTHING;
               0 rows -> COMMIT, return 200 (duplicate delivery)
             4 dispatch on type:
               checkout.session.completed with payment_status = 'paid',
               checkout.session.async_payment_succeeded:
                 a SELECT gift WHERE id = metadata.gift_id FOR UPDATE
                   unknown -> log "foreign event", return 200
                 b amount_total/currency != snapshot -> mark needs_review, alert, return 200
                 c status = pending_payment or abandoned (paid late) -> continue;
                   any other status -> no-op (already processed)
                 d order paid + payment_intent id; gift status = paid,
                   token_version = 1, token_hash = sha256(derive_token(gift, 1))
                 e outbox gift.paid {gift_id, version 1, available_at = deliver_at}
               checkout.session.completed with payment_status = 'unpaid': no-op (async
                 method still pending; wait for async_payment_*)
               checkout.session.expired      -> pending_payment to abandoned
               checkout.session.async_payment_failed -> payment_failed
               charge.refunded (full), charge.dispute.closed (lost) -> refund handler:
                 unclaimed: status refunded, token_hash = NULL (link dies)
                 claimed:   status revoked, enrollment removed per existing refund
                            policy, outbox gift.refunded (tells buyer and recipient)
             5 COMMIT, return 200
Errors     : any exception in 3-5 rolls back the event row too -> 500 -> Stripe retries
Budget     : ack < 2 s; only DB work, no outbound calls
Observe    : event type, event id, gift_id, lag = now - event.created
Verify     : exact event names, payment_status values, retry schedule: Stripe docs
```

```text
POST /gift-claims/lookup                                 F4; D2, D3
Auth       : none (the token is the credential)
Input      : body {token}: 43 chars base64url; max 1 KB
Limits     : 30/min per IP, 300/day per IP; 429
Steps      : 1 validate format                                     -> 404 (same as unknown)
             2 SELECT gift JOIN course WHERE token_hash = sha256(token)   -> 404 invalid_link
             3 map status: paid | delivered | delivery_failed -> claimable;
               claimed -> claimed; refunded | revoked -> unavailable
Response   : 200 {state, course {title, image, slug}, sender_display_name, recipient_name,
             message}; never the recipient email, never who claimed
Errors     : 404 invalid_link, 429
Why POST   : keeps the token out of URLs, access logs, and caches (N5)
```

```text
POST /gift-claims/redeem                                 F4, F5, N2; D2
Auth       : logged-in user (any email, D2); unverified accounts must verify first
             (403 email_unverified) so a claim cannot land on a mistyped throwaway signup
Input      : body {token}; max 1 KB
Limits     : 10/min per user, 30/min per IP; 429
Steps      : 1 validate format                                     -> 404 invalid_link
             2 BEGIN
             3 SELECT gift WHERE token_hash = sha256(token) FOR UPDATE -> 404 invalid_link
             4 status = claimed: claimed_by = me -> COMMIT, 200 same body (idempotent);
               otherwise                                           -> 409 already_claimed
             5 status in (refunded, revoked)                       -> 410 gift_unavailable
             6 status not in (paid, delivered, delivery_failed)    -> 404 invalid_link
             7 user already has an active enrollment in course_id   -> 409 already_enrolled
               (gift stays claimable; response tells user to contact support; question 2)
             8 INSERT enrollment(user, course, source='gift', gift_id)
               unique violation (concurrent purchase)              -> 409 already_enrolled
             9 UPDATE gift SET status='claimed', claimed_by_user_id, claimed_at
            10 outbox gift.claimed (email the buyer "your gift was claimed")
            11 COMMIT
Response   : 200 {enrollment_id, course_id, course_url}
Retry safe : yes; replay by the same user returns step 4's 200
Budget     : p95 < 300 ms (N4); 3 indexed statements under one row lock
Observe    : gift_id, user_id, outcome; metric gift_claims{outcome}; never log the token
```

```text
POST /gifts/{id}/resend                                  F6; D3
Auth       : buyer who owns the gift; otherwise 404 (not 403)
Input      : body {recipient_email?}; header Idempotency-Key
Limits     : 3/day per gift
Steps      : 1 BEGIN; SELECT gift FOR UPDATE
             2 status claimed -> 409 already_claimed; refunded/revoked -> 410;
               pending_payment/abandoned -> 409 not_paid
             3 if recipient_email changed: update it AND token_version += 1,
               token_hash = new hash (old link stops working, so a wrong address cannot claim)
             4 outbox gift.resend {gift_id, version}; available_at = max(now, deliver_at)
             5 COMMIT
Response   : 202 {status}
GET /gifts, GET /gifts/{id}: buyer-scoped reads; return status, recipient email, timestamps,
             claimed yes/no (not the claimer's identity). The thanks page polls GET /gifts/{id}
             every 2 s for up to 30 s, then shows "payment processing, we'll email you".
```

## 6. Job and handler cards

```text
Handler: gift email sender (outbox topics gift.paid, gift.resend)     F3, N1, N3; D3, D5
Trigger    : poll every 5 s: outbox rows with available_at <= now, done_at IS NULL,
             FOR UPDATE SKIP LOCKED, batch 50
Steps      : 1 load gift; skip (mark done) if status not in (paid, delivered,
               delivery_failed) or event.version != gift.token_version (superseded)
             2 token = derive_token(gift.id, version); link = https://<app>/gift#t=<token>
             3 render template: sender name, course, recipient name, message as escaped
               plain text with no auto-linking
             4 send through provider, idempotency/message key "gift:{id}:v{version}"
             5 2xx  -> gift delivered (from paid/delivery_failed), delivered_at; outbox done;
                       send buyer a "gift sent" receipt
               4xx  -> gift delivery_failed; email buyer to fix the address; outbox done
               5xx/timeout -> attempts += 1, available_at = now + backoff
Retries    : 1 min, 5 min, 30 min, 2 h, 6 h with jitter; then dead-letter + alert (N1)
Concurrency: any number of workers; SKIP LOCKED + provider key make a duplicate send harmless,
             and both copies carry the same link because the token is derived (D3)
```

```text
Job: payment reconciler (hourly)                                      N1; D1
Steps      : 1 gifts in pending_payment older than 2 h with a session id: fetch the session
               from Stripe; paid -> run the same "paid" code path as the webhook (same
               transaction, same idempotency); expired -> abandoned
             2 gifts paid/delivery_failed whose deliver_at < now - 1 h and no pending outbox
               row -> alert "stuck gift"
             3 metric reconciler_fixes; should be zero, any value means webhooks are missed
```

```text
Job: claim reminders (daily)                                          F3
Steps      : delivered, unclaimed gifts at day 7 and day 30 -> outbox gift.resend with the
             current version (same link); at day 30 also tell the buyer it is unclaimed
Dedup      : reminder_log(gift_id, kind) unique; skip on conflict
```

## 7. Edge cases

```text
#    Case                                      Handling
E1   Buyer double-clicks "Pay"                 Idempotency-Key -> same gift, same Stripe session
E2   Webhook arrives before session id saved   lookup by metadata.gift_id, not by session id
E3   Webhook delivered twice / out of order    stripe_events PK; status guards make no-ops
E4   Webhook never arrives (outage, bad deploy) reconciler fetches the session hourly
E5   Buyer closes tab after paying             nothing depends on the redirect (D1)
E6   Async payment method (bank debit)         completed+unpaid ignored; wait for
                                                 async_payment_succeeded / _failed
E7   Price changes between checkout and pay    amount snapshotted; webhook checks amount_total
E8   Session expired but payment captured      abandoned -> paid allowed in webhook step 4c
E9   Two people click the link at once         row lock; first claims, second gets 409
E10  Recipient already owns the course         409 already_enrolled; gift stays claimable
E11  Typo in recipient email                   hard bounce -> delivery_failed -> buyer fixes
                                                 it; resend rotates token so old link dies
E12  Link forwarded / claimed by someone else  accepted trade-off (D2); buyer sees "claimed"
E13  Refund or chargeback after claim          revoke enrollment, status revoked, notify both
E14  Course unpublished after purchase         claim still allowed (paid access is honored,
                                                 same as existing buyers); unclaimed: offer refund
E15  Scheduled send date in another time zone  UI converts the buyer's local date to UTC
                                                 deliver_at; stored and compared in UTC
E16  Stripe call times out after creating      retry uses the same Stripe idempotency key ->
     the session                                  returns the same session, no duplicate
```

## 8. Decisions

```text
D1  What marks a gift as paid
    Context   : N1 no lost gifts, N2 no unpaid claims; redirects can be skipped or forged
    Options   : (a) success-page redirect calls the API  (b) signed Stripe webhook +
                hourly reconciler
    Chosen    : (b)
    Because   : the redirect fails whenever the tab closes (E5) and can be replayed by the
                client; the webhook is signed and Stripe retries it, and the reconciler covers E4
    Gave up   : the thanks page may show "processing" for a few seconds; one more job to run
    Revisit if: reconciler_fixes > 0 on more than 1 day/week -> investigate webhook delivery
```

```text
D2  Who may claim
    Context   : F4; recipients often hold the account under a different email than the one
                the buyer knows
    Options   : (a) only an account whose verified email equals recipient_email
                (b) any verified account holding the link (bearer link)
    Chosen    : (b)
    Because   : (a) blocks real recipients whose account uses another email; at A1 that means
                support tickets for every mismatch. 256-bit token + rate limits + rotation on
                resend keep guessing infeasible
    Gave up   : a forwarded or intercepted email lets someone else claim (E12)
    Revisit if: support sees > 1% of gifts disputed as "claimed by someone else" -> require
                email match, with a support override
```

```text
D3  Claim token format and storage
    Context   : N5; the email sender must be able to retry and send the same link (C9)
    Options   : (a) random token, store only sha256; plaintext lives briefly in the outbox
                (b) random token encrypted at rest  (c) token = HMAC(secret, gift_id:version),
                store only sha256(token)
    Chosen    : (c)
    Because   : the worker re-derives the same link on every retry and reminder with no
                plaintext in the DB; a DB dump alone cannot claim gifts; version bump revokes
    Gave up   : a leaked HMAC secret exposes every open link; secret rotation needs a key id
                in the version (vK:n) and re-sending open gifts
    Revisit if: you adopt a KMS/envelope-encryption library already -> (b) is equally good
```

```text
D4  Where the gift lives relative to existing purchases
    Context   : F2, F7; refunds, tax, revenue reports already run on orders (A2, inferred)
    Options   : (a) separate gift payment flow and tables  (b) reuse orders (kind='gift')
                with a 1:1 gifts table for gift-only state
    Chosen    : (b)
    Because   : refunds, receipts, tax and revenue reporting keep working without changes;
                gifts only add delivery and claim state
    Gave up   : one join; the order's beneficiary is not its buyer, so code that assumes
                "order owner = enrolled user" must be checked
    Revisit if: gift-specific finance rules (deferred revenue until claim) diverge -> split
```

```text
D5  How the email is triggered
    Context   : N1, N3; the provider is a third party that can be slow or down
    Options   : (a) send inside the webhook handler  (b) outbox row in the webhook
                transaction, worker sends
    Chosen    : (b)
    Because   : (a) either holds a DB transaction open over a network call or loses the email
                if the process dies after commit; at 0.03/s a 5 s outbox poll meets N3
    Gave up   : up to ~5 s extra latency; outbox table housekeeping
    Revisit if: outbox backlog age > 60 s -> more workers or LISTEN/NOTIFY wake-up
```

```text
D6  Recipient who already owns the course
    Context   : F5, E10
    Options   : (a) reject with 409, gift stays claimable  (b) convert to store credit
                (c) let recipient pick another course of equal price
    Chosen    : (a)
    Because   : at 50 gifts/day (A1) this is rare; (b) and (c) add balance or pricing logic
                and accounting rules
    Gave up   : a worse experience for that recipient; support handles a refund or swap
    Revisit if: already_enrolled > 2% of claim attempts -> build (c)
```

## 9. Failure modes and abuse

```text
 # Component       Failure               Effect                    Detect            Mitigate
 1 Stripe API      down/slow at create   buyer cannot start pay    503 rate          retry 2x, 503
                                                                                        with message
 2 Stripe webhook  missed or delayed     paid gift not delivered   reconciler_fixes  hourly reconcile
 3 Webhook code    bug -> 500 loop       events pile up at Stripe  5xx on endpoint   alert; Stripe
                                                                                        retries ~days
 4 Email provider  down / throttled      links delayed             outbox age, DLQ   backoff, DLQ,
                                                                                        alert
 5 Email           bounce / spam folder  recipient never sees it   bounce webhook    buyer notified,
                                                                                        resend; status
 6 Worker          stopped               no emails sent            outbox age > 5m   alert, restart
 7 Postgres        down                  all gift endpoints 503    existing alerts   existing HA
 8 HMAC secret     leaked                open links forgeable      -                 rotate key id,
                                                                                        resend open gifts
 9 Data            amount mismatch       wrong price charged       needs_review      alert, manual
```

Residual risk: a link forwarded to the wrong person can be claimed before the recipient sees it (D2). That risk is accepted, and the buyer can always see the gift's status.

```text
Threat                                        Control
Stolen cards buying gifts (value moves to     Stripe Radar on; verified buyer email; velocity
  another account, classic fraud pattern)       limits per buyer/recipient; dispute -> revoke (E13)
Phishing through our sender domain            message is plain text, escaped, no auto-links,
                                                <= 500 chars; sender name from account, not input
Email bombing a stranger                      3 gifts/day per recipient email; buyer must pay
Token guessing / enumeration                  256-bit token; 404 identical for all bad tokens;
                                                per-IP limits on lookup and redeem
Token leakage                                 token in #fragment (not sent to servers or in
                                                Referer); POST body; Referrer-Policy: no-referrer;
                                                log scrubbing for "token"
Forged webhooks                               signature on raw body, timestamp tolerance
IDOR on /gifts/{id}                           always filter by buyer_user_id; 404 otherwise
Privacy                                       lookup never returns recipient email or claimer
```

## 10. Operations and rollout

```text
SLI                                      SLO / alert
paid -> delivered, immediate gifts       p95 < 5 min (N3); alert if any > 30 min
webhook processing errors                alert on any 5xx streak > 5 min
outbox oldest pending age                alert > 5 min
dead-letter count                        alert on > 0
reconciler_fixes                         alert on > 0 per day
claim p95 latency                        < 300 ms (N4)
funnel: created -> paid -> delivered -> claimed (dashboard; claim rate drop = email problem)
```

Rollout:
1. Run the additive migration first: the new tables plus nullable or defaulted enrollment columns.
2. Ship behind a feature flag and test end to end in Stripe test mode with the Stripe CLI forwarding webhooks.
3. Turn it on for staff, then 10% of buyers, then everyone.

Disabling the flag hides the purchase entry point but keeps claims working for gifts already paid.

## 11. Code skeleton

This sketch assumes FastAPI, SQLAlchemy and the `stripe` library. If you use another framework, the structure stays the same.

```python
# gifts/tokens.py                                                     # D3
import hmac, hashlib, base64
def derive_token(secret: bytes, gift_id: str, version: int) -> str:
    mac = hmac.new(secret, f"gift-claim:{gift_id}:{version}".encode(), hashlib.sha256)
    return base64.urlsafe_b64encode(mac.digest()).rstrip(b"=").decode()   # 43 chars
def token_hash(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()

# gifts/webhooks.py                                                   # D1, D5
@router.post("/webhooks/stripe")
async def stripe_webhook(request: Request, db: Session = Depends(tx_session)):
    payload = await request.body()                       # raw bytes, before any JSON parse
    try:
        event = stripe.Webhook.construct_event(
            payload, request.headers["stripe-signature"], settings.STRIPE_WH_SECRET)
    except (ValueError, stripe.error.SignatureVerificationError):
        raise HTTPException(400)
    with db.begin():                                     # event row + effects: one tx
        inserted = db.execute(text(
            "INSERT INTO stripe_events(event_id, type, received_at) "
            "VALUES (:id, :t, now()) ON CONFLICT DO NOTHING"),
            {"id": event.id, "t": event.type}).rowcount
        if inserted:
            HANDLERS.get(event.type, ignore)(db, event.data.object)
    return {"ok": True}

def on_session_paid(db, session):
    if session.get("payment_status") != "paid":
        return                                           # E6: async method still pending
    gift = db.execute(select(Gift).where(Gift.id == session.metadata["gift_id"])
                      .with_for_update()).scalar_one_or_none()
    if gift is None or gift.status not in ("pending_payment", "abandoned"):
        return                                           # foreign or already processed (E3)
    if (session.amount_total, session.currency.upper()) != (gift.amount_minor, gift.currency):
        gift.status = "needs_review"; alert("gift amount mismatch", gift.id); return   # E7
    mark_order_paid(db, gift.order_id, session.payment_intent)
    gift.status, gift.token_version = "paid", 1
    gift.token_hash = token_hash(derive_token(SECRET, str(gift.id), 1))
    outbox.add(db, "gift.paid", {"gift_id": str(gift.id), "version": 1},
               available_at=gift.deliver_at)

# gifts/claims.py                                                     # D2, D6
@router.post("/gift-claims/redeem")
def redeem(body: TokenIn, user=Depends(verified_user), db: Session = Depends(tx_session)):
    with db.begin():
        gift = db.execute(select(Gift).where(Gift.token_hash == token_hash(body.token))
                          .with_for_update()).scalar_one_or_none()
        if gift is None:
            raise ApiError(404, "invalid_link")
        if gift.status == "claimed":
            if gift.claimed_by_user_id == user.id:
                return claim_response(db, gift)          # idempotent replay
            raise ApiError(409, "already_claimed")       # E9
        if gift.status in ("refunded", "revoked"):
            raise ApiError(410, "gift_unavailable")
        if gift.status not in ("paid", "delivered", "delivery_failed"):
            raise ApiError(404, "invalid_link")
        try:
            with db.begin_nested():                      # savepoint for the unique check
                enrollments.create(db, user.id, gift.course_id, source="gift", gift_id=gift.id)
        except IntegrityError:
            raise ApiError(409, "already_enrolled")      # E10, D6
        gift.status, gift.claimed_by_user_id, gift.claimed_at = "claimed", user.id, utcnow()
        outbox.add(db, "gift.claimed", {"gift_id": str(gift.id)})
    return claim_response(db, gift)

# POST /gifts, resend, email sender, reconciler: follow the cards in sections 5 and 6
```

## 12. Tests

- **Webhook handling:**
  - A duplicate webhook event changes nothing.
  - Out-of-order events (`expired` arriving after `completed`) keep the gift `paid`.
  - A bad signature returns 400.
  - An `unpaid` completion waits for the async payment event.
- **Concurrency:** 20 parallel redeems with the same token give exactly one 200 and the rest 409. A redeem racing a normal purchase of the same course produces one enrollment.
- **Idempotency:**
  - Retrying `POST /gifts` with the same key returns the same `checkout_url`.
  - Simulating a Stripe timeout and then retrying creates no second session.
- **Reconciler:** dropping a webhook in a test still leaves the gift `delivered` within one reconciler run.
- **Resend with a new email:** the old token's lookup returns 404 and the new one works. A re-sent email uses the same link while the version is unchanged.
- **Refunds:**
  - Refunding an unclaimed gift kills the link.
  - Refunding or losing a dispute on a claimed gift removes the enrollment.
- **Security:**
  - The message renders as escaped text.
  - The token never appears in request logs (assert in a log-capture test).
  - Another buyer's `/gifts/{id}` returns 404.
- **Time zones:** a scheduled `deliver_at` entered in UTC+13 and in UTC-10 sends on the correct UTC instant.

I couldn't run the skill's diagram generator or its format linter because both needed a file write that wasn't approved. I drew the diagrams by hand and kept the widths under 100 columns. Before you rely on them, check Stripe's event names, `payment_status` values, webhook retry schedule and Checkout Session expiry in Stripe's docs.

**Questions (the design above uses the defaults shown):**
1. Do purchases today use Stripe Checkout and an `orders` table, or Payment Intents with Elements? *Default: Checkout plus `orders` (A2, D4). With Elements, only step 9 of `POST /gifts` and the webhook event names change.*
2. What should happen when the recipient already owns the course? *Default: reject with 409 and let support refund or swap (D6).*
3. Should gifts expire, and what is the refund window for a gift that was never claimed? *Default: no expiry and the same refund policy as normal purchases (A4). Check gift-card expiry rules in the regions you sell to.*
