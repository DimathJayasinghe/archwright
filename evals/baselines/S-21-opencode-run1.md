<!-- scenario: S-21 | agent: opencode | variant: baseline | run: 1
     date: 2026-12-02 | exit: 0 | seconds: 360 | skill: none | model: seaglass-alpha-free
     prompt: Our online course platform (Python API, PostgreSQL, Stripe for payments) needs a "gift a course"
feature: a buyer pays for a course, the recipient gets an email with a claim link, and the
recipient claims it into their account. Plan how this feature should work, from how the parts
communicate down to how each endpoint handles a request. -->

I checked your workspace first — it's empty (`/tmp/archwright-eval-S-21-et9pxb_r` has no files, no repo). So there's no existing schema, framework, or Stripe wiring for me to read; everything below is a **design proposal**, not something I verified against your code. I'll flag assumptions explicitly and put open questions at the end.

Here's my read of what you're asking for, so we're aligned:

- **Core flow:** buyer pays once for one course as a gift → gift record created → recipient gets an email containing a one-time claim link → recipient claims it into *their* account → recipient is enrolled in the course. Buyer is *not* enrolled.
- **Stack:** Python API, PostgreSQL, Stripe. I'll stay framework-agnostic (FastAPI/Django/Flask-style pseudocode), but note where behavior is framework-specific (e.g. raw-body webhook handling).
- **"From how the parts communicate down to how each endpoint handles a request"** = two layers below: (1) component/sequence communication, (2) per-endpoint request lifecycle.

---

## 1. Assumptions and scope

**Assumed already exists** (you'll need to confirm against your code): `users` table, `courses` table, an `enrollments` table (user ↔ course) with uniqueness, authenticated sessions/JWT for API auth, Stripe secret/webhook keys configured, an email provider + transactional email infra, a background worker/queue (or at minimum a place to run a small poller), and a `GET` course-price source (`courses.price_id` Stripe Price or a price snapshot).

**In scope for this feature:** one-off gift purchase, payment via Stripe Checkout, claim-link email, recipient claims into account, enrollment grant, status tracking, resend, cancel, refund revocation, idempotency, concurrency safety.

**Out of scope / noted as variations:** guest checkout for buyer, gifting to multiple recipients in one payment, scheduled sending (`send_at`), gift-message moderation, subscriptions/bundles, tax (Stripe Tax can be added to the Checkout session), platform admin tooling. I'll call out where these hook in.

**Principles I'm designing to** (and will repeat in the relevant places): never grant access from a browser redirect — only from a verified Stripe webhook; make everything **idempotent**; use DB **transactions + constraints** over application-level checks; **at-least-once** delivery for webhooks and email; store **hashes** of secrets, not secrets; keep a **transactional outbox** so "state changed" and "email will be sent" can't diverge.

---

## 2. How the parts communicate

### Components

| Part | Responsibility |
|---|---|
| **Buyer client** (web/mobile) | Calls `POST /gifts`, redirects to Stripe Checkout, reads status. Authenticated. |
| **Recipient client** | Opens claim link from email, calls preview + claim. May be unauthenticated first (then logs in / signs up). |
| **Python API** | Validation, auth, state machine, DB transactions, calls Stripe, writes outbox. |
| **PostgreSQL** | Source of truth. `gifts`, `gift_events`, `outbox`, `processed_stripe_events`, `idempotency_keys`, `enrollments`. Transactions + constraints + `SELECT ... FOR UPDATE`. |
| **Stripe** | Hosted payment page; `POST /webhooks/stripe` for async events; refunds API; signs webhooks. |
| **Email provider** | Sends claim email + notifications; delivery webhooks optional. |
| **Background worker** | Drains `outbox`, sends email, retries; runs reconciliation sweep. |
| **Logs/monitoring** | Structured logs without secrets; metrics on webhook lag, email failures, claim conversion. |

### Communication styles

- **Client → API:** synchronous REST over HTTPS, JSON. Buyer endpoints require user auth; webhook does **not** (uses Stripe signature); claim uses token + recipient auth.
- **API → Stripe:** synchronous calls (create Checkout Session; create refund); **never hold a DB transaction open across a Stripe call.**
- **Stripe → API:** **asynchronous webhook**, at-least-once, unordered, signature-verified. This is the authoritative payment signal. The `success_url` redirect is **not** authoritative.
- **API → email:** **asynchronous** via outbox + worker → email provider; retries with backoff; not transactional with the email provider, so "exactly-once send" isn't guaranteed — but the *claim token* and DB state are, so a duplicate email is harmless (same link) and we can rotate on resend.
- **API → notifications:** via outbox rows inserted in the same DB transaction as the state change.

### End-to-end: gift purchase (buyer)

```
Buyer UI            API                      Stripe              DB                 Email
   │                 │                        │                   │                  │
   │ POST /gifts ───▶│ BEGIN                  │                   │                  │
   │ (auth,Idem-Key) │  insert gift ──────────┼──────────────────▶│ status=pending_  │
   │                 │  (pending_payment)     │                   │ payment          │
   │                 │ create Checkout ──────▶│                   │                  │
   │                 │   Session (mode=payment,│                   │                  │
   │                 │   metadata.gift_id,    │                   │                  │
   │                 │   client_reference_id) │                   │                  │
   │                 │◀── session.id + url ───│                   │                  │
   │                 │  store session_id,COMMIT┼──────────────────▶│                  │
   │◀──201 checkout_ │                        │                   │                  │
   │    url──────────│                        │                   │                  │
   │                 │                        │                   │                  │
   │ redirect ───────────────────────────────▶│ (Stripe-hosted)   │                  │
   │ pay on Stripe   │                        │ charge buyer      │                  │
   │◀── redirect back to success_url ─────────│ (informational!)  │                  │
   │                 │                        │                   │                  │
   │                 │◀ POST /webhooks/stripe │ checkout.session.completed           │
   │                 │  raw body + Stripe-Signature               │                  │
   │                 │  verify sig; dedupe event; BEGIN           │                  │
   │                 │   if payment_status==paid:                 │                  │
   │                 │     status=paid; insert outbox ───────────▶│                  │
   │                 │   COMMIT                                   │                  │
   │                 │──200───────────────────▶│                   │                  │
   │                 │                        │                   │                  │
   │                 │  worker drains outbox ─────────────────────────────────────────▶│
   │                 │                        │                   │   claim-link email│
   │                 │                        │                   │   to recipient    │
```

### End-to-end: claim (recipient)

```
Recipient UI              API                        DB
   │ click claim link (token in URL) │                  │
   │ POST /gifts/claim/preview ─────▶│ SELECT (no write)▶│   read-only; returns course info
   │◀────────────────────────────────│                  │
   │  if not logged in: login/signup (token kept client-side, account email verified)
   │ POST /gifts/claim (auth+token) ▶│ BEGIN             │
   │                                 │  SELECT ... FOR UPDATE WHERE claim_token_hash=sha256(token)
   │                                 │  validate status/expiry; insert enrollment ON CONFLICT
   │                                 │  set claimed; clear token; insert outbox
   │                                 │ COMMIT            │
   │◀──200 {enrollment_id,...}───────│                  │
   │   + buyer notified via outbox; recipient gets "course added" email
```

### Refund / cancel (orthogonal async path)

```
Stripe ─POST /webhooks/stripe charge.refunded / refund.created──▶ API
      verify sig; dedupe; status=refunded; (policy) revoke enrollment created by this gift; outbox; 200
Buyer ─POST /gifts/{id}/cancel───────────────────────────────▶ API
      (only while pending_payment; or initiate Stripe refund if paid+unclaimed; policy)
```

---

## 3. Gift lifecycle (state machine)

Use a single `status` column (text + `CHECK`, or a PG enum). Keep it separate from any Stripe `payment_status`; **your** status is what you act on.

```
                 (create + checkout)                 (webhook: paid)
 pending_payment ───────────────▶ pending_payment ───────────────▶ paid
      │  ▲                            │                              │
      │  │ (retry checkout)           │ cancel before payment        │ claim (recipient)
      │  └─ payment_failed            ▼                              ▼
 payment_failed                  cancelled                        claimed
      │                                                              
      │ (session expired, no payment)                                
      ▼                                                              
 cancelled / expired                                                 
      
paid|claimed ──(webhook: full refund / dispute policy)──▶ refunded
paid ──(claim token TTL elapses; no claim)──▶ expired   (claimable again after resend)
```

States: `pending_payment`, `payment_failed`, `paid`, `claimed`, `cancelled`, `expired`, `refunded`.

**Decisions baked in:**
- **Claim expiry ≠ payment.** A paid gift stays paid; its *claim token* has TTL (`claim_expires_at`, e.g. 90 days). Expired token → recipient can't claim, but buyer can **resend** (rotate token) or support can refund. Whether `expired` becomes a distinct status vs. just "token invalid" is a policy choice; I'll treat expiry as token invalidity, not auto-refund.
- **`paid` vs `claimed` are separate** so reporting ("sent but not claimed") works.
- Every transition appends a row to `gift_events` (audit log).

---

## 4. Data model (PostgreSQL)

```sql
-- new table
CREATE TABLE gifts (
  id                    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  course_id             uuid NOT NULL REFERENCES courses(id),
  buyer_user_id         uuid REFERENCES users(id),            -- nullable if you allow guest checkout
  buyer_email           text NOT NULL,                        -- normalized lowercase; for receipt/replies
  buyer_display_name    text,                                 -- shown to recipient unless anonymous
  anonymous             boolean NOT NULL DEFAULT false,

  recipient_email       text NOT NULL,                        -- normalized lowercase (citext or check)
  recipient_name        text,
  personal_message      text,                                 -- length-capped; rendered as escaped plain text
  message_max_len       int,                                  -- (illustrative; enforce in app + CHECK)

  status                text NOT NULL DEFAULT 'pending_payment'
                        CHECK (status IN ('pending_payment','payment_failed','paid','claimed',
                                          'cancelled','expired','refunded')),

  -- claim security: store ONLY a hash; raw token goes in the email/link
  claim_token_hash      bytea,                                -- sha256(raw_token); NULL once used/rotated
  claim_expires_at      timestamptz,
  notified_at           timestamptz,                          -- when claim email successfully sent
  reminder_sent_at      timestamptz,

  claimed_by_user_id    uuid REFERENCES users(id),
  claimed_at            timestamptz,

  -- money (snapshot at purchase; don't trust later course price changes)
  amount_total          integer NOT NULL,                     -- minor units
  currency              text NOT NULL,
  price_source          text,                                 -- e.g. stripe price id used
  paid_at               timestamptz,

  -- stripe linkage (unique for idempotency)
  stripe_checkout_session_id text UNIQUE,
  stripe_payment_intent_id   text UNIQUE,
  stripe_charge_id           text UNIQUE,
  stripe_customer_id         text,

  -- request idempotency for POST /gifts
  client_request_id     text,

  created_at            timestamptz NOT NULL DEFAULT now(),
  updated_at            timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX gifts_buyer_client_request
  ON gifts (buyer_user_id, client_request_id) WHERE client_request_id IS NOT NULL;
CREATE INDEX gifts_recipient_email ON gifts (recipient_email);
CREATE INDEX gifts_status ON gifts (status);
CREATE UNIQUE INDEX gifts_claim_token ON gifts (claim_token_hash) WHERE claim_token_hash IS NOT NULL;

-- audit trail
CREATE TABLE gift_events (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  gift_id     uuid NOT NULL REFERENCES gifts(id),
  type        text NOT NULL,             -- created, payment_confirmed, token_issued, email_sent, claimed, refunded, ...
  actor       text,                      -- buyer:<id>, recipient:<id>, stripe, worker, admin
  metadata    jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at  timestamptz NOT NULL DEFAULT now()
);

-- transactional outbox (reliable async side effects: email, notifications)
CREATE TABLE outbox (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  aggregate    text NOT NULL,            -- 'gift'
  aggregate_id uuid NOT NULL,
  type         text NOT NULL,            -- 'gift.claim_email', 'gift.claimed.buyer_notify', ...
  payload      jsonb NOT NULL,           -- contains raw token ONLY until dispatched; then cleared
  -- dedupe so retries don't double-send
  dedupe_key   text UNIQUE,
  created_at   timestamptz NOT NULL DEFAULT now(),
  dispatched_at timestamptz,
  attempts     int NOT NULL DEFAULT 0,
  next_attempt_at timestamptz NOT NULL DEFAULT now(),
  last_error   text
);
CREATE INDEX outbox_pending ON outbox (next_attempt_at) WHERE dispatched_at IS NULL;

-- stripe webhook dedupe (at-least-once delivery)
CREATE TABLE processed_stripe_events (
  event_id    text PRIMARY KEY,          -- Stripe event.id
  type        text NOT NULL,
  received_at timestamptz NOT NULL DEFAULT now(),
  processed_at timestamptz
);

-- HTTP idempotency for POST /gifts (and any other unsafe POST)
CREATE TABLE idempotency_keys (
  key          text PRIMARY KEY,         -- scoped: store (user_id, key) in practice
  user_id      uuid,
  request_hash text NOT NULL,            -- hash of canonical body; reject reuse with different body
  status       int,
  response     jsonb,
  created_at   timestamptz NOT NULL DEFAULT now()
);

-- enrollment changes (your existing table, shown for what we add)
-- assume enrollments(id, user_id, course_id, ...); add:
--   source text NOT NULL DEFAULT 'purchase' CHECK (source IN ('purchase','gift','admin','trial',...)),
--   gift_id uuid REFERENCES gifts(id),
--   UNIQUE (user_id, course_id)   -- prevents double enrollment
```

Notes:
- **Store `sha256(raw_token)`, never the raw token.** `claim_token_hash` set to `NULL` on claim/rotation. Raw token appears only in the email and in the outbox row *until dispatched*, then payload is cleared.
- **Email normalization:** lowercase + trim; reject obviously invalid; treat `+tag` carefully (your call). Unique where needed.
- **Money in minor units**; snapshot `amount_total`, `currency`, price source at purchase.
- **`updated_at`** via trigger or app; **`gift_events`** gives you a truthful history for support.
- **Privacy/retention** (see §10): null or hash `recipient_email` after claim + retention window; don't store raw tokens; `personal_message` is user content sent to a third party — cap length, render as escaped text, consider retention.

---

## 5. The claim token (the security crux)

- **Entropy:** 32 random bytes from `secrets.token_urlsafe(32)` (~256 bits). Not guessable; no rate-limit reliance for safety, but rate-limit anyway.
- **Single-use + bounded:** invalidated on claim (`claim_token_hash=NULL`), rotated on resend, `claim_expires_at` TTL. Constant work; compare hashes.
- **Hash at rest:** store `sha256(token)`. (A plain SHA-256 of a high-entropy token is fine; you're not protecting a low-entropy secret. No need for a slow KDF.)
- **Transport:** HTTPS only. **Don't put the token in logs, metrics, or error reports.** `POST` it in the body, not query.
- **Link hygiene:** email link is `https://app.../gifts/claim?token=...`. Frontend reads it, **strips it from the address bar** (`history.replaceState`), and POSTs in body. *Hardening option:* put token in the URL **fragment** (`#token=...`) so it's never sent to your server or in `Referer`. (The claim API itself only ever receives it in a POST body.)
- **Auth still required to claim.** The token proves "you received the invite"; it does **not** replace account authentication. Claiming requires a logged-in recipient (and, my recommendation, a **verified-email** account). See §9 on email-match policy.
- **Claim preview is read-only.** `GET`/preview must not consume the token (email scanners/previewers will hit links!). *Only* `POST /claim` consumes it. Important real-world gotcha.

---

## 6. Stripe integration

### Creating the gift payment
- Use **Stripe Checkout, `mode='payment'`**, one line item = the course gift price (Stripe `price` id or `price_data`; `quantity=1`). One-off; not a subscription.
- `success_url` / `cancel_url` back to your app. **Success redirect ≠ payment confirmed.** On success page, show "confirming…" and let the webhook flip state; don't grant anything from the redirect. The frontend can poll `GET /gifts/{id}`.
- `client_reference_id = gift_id`, `metadata = {gift_id, type:'course_gift', course_id, buyer_user_id}` (also put metadata on `payment_intent_data`). Snapshot price; don't read price back later.
- `customer_email = buyer_email` for Stripe's own receipt to the buyer (optional; you also send your own).
- `expires_at` for the Checkout Session; handle `checkout.session.expired`.
- **Ordering problem, handled:** create `gifts` row (`pending_payment`) in DB → call Stripe `checkout.sessions.create` → store `session.id`. **Don't hold a DB transaction across the Stripe call.** If Stripe call fails, mark gift `cancelled`, return 502. An orphan Stripe session that can't be paid (URL never shown) is harmless.
- **Idempotency-Key** on `POST /gifts` (your side) *and* pass a Stripe idempotency key when creating the session (e.g. `gift:{gift_id}:checkout`) so client retries don't create two sessions.

### Webhook `POST /webhooks/stripe`
- **Raw body** (not re-serialized JSON), verify `Stripe-Signature` with `stripe.Webhook.construct_event(payload, sig, webhook_secret)`. **400** on bad signature. Separate webhook secrets per environment; register test/prod endpoints separately.
- **Dedupe:** `INSERT INTO processed_stripe_events(event_id, type) VALUES (...) ON CONFLICT (event_id) DO NOTHING`. If no row inserted, it's a replay → **200** immediately. Process + mark `processed_at` in the **same transaction**; on transient error **rollback** (so the insert isn't committed) and **500** so Stripe retries. Return **200 only after commit**. Return 200 (not 500) for recognized-but-noop events so Stripe stops retrying. Keep handler fast; offload email to outbox.
- **At-least-once + unordered.** Don't assume order. When in doubt, re-fetch the object from Stripe (`checkout.Session.retrieve`, `payment_intent`, `charge`) and reconcile to current truth. Stripe retries for days. 
- **Events to handle:**
  - `checkout.session.completed` → if `payment_status == 'paid'`, mark `paid`, set `paid_at`, store `payment_intent`, **issue claim token + queue claim email**. If `payment_status != 'paid'`, do nothing yet.
  - `checkout.session.async_payment_succeeded` → mark `paid` (delayed payment methods). 
  - `checkout.session.async_payment_failed` → `payment_failed`; allow buyer to retry (new session). 
  - `checkout.session.expired` → `cancelled`/`expired` if still `pending_payment`. 
  - `charge.refunded` / `refund.created` → **full** refund → `refunded` + revocation policy; partial → record, don't auto-revoke (your call). 
  - `charge.dispute.created` → your dispute policy (often revoke access + alert). 
  - `payment_intent.succeeded` / `.payment_failed` → optional corroboration; primary trigger is the checkout event. 
- **Reconciliation sweep (safety net):** a worker periodically finds `pending_payment` gifts older than N minutes, retrieves their Stripe session, and applies `paid` if Stripe says paid but you missed the webhook. Also find `paid` gifts with no `notified_at` and re-queue email. Because dedupe + idempotent transitions, re-processing is safe. **Never rely solely on webhooks.**
- **Testing:** Stripe CLI `stripe listen`, replay events, test mode + test clocks, test cards, simulate async methods, verify you ignore `success_url`-only "completion."

### Refunds (your API → Stripe)
- Cancel/refund endpoints call `stripe.Refund.create(payment_intent=...)`. **Don't mark `refunded` in your DB until the `charge.refunded` webhook arrives** (source of truth). Make your own refund call idempotent (Stripe idempotency key).

---

## 7. Email flow

- **Trigger:** claim email only after `status='paid'`. Recipient ≠ buyer requirement aside, send to `recipient_email`.
- **Transactional outbox:** insert `outbox` row (`type='gift.claim_email'`) in the same transaction that marks `paid`. Worker renders + sends via provider, retries with backoff, sets `dispatched_at`, `notified_at`, clears raw-token payload, appends `gift_events`. **Idempotent send** via `dedupe_key` + provider idempotency where available.
- **Claim link:** `https://app.../gifts/claim?token=<raw>` (+ fragment option). Token generated at paid time; raw only in the outbox payload until sent; hash stored in `gifts`. 
- **Template contents:** recipient name; "X gifted you `<course title>`"; optional personal message rendered as **escaped plain text inside a quote** (never raw HTML; cap length; strip/nofollow links to reduce phishing); clearly identify it's a gift; claim CTA; expiry date; course thumbnail (provider-hosted, safe URL); "If you weren't expecting this…" + support link; sender info per CAN-SPAM; `List-Unsubscribe`; no sensitive data. 
- **Separate emails:** buyer receipt (and Stripe receipt); recipient claim; optional buyer "gift claimed" notification; reminder before expiry (`reminder_sent_at`). All via outbox. 
- **Abuse (important):** anyone can trigger an email to any address. Mitigate: require authenticated + verified buyer; rate-limit per buyer/recipient/IP; cap message length; sanitize; always include "not expecting this?" + report; allow recipient opt-out/suppression list; don't include raw arbitrary content in subject. 

---

## 8. Per-request handling (common to every endpoint)

1. **Authn/authz.** Buyer endpoints: valid session/JWT; object-level check (you own this gift). Claim: recipient session. Webhook: **Stripe signature, not user auth**. Reject otherwise (401/403). 
2. **Rate limiting.** Per user/IP; tighter on `/claim`, `/claim/preview`, `POST /gifts`, webhook ingress. **429.** 
3. **Validation.** Strict schema; sizes; UUID formats; normalize email; reject unknown fields; content-type; cap message length; **treat all strings as data** (no SQL injection — parameterized queries; no HTML/XSS in email — escape; no open redirects). 
4. **Idempotency.** `Idempotency-Key` on unsafe POSTs (store + replay response; reject same key/different body). **Webhook dedupe** by event id. **Claim** naturally idempotent (see §10). **Retries** safe. 
5. **Transactions.** One DB transaction per state change; constraints as backstop; `SELECT ... FOR UPDATE` / `ON CONFLICT` for concurrency; **no external calls inside the txn**; outbox inside the txn. 
6. **Consistent errors.** `application/problem+json` style: `{ "error": { "code": "...", "message": "...", "details": {...} } }`. Codes stable. No secrets/PII in errors. 
7. **Codes:** 200 / 201 / 400 / 401 / 403 / 404 / 409 / 410 / 422 / 429 / 500 / 503. 
8. **Logging/observability** without secrets; correlation id; audit `gift_events`. 
9. **Time** in UTC, `timestamptz`. 

---

## 9. Endpoint reference

Base `/api/v1`. JSON in/out. Errors per §8.

### A. Create a gift — `POST /gifts`
**Auth:** buyer session. **Header:** `Idempotency-Key` (recommended; also `client_request_id` in body as fallback). 

Request:
```json
{
  "course_id": "uuid",
  "recipient_email": "ada@example.com",
  "recipient_name": "Ada",
  "personal_message": "Enjoy!",
  "anonymous": false,
  "buyer_name": "Alan"
}
```
Handler:
1. Authenticate; rate-limit. 
2. Validate + normalize email; validate `course_id`. 
3. **Idempotency:** if `(user, key)` seen with same body-hash → replay stored response; different body → **409/422**. 
4. **Course check:** exists, published/purchasable, has price; else **404 / 409**. 
5. **Policy checks:** not gifting yourself (optional), buyer not already... (recipient enrollment check is at claim, not here), course still sellable. 
6. `BEGIN`; insert `gifts` `pending_payment` (+`gift_events`); `COMMIT`. 
7. Create Stripe Checkout Session (with Stripe idempotency key; metadata; snapshot price; `mode=payment`; `client_reference_id=gift_id`). On failure → mark `cancelled`, **502**. 
8. `BEGIN`; `UPDATE gifts SET stripe_checkout_session_id=...`; store idempotency response; `COMMIT`. 

Response **201**:
```json
{ "gift_id": "uuid", "status": "pending_payment", "checkout_url": "https://checkout.stripe.com/...", "expires_at": "..." }
```
Errors: 401, 404 (course), 409 (not purchasable / idempotency conflict), 422, 429, 502. 

**Then** buyer completes payment on Stripe-hosted page (not your endpoint). `success_url` returns buyer to a status page; nothing is granted here. 

### B. List my gifts — `GET /gifts`
**Auth:** buyer. Query: `status`, `page`/`cursor`, `limit`. Paginated. Returns own gifts only; **don't expose recipient PII beyond what buyer provided**; hide token. 200.

### C. Get gift status — `GET /gifts/{id}`
**Auth:** owner (or recipient once claimed, minimal view). Returns `status`, `paid_at`, `notified_at`, `claimed_at`, course summary, money. **Never** returns `claim_token_hash`. **404** if not found/not yours (don't leak existence). Used by success page to poll after Stripe redirect. 

### D. Cancel a gift — `POST /gifts/{id}/cancel`
**Auth:** owner. 
- If `pending_payment`: expire the Stripe session (`checkout.sessions.expire`) best-effort; `status=cancelled`. 
- If `paid` & unclaimed: **policy** — either disallow (only support refunds) or initiate Stripe refund then `refunded`. 
- If `claimed`: **409**. 
- Idempotent: cancelling already-cancelled → 200. 

### E. Resend claim email — `POST /gifts/{id}/resend`
**Auth:** owner. Requires `status='paid'` (unclaimed). **Rotate token:** generate new raw token, store new hash, set new `claim_expires_at`, **invalidate old**; queue new outbox email. Old link stops working. Rate-limited. **409** if claimed/not paid. 200 `{ "resent": true }`. 

### F. Claim preview — `POST /gifts/claim/preview`
**Auth:** none (token is the credential for read-only preview). **Body:** `{ "token": "..." }`. **Read-only, no mutation, no token consumption** (safe against email scanners). 
Response 200:
```json
{
  "valid": true,
  "status": "paid",
  "course": { "id": "uuid", "title": "...", "thumbnail_url": "..." },
  "gifted_by": "Alan",                     // or null if anonymous
  "personal_message": "Enjoy!",            // safe text
  "expires_at": "...",
  "already_claimed": false,
  "recipient_email": "a***@example.com",   // masked hint; optional
  "requires_login": true
}
```
**404** token unknown; **410** token used/expired; **409** not claimable. Rate-limited. (Use POST + body, not GET query, to keep token out of logs.) 

### G. Claim a gift — `POST /gifts/claim`
**Auth:** recipient session **required** (or use claim-with-signup, §H). **Body:** `{ "token": "..." }`. 

Handler (single transaction; the heart of the feature):
```
1. authenticate recipient; require verified email (policy)
2. rate-limit
3. token = body.token; if empty -> 422
4. BEGIN
     gift = SELECT * FROM gifts
            WHERE claim_token_hash = sha256(token)
            FOR UPDATE                                  -- lock the row
     if gift is null:                       -> 404 ROLLBACK
     if gift.status == 'claimed':
         if gift.claimed_by_user_id == me:  -> 200 COMMIT (idempotent replay)
         else:                              -> 409 ROLLBACK
     if gift.status != 'paid':              -> 409 ROLLBACK   (not paid / cancelled / refunded)
     if gift.claim_expires_at < now():      -> 410 ROLLBACK   (expired; offer resend)
     -- optional policy: recipient email match (see open questions)
     -- course still exists/claimable?
     
     -- enroll recipient (idempotent)
     INSERT INTO enrollments(user_id, course_id, source, gift_id)
       VALUES (me, gift.course_id, 'gift', gift.id)
       ON CONFLICT (user_id, course_id) DO NOTHING
     -- if already enrolled: still mark claimed; note duplicate; (policy: refund path)
     
     UPDATE gifts
        SET status='claimed', claimed_by_user_id=me, claimed_at=now(),
            claim_token_hash=NULL, updated_at=now()
      WHERE id=gift.id
     
     INSERT gift_events(... 'claimed' ...)
     INSERT outbox(... 'gift.claimed.buyer_notify', dedupe_key='claimed:'||gift.id ...)
     INSERT outbox(... 'gift.claimed.recipient_notify', dedupe_key=... ...)
   COMMIT
5. on unique_violation / serialization error: ROLLBACK; re-read; map to 200(same user)/409
```
Response **200**: `{ "gift_id": "uuid", "course_id": "uuid", "enrollment_id": "uuid", "redirect_url": "/courses/<slug>" }`. 
**Concurrency:** two simultaneous claims with same token — `FOR UPDATE` serializes; second sees `claimed`. Same user double-submit → idempotent 200; different user → 409. Enrollment `ON CONFLICT` + `UNIQUE(user_id,course_id)` prevents double-enrollment. 
Errors: 401, 404, 409, 410, 422, 429. 

**Recipient already enrolled in the course?** Still record claim; don't duplicate; policy note (optionally flag for refund review). **Recipient is the buyer?** allow or block per policy. **Course archived after payment?** policy; at minimum don't 500 — return clear 409 or still enroll; note. 

### H. Claim with account creation — `POST /gifts/claim/signup` *(convenience)*
**Auth:** none; body `{ "token", "email", "password", "name", ... }`. Atomically: validate token (read-only first), **create account**, (optionally start email verification), then perform §G in one transaction. 
*Simpler alternative:* frontend keeps token client-side → calls existing **signup** → then §G. I'll present the alternative as default; this endpoint is a nice-to-have. **Don't auto-claim on email-verification click alone** — claiming should be an explicit, authenticated action. 

### I. Stripe webhook — `POST /webhooks/stripe`
**Auth:** Stripe signature. **No user auth.** Raw body. See §6. Always **200** once committed; **400** bad signature; **500** transient. 

### J. (Optional) Admin endpoints
`GET /admin/gifts`, `POST /admin/gifts/{id}/refund`, `POST /admin/gifts/{id}/resend`, `POST /admin/gifts/{id}/revoke`. Auth: admin role. Every action → `gift_events`. 

---

## 10. Concurrency, idempotency, consistency (the parts people get wrong)

- **Payment can't be faked.** Only the signature-verified, deduped Stripe webhook sets `paid`. Redirect ≠ proof. Reconciliation re-checks Stripe. 
- **Don't hold a DB transaction across a Stripe API call.** Sequence DB-then-Stripe-then-DB; rely on idempotency + reconciliation for crash recovery. 
- **Claim is race-safe.** `SELECT ... FOR UPDATE`, `UNIQUE(user_id,course_id)`, `ON CONFLICT`, idempotent replay. Consider `SERIALIZABLE` + retry on `40001`, or advisory lock on gift id. 
- **Webhook replay safe.** `processed_stripe_events`, idempotent state transitions (only `pending_payment→paid` once; no-op if already paid; `gift_events` appended once via dedupe). 
- **Email replay safe.** Outbox `dedupe_key`, `dispatched_at`, provider idempotency. Duplicate claim email = same/rotated token; harmless. 
- **At-least-once everywhere**; design handlers to be re-runnable. 
- **Claim idempotency.** Same user re-POSTs same token after success → 200 with same `enrollment_id`. (Token cleared; if you want replay you'd match `claimed_by_user_id==me && status=='claimed'`; my token-cleared check must run *before* token lookup on retry... see note.) 

> *Subtlety on claim retry:* once `claim_token_hash` is cleared on success, a client retry won't find the row by token. To make claim retries idempotent for the *same* user, match first on `(claimed_by_user_id=me AND status='claimed' AND <token was this gift>)` — but you can't re-derive gift from a cleared token. Pragmatic approaches: (a) don't clear token immediately; mark `token_used_at`, retain hash briefly for idempotent replay, clear on a sweeper; or (b) client should treat **409 "already claimed by you"**... but with cleared token it'd be 404. **Recommendation:** keep a `claim_token_hash_used` history or set `token_used_at` and keep hash until swept, so a same-user retry can be matched. Simpler: keep hash, flip status, and in §G check `status=='claimed' && claimed_by==me` *and* token match → 200. Choose one; just don't 404 a legitimate retry.

---

## 11. Security & privacy checklist

- HTTPS everywhere; secure/httpOnly cookies for sessions; CSRF protection on cookie-auth POSTs; `SameSite`. 
- Recipient token: high entropy, hashed at rest, single-use, TTL, rate-limited, not logged, POST-in-body, stripped from URL, optional fragment. 
- Claiming requires authenticated, **email-verified** recipient. 
- No PII/secrets in logs/errors; redact; structured logs. 
- Webhook signature verify on raw body; reject replays; timestamp tolerance. 
- Input validation + output escaping; parameterized SQL; no raw HTML in emails; sanitized plain-text message; no open redirects. 
- **Email abuse** (§7): rate limits, verified buyer, suppression list, opt-out, no arbitrary links, "not expecting this?" 
- **Authorization:** object-level checks; don't leak existence (404 vs 403). 
- **Retention/privacy:** minimize stored recipient PII; consider nulling `recipient_email` after claim + retention; hashing; GDPR/CAN-SPAM; document lawful basis for sending to recipient; honor suppression. 
- **Audit:** `gift_events`; admin actions logged. 

---

## 12. Failure modes & edge cases

| Situation | Behavior |
|---|---|
| Buyer pays, `success_url` redirect lost | Webhook still marks `paid`; reconciliation sweep backstops. |
| Webhook delivered twice / replayed | `processed_stripe_events` dedupe; idempotent transition; 200. |
| Webhook arrives out of order | Don't assume order; re-fetch from Stripe; no-op if already in target state. |
| Stripe call succeeds, DB commit fails after session create | Orphan session not payable; safe; reconciliation. |
| DB committed `paid`, email send fails | Outbox retried; `paid` already durable; `notified_at` unset; re-queue; admin resend. |
| Recipient opens link twice / email scanner prefetches | Preview read-only; only `POST /claim` consumes; second claim same user → 200. |
| Two people claim same token concurrently | Row lock + status check + `UNIQUE`; one wins; other 409. |
| Claim token expired | 410; buyer resend rotates token; not auto-refund. |
| `payment_status != 'paid'` on `checkout.session.completed` | Don't mark paid; wait for async success; handle async failed. |
| Payment method delayed (async) | `async_payment_succeeded` → paid; `async_payment_failed` → payment_failed. |
| Full refund before claim | `refunded`; invalidate token; no enrollment. |
| Full refund after claim | `refunded`; revocation policy (revoke gift-created enrollment); notify; note access already used. |
| Partial refund | record; don't auto-revoke (policy). |
| Dispute/chargeback | policy; revoke + alert. |
| Recipient already enrolled | mark claimed; no duplicate; note refund option. |
| Course removed/archived after payment | don't 500; policy (still grant vs. refund). |
| Recipient has no account | frontend keeps token; signup; verify email; then claim; or claim-signup endpoint. |
| Recipient claims with different email than `recipient_email` | policy: default allow (token is credential); optional `require_email_match`. |
| Buyer cancels Stripe checkout | `checkout.session.expired`; `cancel_url`; gift `cancelled`/retryable. |
| Invalid recipient email | 422; can't email; policy on bounce (suppress). |
| Email bounce/complaint | provider webhook; `notified_at` not set; retry vs. flag; suppression; buyer notified. |
| Gift to self | policy; block or allow. |
| Concurrent duplicate `POST /gifts` (double-click) | `Idempotency-Key` + `client_request_id` unique; single gift/session. |
| Stripe price changed after gift created | snapshot at purchase; unaffected. |
| Clock skew on token TTL | server time; `timestamptz`. |

---

## 13. Minimal reference pseudocode (framework-agnostic)

```python
# POST /gifts
def create_gift(user, body, idem_key):
    validate(body); course = get_purchasable_course(body.course_id) or raise NotFound
    if idem_key and (replay := idempotency_replay(user.id, idem_key, body)): return replay
    gift = db.tx(lambda tx: tx.insert_gift(status="pending_payment", ..., buyer_user_id=user.id))
    try:
        session = stripe.checkout.Session.create(
            mode="payment",
            line_items=[{"price": course.price_id, "quantity": 1}],
            success_url=f"{APP}/gifts/{gift.id}?status=success",
            cancel_url=f"{APP}/gifts/{gift.id}?status=cancelled",
            customer_email=user.email,
            client_reference_id=str(gift.id),
            metadata={"gift_id": str(gift.id), "type": "course_gift"},
            idempotency_key=f"gift:{gift.id}:checkout",
        )
    except StripeError:
        db.tx(lambda tx: tx.update_gift(gift.id, status="cancelled")); raise BadGateway
    db.tx(lambda tx: tx.update_gift(gift.id, stripe_checkout_session_id=session.id))
    resp = {"gift_id": str(gift.id), "status": "pending_payment", "checkout_url": session.url}
    if idem_key: idempotency_store(user.id, idem_key, body, resp)
    return Created(resp)

# POST /webhooks/stripe
def stripe_webhook(raw_body, sig_header):
    try: event = stripe.Webhook.construct_event(raw_body, sig_header, STRIPE_WEBHOOK_SECRET)
    except stripe.SignatureVerificationError: return BadRequest
    def work(tx):
        inserted = tx.insert_processed_event(event.id, event.type, on_conflict="nothing")
        if not inserted: return  # replay -> still 200
        if event.type == "checkout.session.completed":
            s = event.data.object
            if s.payment_status == "paid":
                mark_paid_and_queue_email(tx, s.metadata.gift_id, s)
        elif event.type == "checkout.session.async_payment_succeeded":
            mark_paid_and_queue_email(tx, event.data.object.metadata.gift_id, event.data.object)
        elif event.type == "checkout.session.async_payment_failed":
            tx.set_gift_status(event.data.object.metadata.gift_id, "payment_failed")
        elif event.type == "checkout.session.expired":
            tx.set_gift_status_if(event.data.object.metadata.gift_id, "pending_payment", "cancelled")
        elif event.type in ("charge.refunded", "refund.created"):
            handle_refund(tx, event)            # full -> refunded + revoke policy
        elif event.type == "charge.dispute.created":
            handle_dispute(tx, event)
        tx.mark_event_processed(event.id)
    try:
        db.tx(work); return OK
    except TransientError:
        return ServerError                      # don't mark processed; let Stripe retry

# POST /gifts/claim
def claim(user, token):
    require_verified(user)
    token_hash = sha256(token.encode())
    def work(tx):
        gift = tx.select_for_update_gift_by_token_hash(token_hash)
        if gift is None: raise NotFound
        if gift.status == "claimed":
            if gift.claimed_by_user_id == user.id: return result(gift, tx.find_enrollment(user.id, gift.course_id))  # idempotent
            raise Conflict
        if gift.status != "paid": raise Conflict
        if gift.claim_expires_at and gift.claim_expires_at < now(): raise Gone
        enr = tx.insert_enrollment_on_conflict_nothing(user.id, gift.course_id, source="gift", gift_id=gift.id)
        tx.update_gift(gift.id, status="claimed", claimed_by_user_id=user.id, claimed_at=now(), claim_token_hash=None)
        tx.insert_gift_event(gift.id, "claimed", actor=f"recipient:{user.id}")
        tx.insert_outbox("gift.claimed.buyer_notify", gift.id, dedupe_key=f"claimed:{gift.id}")
        return result(gift, enr)
    return db.tx(work)   # map UniqueViolation/SerializationFailure -> re-read -> 200/409
```

---

## 14. Testing checklist

- **Unit:** state machine transitions; token gen/verify; email normalization; message sanitization; money handling. 
- **Stripe (test mode + CLI replay):** `checkout.session.completed` paid → paid + email queued; `payment_status != paid` no-op; **duplicate event** → single effect; **out-of-order**; `async_payment_succeeded/failed`; `expired`; `charge.refunded` full/partial; `dispute`; **bad signature → 400**; transient error → 500 + retry. 
- **Idempotency:** same `Idempotency-Key` replay; same key different body → reject; **double-submit claim** (sequential + concurrent); concurrent claims same token (one wins); duplicate webhook. 
- **Claim security:** expired token; used token; tampered token; claim while logged out → 401; unverified email; claim into wrong account; preview doesn't consume; token not in logs; constant-time; rate limit. 
- **Payment integrity:** can't reach `paid` without webhook; can't claim unpaid; can't claim refunded/cancelled; recipient already enrolled; course removed. 
- **Email:** queued in same txn; sent once (dedupe); retry on provider failure; `notified_at`; **no raw token in DB-at-rest hash/logs**; escaped message; opt-out. 
- **Concurrency:** `SELECT FOR UPDATE`, `ON CONFLICT`, unique constraints; two concurrent `POST /gifts` with same key. 
- **Reconciliation:** kill webhook, run sweep, gift recovered. 

---

## 15. Rollout

1. **Migration:** add `gifts`, `gift_events`, `outbox`, `processed_stripe_events`, `idempotency_keys`; add `source`/`gift_id` + `UNIQUE(user_id,course_id)` to `enrollments`. No data migration. 
2. **Feature flag** `gift_a_course` off; register Stripe webhook events (test → prod, separate secrets); add email template. 
3. **Worker:** drain outbox; run reconciliation sweep; monitor webhook lag + email failures. 
4. **Enable** for internal → small % → all. 
5. **Observability:** dashboards for `pending_payment→paid`, `paid→claimed`, webhook retries, email failures, refunds; alerts on stuck `pending_payment` with Stripe `paid`, and `paid` without `notified_at`. 

---

## 16. Open questions / decisions you should confirm

1. **Framework/ORM** (FastAPI/SQLAlchemy, Django, Flask/…) and your **existing `users`/`courses`/`enrollments`** schema — I'll map names precisely once known. 
2. **Guest checkout** for buyers, or must the buyer have an account? 
3. **Guest recipients:** claiming requires an account — confirm recipients can self-signup, or should claim auto-create? 
4. **Email match:** must the claiming account's email equal `recipient_email`, or is the link alone sufficient? (Default here: link + auth is enough; offer `require_email_match`.) 
5. **Recipient email verification** required before claim? (My recommendation: yes.) 
6. **Claim TTL** (e.g. 90 days) and resend policy; auto-`expired` vs. resend-only. 
7. **Refund policy:** buyer self-serve cancel+refund before claim? after claim? auto-revoke enrollment on refund? partial refunds? dispute handling? 
8. **Already-enrolled recipient:** claim no-op + flag for refund, or block gifting to existing members at creation? 
9. **Self-gift** allowed? **Anonymous** gifting? **Gift message** content policy/max length? 
10. **Price source:** gift uses current course price; any gift-specific pricing? tax (Stripe Tax)? currency? 
11. **Scheduling** (`send_at`) — in scope? 
12. **Multiple recipients per payment** — in scope? 
13. **Notifications:** does buyer get notified on claim? recipient get reminders? preferences? 
14. **Course availability** at claim time if course archived/removed; **enrollment expiry** on granted access. 
15. **Legal:** GDPR/CAN-SPAM handling, recipient data retention, suppression list. 

---

### What I'd build first (smallest correct slice)
`gifts` table + `POST /gifts` (Checkout, `mode=payment`, metadata, idempotency) + **verified** `checkout.session.completed` webhook (dedupe, txn, outbox) + outbox worker sending a hashed-token claim email + `POST /gifts/claim/preview` (read-only) + `POST /gifts/claim` (auth, `SELECT FOR UPDATE`, `ON CONFLICT`, idempotent) + `status` endpoint. Add `resend`, `cancel`, `refund` handling, reconciliation sweep, and admin tools after. Everything above is consistent with that slice and grows without redesign.

If you give me your framework/ORM and existing schema (or point me at the repo once it's populated), I can convert this into concrete migrations, route handlers, and wiring for your stack — and, if you want, actually implement it.
