# Gift a course — feature design

Mode: Feature design. Depth: standard. Scale tier: small (new feature; platform scale not given).
Platform: Python API (framework-neutral) + PostgreSQL + Stripe. No repository provided; the existing
platform's structure is assumed; module names and existing-entity names are illustrative (A1).

SUMMARY
- Buyer pays once for a full course gift via a Stripe Checkout Session; nothing is granted to the
  buyer. Stripe tells us the payment succeeded via a signed, at-least-once webhook; we then email
  the recipient a single-use, hashed, time-limited claim link.
- Nothing is granted at purchase. The recipient claims the gift; in one PostgreSQL transaction we
  atomically flip the gift to claimed and insert a course entitlement for the recipient, then emit
  an event. No network call to Stripe is on the claim path.
- Reliability comes from a PostgreSQL transactional outbox + idempotent consumers + a claim keyed
  on an unguessable token with a conditional UPDATE + webhook-event dedupe + a reconciliation job.
  No new datastore, no new service, no distributed saga.

Follows: C4 container view; modular monolith; REST over HTTP + RFC 9110; RFC 9457 problem details;
OpenAPI contract; Idempotency-Key; transactional outbox; idempotent consumer; at-least-once delivery
+ reconciliation; conditional update / row lock for atomic state transitions; single-use hashed
capability token; UNIQUE constraints; compensating action (refund); Stripe signed webhooks
(signature verification, raw body, fast ack, async processing); OpenTelemetry; SLOs; OWASP ASVS /
STRIDE. No saga: claim is a single local transaction and nothing crosses services on the claim path.

Constraint N1 (by request): Python API + PostgreSQL + Stripe
Simpler alternative       : a new gift-service or a separate queue/broker; not needed at this scale
Justified when            : never for a single feature; the stack is already running (A1, section 2
                            numbers are far below one PostgreSQL + one worker)
Cost here                 : we keep gift logic inside the existing app (a `gifts` module); Stripe
                            remains the source of truth for money and its own events; we add one
                            worker process reusing the same codebase
Fit at stated scale       : yes; see section 2 (gift writes ~0.001/s; nothing strains one Postgres)

## 1. REQUIREMENTS SERVED

Functional requirements (trace every endpoint/job to these):

```text
 ID  Type   Requirement                                                       Served by
F1  func   buyer pays once for a course as a gift, full price       POST /gifts, C3, webhook
F2  func   paid gift emails recipient a claim link + message     outbox J1 + email, C6/C7
F3  func   recipient claims gift into own account -> entitlement POST /gifts/claim
F4  func   claim link single-use, time-limited, re-claimable     token + claim_expires_at
F5  func   buyer can see status, resend, cancel unclaimed+refund GET/POST /gifts/*
N1  stack  Python API + PostgreSQL + Stripe, already running; no new infra    constraint N1, D1
N2  money  exactly one charge, exactly one grant; never lose a paid gift      D3, D4, D7, J4, E5-E9
N3  secure claim token unguessable, stored hashed, single-use, no log leak    D6, section 12
N4  avail  purchase + claim + email reliable; async email never blocks buy    D2, D3, J1, SPOF table
```

Non-goals: gifting a course to multiple recipients in one payment; recurring/subscription gifting;
guest checkout for the buyer (buyer must be authenticated, A7); letting the recipient choose a
different course; partial refunds; multi-currency/FX; cohort/dated-course scheduling; gifting
content that isn't a purchasable course. Refunds after claim are a separate support flow.

Assumptions (labeled; verify against your platform):
```text
A1  no repo provided; existing auth (session/OAuth2), email infra, and `entitlement` table assumed
A2  scale unknown; for math assume 10,000 purchases/day platform-wide, gifts=1%=>100/day, peak 3x
A3  claim TTL default 30 days (claim_expires_at), configurable per gift within platform bounds
A4  accounts have a verified email; recipient may not have an account yet (claim page allows signup)
A5  single currency; money in integer minor units; course price snapshot at purchase (A6); no FX
A6  price + currency copied onto gift at purchase; later price changes don't affect this gift
A7  buyer is authenticated; recipient authentication happens at claim time, not purchase time
A8  Stripe = classic snapshot webhooks (`stripe.Webhook.construct_event`); no Connect; no card data
```

## 2. NUMBERS (napkin math; all inputs are assumptions, not measurements)

```text
gift writes   : 100/day / 86,400 s                         = 0.0012/s avg; 300/day peak = 0.0035/s
stripe calls  : ~1 checkout + ~0-1 refund per gift         = ~100-200 outbound calls/day
stripe events : ~4-6 events/gift x 100                     = ~400-600 inbound webhooks/day ~ 0.007/s
emails        : claim + buyer receipt + ~1 reminder + ...  = ~300/day, async, off critical path
storage       : ~30 KB/gift (row + ~8 audit + ~5 stripe_event + email_log + token + entitlement)
              : 100/day x 30 KB = 3 MB/day = ~1.1 GB/yr raw; x3 replication ~3.3 GB/yr; x5yr ~16 GB
claim tokens  : one 32-byte token per gift; SHA-256 hash stored (32 B); plaintext only in the email
```
Arithmetic verified with `scripts/napkin.py` (rps, storage, avail, chain). Conclusion: nothing here
forces sharding, caching, or a separate queue; one PostgreSQL + one stateless API + one worker fits
N4 with large headroom. The realistic failure points are Stripe and the email provider (both
async + retried + reconciled), not our capacity. Stripe/email rate limits: verify current vendor
numbers; we are orders of magnitude below any plausible limit (A2). No prices are quoted; Stripe
fees and your course margin are out of scope and must be checked against Stripe's current docs.

## 3. FEATURE SHEET

```text
Feature F1-F5: Gift a course
Actors     : buyer (authenticated; pays; not entitled to recipient's gift), recipient (claims;
             may not have an account yet; becomes entitled), Stripe (payment + webhooks),
             email provider (delivers claim link; reports bounces), support/admin (view, refund)
Rules      : one-time full-price payment; nothing granted to buyer; entitlement granted only at
             claim; claim once; claim TTL; single-use token; idempotent everywhere; no 3rd-party
             call inside a DB transaction; no card data on our servers
Data       : gift(...), gift_event(...), stripe_event(...), outbox(...), email_log(...),
             idempotency_key(...), entitlement(user_id, course_id, source, source_ref, ...);
             UNIQUE(gift.claim_token_hash); UNIQUE(entitlement.user_id, course_id);
             UNIQUE(stripe_event.event_id); UNIQUE(outbox...); see section 7/15 for full schema
States     : pending_payment -> unclaimed -> claimed | expired | cancelled | refunded | revoked;
             pending_payment -> payment_failed (retryable); cancelled -> refunded; see section 4
Endpoints  : POST /gifts; POST /gifts/{id}/checkout; GET /gifts; GET /gifts/{id};
             POST /gifts/{id}/resend; POST /gifts/{id}/cancel; GET /gifts/claim-info?token=...;
             POST /gifts/claim; POST /gifts/decline; POST /webhooks/stripe; see section 7
Events     : gift.paid, gift.claim_email_requested, gift.claimed, gift.expired, gift.cancelled,
             gift.refunded, gift.revoked, gift.email_bounced (outbox; CloudEvents-style envelope)
Jobs       : J1 outbox drain; J2 claim-expiry sweeper; J3 reminder sender; J4 reconciliation;
             J5 dead-letter replay; see section 8
Edge cases : E1-E12 section 9; top ones: paid-but-no-email, claim-vs-cancel race, duplicate
             webhook, claim twice, refund-after-claim, bounced claim email, recipient already has
             course, course removed, clock, idempotent retry
Tests      : section 13
```

## 4. COMMUNICATION MAP and ARCHITECTURE

Who talks to whom, how, timeouts, retry, idempotency, failure. One row per arrow (C-edges below).

```text
#   From -> To               Style  Protocol    Timeout Retry       Idempotent by
C1  Buyer -> Gifts API       sync   HTTPS JSON  10 s    client 1x   Idempotency-Key
C2  Gifts API -> PostgreSQL  sync   SQL tx      2 s     none in tx  transaction
C3  Gifts API -> Stripe      sync   HTTPS+TLS   5 s     2x+jitter   Stripe-Key=gift id
    (create session/refund, OUTSIDE any DB tx)
C4  Stripe -> Gifts API      async  HTTPS POST  -       Stripe 3d   event id + signature
    (signed webhook, raw body, respond fast, retried)
C5  ... -> outbox            async  same tx     -       relay       event id
C6  Outbox worker -> Email   sync   HTTPS/SMTP  5 s     3x+jitter   message key
    provider
C7  Email provider -> Recip. async  email       -       provider    -
C8  Recipient -> Gifts API   sync   HTTPS JSON  10 s    client 1x   token + conditional update
    (GET claim-info; POST claim; POST decline)
C9  Stripe -> Buyer browser  sync   redirect    -       -           -
```
On failure (per edge): C1 show error; C2 rollback + 503; C3 503 + reconcile J4 + no third-party
in tx; C4 ack 200 once stored + retry + J4; C5 at-least-once + idempotent consumer + DLQ; C6 DLQ
+ alert + retry no-4xx; C7 bounce -> notify + suppress; C8 401/404/409/410/429 + retry-safe;
C9 webhook is source of truth, not the redirect. Retry cap + backoff + jitter; one layer. 
```
Rules applied (from standards): synchronous only where caller needs the answer and callee is fast;
async for slow/third-party/fan-out; nothing third-party inside a transaction; never "dual write";
every cross-process call has a timeout shorter than its caller; retries only on idempotent calls
with backoff + jitter + cap at one layer; outgoing effects only after commit; webhooks in =
verify signature, store event id, ack fast, process async. 

Trust boundaries: Internet | API | PostgreSQL | third parties (Stripe, email). See section 12.

Architecture (container level; arrows labeled; see communication map for the rest). 

Purchase + payment path:
```text
              ┌────────────────────────────────┐
              │ Buyer                          │
              │ web/app, logged in             │
              └────────────────┬───────────────┘
                               │ C1 POST /gifts (sync HTTPS, Idempotency-Key)
                               ▼
              ┌────────────────────────────────┐
              │ Gifts API                      │
              │ Python stateless, existing app │
              └────────────────┬───────────────┘
                               │ C2 SQL tx + C3 Stripe call (sync; no 3rd-party inside tx)
               ┌───────────────┴───────────────┐
               ▼                               ▼
┌───────────────────────────┐   ┌───────────────────────────┐
│ PostgreSQL                │   │ Stripe                    │
│ gift + outbox + ...       │   │ external; hosted checkout │
└───────────────────────────┘   └───────────────────────────┘
```

Webhook + email + claim path:
```text
┌────────────────────────────────────────────────────┐
│ Stripe                                             │
│ external provider                                  │
└──────────────────────────┬─────────────────────────┘
                           │ C4 signed webhooks (async, at-least-once, retried)
                           ▼
┌────────────────────────────────────────────────────┐
│ Gifts webhook                                      │
│ verify sig, store event + outbox, ack 200          │
└──────────────────────────┬─────────────────────────┘
                           │ C5 same-transaction outbox row, drained SKIP LOCKED
                           ▼
┌────────────────────────────────────────────────────┐
│ Outbox worker                                      │
│ Python worker, at-least-once, idempotent consumers │
└──────────────────────────┬─────────────────────────┘
                           │ C6 send claim email (sync HTTPS, retry + backoff, message key)
                           ▼
┌────────────────────────────────────────────────────┐
│ Email provider                                     │
│ external transactional email                       │
└──────────────────────────┬─────────────────────────┘
                           │ C7 claim-link email to recipient
                           ▼
┌────────────────────────────────────────────────────┐
│ Recipient                                          │
│ web/app; GET claim-info + POST /gifts/claim        │
└──────────────────────────┬─────────────────────────┘
                           │ C8 claim (sync HTTPS, auth, atomic, single-use token)
                           ▼
┌────────────────────────────────────────────────────┐
│ Gifts API + PostgreSQL                             │
│ claim tx: gift + entitlement + outbox, same tx     │
└────────────────────────────────────────────────────┘
```

Deployables: existing stateless Python API (add `gifts` module + `POST /webhooks/stripe` route),
one PostgreSQL (existing), one Python worker process (new, same codebase, drains outbox; no broker
needed at N4; can sit behind an existing queue later, D2). Stripe hosted Checkout page (external).
Email provider (external; reuse existing notification infra if present). Nothing else new.

## 5. STATE MACHINE (gift lifecycle; every change caused by exactly one endpoint/job/event)

```text
pending_payment --checkout completed + payment_status=paid [D3]--> unclaimed
pending_payment --payment_failed / checkout.session.expired--> payment_failed
payment_failed  --buyer retries POST /gifts/{id}/checkout---> pending_payment
unclaimed       --recipient claims [single-use token, atomic]-> claimed
unclaimed       --claim TTL passes [sweeper J2]-------------> expired
unclaimed       --buyer cancels [atomic] / recipient declines> cancelled
unclaimed       --Stripe refund / dispute lost--------------> revoked
cancelled       --refund confirmed [webhook]----------------> refunded
claimed         --Stripe refund / dispute lost [revoked]----> revoked
unclaimed       --email bounced [no state change; notify buyer; can resend or cancel]
terminal        : claimed (normally) | expired | refunded | revoked
```
Note ordering: `unclaimed` is reachable only after payment is confirmed by the Stripe webhook
(D3); claim requires `status='unclaimed' AND claim_expires_at > now()`. `claimed` does not
auto-revoke on later dispute unless policy says so; `revoked` removes only gift-sourced entitlement.

## 6. REQUEST FLOWS (sequence diagrams; numbered steps match section 4 communication map)

### P1 Purchase -> payment -> webhook -> claim email (F1, F2, N2, N4, D2, D3, D7)

```text
Buyer          Gifts API        PostgreSQL          Stripe        Outbox      Email prov.
  │ 1 POST /gifts ──▶│                │                │            │            │
  │  Idem-Key,body   │                │                │            │            │
  │                  │─2 BEGIN        │                │            │            │
  │                  │─3 idem check──▶│                │            │            │
  │                  │─4 insert gift──▶│               │            │            │
  │                  │  pending_payment│                │            │            │
  │                  │─5 store idem───▶│                │            │            │
  │                  │─6 COMMIT       │                │            │            │
  │                  │─7 create checkout session (Stripe-Key=gift id,metadata.gift_id)─▶│
  │                  │◀─ checkout_url ─│               │            │            │
  │                  │─8 update checkout_session_id ───▶│            │            │
  │◀─ 201 checkout_url─│               │               │            │            │
  │                                                     │            │            │
  │ 9 redirect to Stripe hosted page ───────────────────▶│            │            │
  │                   [ buyer pays on Stripe; card data never reaches us; A8 ]   │
  │                                                     │            │            │
  │                  │◀══ C4 checkout.session.completed (payment_status=paid, async)══│
  │                  │ BEGIN;10 insert stripe_event(event_id);ON CONFLICT skip ◀──│
  │                  │ 11 mark unclaimed [WHERE pending_payment AND session matches]  │
  │                  │ 12 insert outbox gift.paid + gift.claim_email_requested  ▶│
  │                  │ 13 COMMIT; ack 200 once stored  │            │            │
  │                                                     │            │            │
  │                  │                                 │─J1 drain──▶│            │
  │                  │                                 │            │─C6 send───▶│
  │                  │                                 │            │  claim link│
  │                  │                                 │            │  + message │
  │                  │                                 │            │            │
  │ (buyer notified separately: receipt + "gift sent")  │            │            │
```
Step 7 failure (Stripe down/timeout after COMMIT at 6): return 503; gift stays `pending_payment`;
client retries same `Idempotency-Key`; handler resumes step 7 with Stripe-Key=gift id (no duplicate
session, verified Stripe idempotency); J4 reconciliation backstop. Webhook at C4 can arrive before
step 8 commits; correlate by `metadata.gift_id`; C4 handler retries; J4 backstop; no gift lost.

### P2 Claim into account (F3, F4, N2, D4, D6)

```text
Recipient      Gifts API        PostgreSQL          (no Stripe call on this path)
  │ open claim link (email)                                                    │
  │ GET /gifts/claim-info?token=... ─▶│ safe read; 404 invalid; 410 expired;  │
  │◀─ preview (course, buyer, msg, expiry, status; no token echo) ────────────│
  │ [if not signed in: signup/login, preserving token; verified email A4]      │
  │ POST /gifts/claim {token} ──────▶│ (auth recipient; rate limited; CSRF)   │
  │                                  │ BEGIN                                   │
  │                                  │ hash token; SELECT ... FOR UPDATE       │
  │                                  │ UPDATE gift SET status=claimed,         │
  │                                  │  claimed_by, claimed_at                 │
  │                                  │ WHERE status='unclaimed'                │
  │                                  │  AND claim_expires_at > now()           │
  │                                  │  AND claim_token_hash=:h                │
  │                                  │ if 0 rows -> see errors (already/... )  │
  │                                  │ INSERT entitlement(...,'gift',gift_id)  │
  │                                  │  ON CONFLICT (user_id,course_id)        │
  │                                  │  DO NOTHING                             │
  │                                  │ insert gift_event + outbox gift.claimed │
  │                                  │ store claim result for replay           │
  │                                  │ COMMIT                                  │
  │◀─ 200 {course_id, access, already_had_access?} ───────────────────────────│
  │ [J1 then: notify buyer "gift claimed"; analytics; recipient welcome]       │
```
Replay: same recipient + same token after `claimed` -> 200 with stored result (idempotent), not
409; other user + token after `claimed` -> 409; expired -> 410; cancelled/refunded/revoked -> 409.

### P3 Buyer cancels unclaimed + refund (F5, N2; compensating action; claim-vs-cancel race E6)

```text
Buyer          Gifts API        PostgreSQL          Stripe        Outbox
  │ POST /gifts/{id}/cancel ──▶│ (auth buyer; obj auth; rate limited)         │
  │                            │ UPDATE gift SET status='cancelled',          │
  │                            │  cancelled_at=now(), claim_token_hash=NULL   │
  │                            │ WHERE id=:id AND status='unclaimed'          │
  │                            │ AND purchaser_user_id=:me                    │
  │                            │ if 0 rows -> 409 (already claimed/cancelled) │
  │                            │ + outbox gift.cancelled; COMMIT              │
  │                            │─call refunds.create(charge/payment_intent,   │
  │                            │   amount=full, Stripe-Key=gift-refund-id)───▶│  (OUTSIDE tx)
  │◀─ 202 cancelled; refund pending ─│              │                         │
  │                  │◀══ C4 charge.refunded / refund.updated(succeeded)══════│
  │                  │ UPDATE status='refunded' WHERE status='cancelled'      │
  │                  │ + outbox gift.refunded; notify buyer+recipient; J1     │
  │                                                                            │
  │ [refund API failure: stay 'cancelled', refund_status='failed', retry J4,  │
  │  alert; claim already disabled; never auto re-enable claim]               │
```
Only one of claim / cancel wins because both `UPDATE ... WHERE status='unclaimed'`. Claim first ->
cancel 409. Cancel first -> claim 409/410. `POST /gifts/decline` (recipient, token) takes the same
cancelled path with refund to buyer; recipient never needs buyer credentials.

### P4 Outbox worker (J1; at-least-once; idempotent; D2)

```text
Worker        PostgreSQL          Consumer (email/notify/analytics)
  │ BEGIN; SELECT * FROM outbox WHERE processed_at IS NULL AND failed_at IS NULL   │
  │   ORDER BY id LIMIT :n FOR UPDATE SKIP LOCKED ──▶│                              │
  │◀─ rows ────────────────────│                                                    │
  │ dispatch by type ──────────────────────────────▶│ (insert claim key first;     │
  │                                                 │  call provider; mark sent)   │
  │ UPDATE outbox SET processed_at=now() WHERE id=:id (same or separate tx) ──▶│   │
  │ COMMIT                                          │                              │
  │ [consumer crash after acting before ack -> redelivered -> no-op by unique key] │
  │ [attempts++ on failure; after N -> failed_at + DLQ flag + alert; J5 replay]    │
```
If the platform already runs a broker, relay outbox->broker->workers; the outbox row and event id
stay the same; consumers remain idempotent. 

## 7. ENDPOINT CARDS (REST; HTTPS; JSON; RFC 9110; one error shape RFC 9457 `problem+json`)

Common: auth = existing session/OAuth2 (buyer/recipient); server-side object-level authorization
(404 not 403 for objects you can't see); validate on schema at edge; body size limits; parameterized
SQL; `Content-Type: application/json`; UTC ISO-8601 timestamps; CSRF on cookie sessions; 
`429 + Retry-After`; `503` on DB/Stripe timeout (retry safe); errors `{type,title,status,detail,
code,instance}`; no PII/token in logs. 

```text
POST /gifts                                              feature F1/F2, decisions D3 D4 D7
Auth       : buyer session; buyer != nothing; recipient email validated (format, normalized lower)
Input      : header Idempotency-Key (required, <=255); body {course_id, recipient_email,
             message? <=500 chars, claim_ttl_days? default 30 (A3, bounded)}; <=2 KB
Limits     : per buyer + per IP rate limit; 429
Steps      : 1 validate input                       -> 400
           2 course exists, published, purchasable   -> 404 / 409 course_not_purchasable
           3 recipient_email != buyer email? (allowed but flagged); basic sanity
           4 BEGIN; look up idempotency (scope,key); if found return stored response (D7)
           5 reject same key + different payload     -> 422
           6 gift_id=uuid; snapshot price+currency (A5,A6); INSERT gift pending_payment;
             INSERT idempotency; COMMIT              (no 3rd-party call inside tx)
           7 call Stripe create checkout session mode=payment, line_items price_data,
             client_reference_id=gift_id, metadata{gift_id,type=gift,course_id},
             success_url=.../gifts/pending?session_id={CHECKOUT_SESSION_ID}, cancel_url=...,
             customer_email=buyer; Stripe-Key=gift-checkout-<gift_id>; timeout 5s (C3)
                                                    -> 503 (retryable; idempotent; J4)
           8 UPDATE gift.checkout_session_id; COMMIT
           9 store idempotency response; 
Response   : 201 {gift_id, status=pending_payment, checkout_url, amount, currency, claim_ttl_days}
Side effects: after commit + Stripe: nothing user-visible yet; email only after C4 paid (D3)
Errors     : 400,401,404,409,422,429,503
Retry safe : yes, by Idempotency-Key (kept >=24h); Stripe-Key=gift id prevents dup session (A8)
Budget     : p95 < 500 ms excl. Stripe redirect; observe gift_id, idem key, outcome
```
```text
POST /gifts/{id}/checkout                                feature F1, D3, retry payment
Auth       : buyer session; object auth (purchaser); id uuid
Input      : no body
Limits     : rate limit; 
Steps      : 1 load gift; must be status=payment_failed (or pending_payment w/o live session)
             -> 409
           2 create NEW Stripe checkout session same gift (Stripe-Key unique per attempt id);
             update checkout_session_id; 
Response   : 200 {checkout_url}
Errors     : 401,404,409,503
Retry safe : creates a new session; only one session can complete; conditional
             UPDATE ... WHERE status='pending_payment' AND checkout_session_id=:sid on webhook
```
```text
GET /gifts                                               feature F5, buyer list
Auth       : buyer session; only own gifts
Input      : cursor pagination (keyset on created_at,id); page size cap; 
Steps      : 1 query purchaser_user_id=:me ORDER BY ...; no token in output
Response   : 200 {items:[{gift_id,course_id,recipient_email(masked?),status,...}],next_cursor}
Errors     : 401,429
Retry safe : yes (read)
```
```text
GET /gifts/{id}                                          feature F5, buyer view
Auth       : buyer session; object auth; 404 not 403
Steps      : 1 load; return status, amounts, claim sent_at, claimed_at, refund_status; no token
Response   : 200 {...}
Errors     : 401,404
Retry safe : yes (read)
```
```text
POST /gifts/{id}/resend                                  feature F5, N2
Auth       : buyer session; object auth; rate limited per gift + per buyer
Input      : optional {recipient_email} (re-validated); 
Steps      : 1 load; must be status='unclaimed'          -> 409
           2 if email changed: update recipient_email; 
           3 rotate token: token_version++, claim_token_hash=sha256(new); OLD EMAIL LINK INVALID
           4 extend claim_expires_at? (policy; default keep; option reset to now+TTL) 
           5 enqueue gift.claim_email_requested (J1); 
Response   : 202 {sent_to(masked), token_version}
Errors     : 401,404,409,429,503
Retry safe : resend rate limit; rotation means last call wins; 
```
```text
POST /gifts/{id}/cancel                                  feature F5, N2, P3
Auth       : buyer session; object auth; rate limited
Steps      : atomic UPDATE ... WHERE status='unclaimed' -> 409; disable claim; clear token;
             + outbox; then Stripe refund OUTSIDE tx (Stripe-Key=gift-refund-<gift_id>);
Response   : 202 {status=cancelled, refund=pending}
Side effects: claim email link stops working immediately; buyer notified on refund.updated; 
Errors     : 401,404,409,503 (refund failure -> cancelled + refund_status=failed + retry J4)
Retry safe : yes; conditional update + Stripe-Key; 
```
```text
GET /gifts/claim-info?token=...                          feature F3/F4, safe read
Auth       : none required for preview; rate limited per token + per IP; no token echo in response
Input      : token (query); Referrer-Policy: no-referrer; token scrubbed from logs
Steps      : 1 hash token; lookup; validate not expired/claimed/cancelled
Response   : 200 {course{title,...}, buyer_display_name, message, expires_at, status} 
             404 invalid token (don't reveal existence); 410 expired; 409 already_claimed
Errors     : 404,410,409,429
Retry safe : yes (read; no mutation)
```
```text
POST /gifts/claim                                        feature F3/F4, N2, D4 D5 D6, P2
Auth       : recipient session (existing or just-created+verified A4); CSRF; rate limited per token
             + per IP + per user; 
Input      : body {token}; <=1 KB; token scrubbed from logs
Steps      : 1 validate input                         -> 400
           2 hash token; BEGIN; SELECT ... FOR UPDATE
           3 conditional UPDATE gift SET claimed... WHERE status='unclaimed'
             AND claim_expires_at>now() AND claim_token_hash=:h
             rows=0 -> route: replay-if-same-user(200) | 409 | 410 | 404
           4 course still exists & purchasable-for-claim -> else 409 + mark for refund review
           5 INSERT entitlement(user_id=recipient, course_id, source='gift', source_ref=gift_id)
             ON CONFLICT (user_id,course_id) DO NOTHING (already_had_access=true)
           6 gift_event + outbox gift.claimed; single-use via status; store claim result
             (token retained hashed, for same-user replay; status blocks re-claim)
           7 COMMIT
Response   : 200 {course_id, access_granted, already_had_access, gift_id}; 
             (idempotent replay returns same 200)
Side effects: after commit: notify buyer, welcome recipient, analytics (J1); NO Stripe call
Errors     : 400,401,404,409 already_claimed_by_other/not_claimable/course_unavailable,
             410 expired,429,503 (retry safe: conditional update + unique + replay)
Budget     : p95 < 300 ms; DB time < 50 ms; observe gift_id,user,outcome; metric claims{outcome}
```
```text
POST /gifts/decline                                      feature F4/F5, N2 (recipient declines)
Auth       : recipient session OR token-bearing page; rate limited
Input      : {token}
Steps      : same atomic unclaimed->cancelled as P3 + refund to buyer; notify buyer
Response   : 202 {status=cancelled}
Errors     : 404,409,410,503
```
```text
POST /webhooks/stripe                                    feature N1/N2/F1, D3 D7 D9, P1/P3, A8
Auth       : NO user auth; verify Stripe-Signature (v1 HMAC-SHA256, raw body, endpoint secret
             whsec_..., timestamp tolerance ~5min default; verified Stripe); CSRF-exempt; 
Input      : raw body; no body re-parse before verify; 
Steps      : 1 read raw body + Stripe-Signature header
             2 stripe.Webhook.construct_event(...)      -> 400 on invalid signature (don't ack)
             3 BEGIN; INSERT stripe_event(event_id,type,payload) ON CONFLICT DO NOTHING;
               if already seen -> COMMIT; 200 (dedupe; verified Stripe best practice)
             4 insert outbox row (same tx); COMMIT      
             5 return 200 quickly BEFORE heavy work; processing async in J1 (verified Stripe)
Gift events handled (subset; also dedupe by object id + type; ordering NOT guaranteed; A8):
   checkout.session.completed       : require payment_status==paid (not unpaid); -> unclaimed;
                                      correlate metadata.gift_id + checkout_session_id; 
   checkout.session.async_payment_succeeded : same as completed (delayed methods); 
   checkout.session.async_payment_failed    : -> payment_failed; notify buyer
   checkout.session.expired         : if still pending_payment -> payment_failed
   payment_intent.succeeded         : corroborate; no-op if already unclaimed (state guard)
   payment_intent.payment_failed    : -> payment_failed
   charge.refunded / refund.created / refund.updated(succeeded) : -> refunded (from cancelled);
                                      if refunded after claimed per policy -> revoked + revoke
   refund.failed                    : keep cancelled; refund_status=failed; alert
   charge.dispute.created           : -> revoked; disable claim; revoke gift entitlement; alert
   charge.dispute.closed(won)       : restore prior state + entitlement; (lost) stay revoked
   radar.early_fraud_warning.*      : alert; consider proactive refund; no auto revoke
   unknown event type               : 200; ignore (add fields; don't break)
Response   : 200 {received:true} once stored; 400 invalid signature; never leak internals
Retry safe : yes; event-id dedupe + state-machine guards + idempotent effects; Stripe retries
             (up to 3 days live; sandbox 3x; verified); J4 reconciliation backstop
```
```text
existing POST /webhooks/email (if present)               gift email provider feedback
Steps      : verify provider signature; record bounce/complaint; mark email_log; SUPPRESS address;
             gift.email_bounced; notify buyer (claim email undeliverable E-edge); stop retrying
```

## 8. BACKGROUND JOB CARDS (Python workers; at-least-once; safe re-run; single instance via
PostgreSQL advisory lock or `FOR UPDATE SKIP LOCKED`; jobs never double-act)

```text
J1 outbox drain                trigger: P4; poll every 1s; or after-commit notify
J2 claim-expiry sweeper        every 5 min; UPDATE gift SET status='expired'
                               WHERE status='unclaimed' AND claim_expires_at < now()
                               FOR UPDATE SKIP LOCKED; + outbox; idempotent; notify buyer
J3 reminder sender             every hour; select unclaimed expiring in ~3 days;
                               claim-before-send email_log(gift_id,kind='reminder',token_version)
                               unique; skip if claimed/cancelled/expired; skip if late >2h
J4 reconciliation              nightly + on-demand; 
   (a) gifts pending_payment older than X: re-fetch Stripe session; repair to unclaimed/
       payment_failed; (b) cancelled w/ refund_status!=succeeded: retry refund (Stripe-Key);
       (c) unclaimed paid w/ no claim-email sent: re-enqueue; (d) compare gift payment vs Stripe
       payment_intent/charge + refunds; ALERT on drift (never silently "fix" money); 
       (e) no double entitlement check; 
J5 dead-letter replay          admin/CLI; replay outbox failed rows + email DLQ; audit log
```

## 9. EDGE CASES (E-ids; handling + test; ranked by likelihood x impact; full list kept in repo)

```text
#   Edge case                               Handling                          Test
E1  paid but claim email never sent         outbox + retry + J4; resend;      kill worker; re-run
    (worker crash/provider/commit gap)      notify buyer; gift unclaimed
E2  paid, webhook lost or early             C4 retry + J4; correlate          drop webhook; replay
    (before session id stored)              metadata.gift_id; no lost gift
E3  duplicate / out-of-order webhook        event-id + object+type + state    replay same event
    (delivered twice, retried, reordered)   guards + unique; no-op            twice
E4  claim twice (double click/retry)        idempotent replay same user;      concurrent claim test
                                            conditional update; one grant
E5  two users claim same token concurrently one wins; other 409; no double     parallel claim test
                                            entitlement (UNIQUE)
E6  claim vs cancel/refund race             both WHERE unclaimed; one wins;   claim+cancel parallel
                                            loser 409; no grant if cancelled  test
E7  claim after expiry                      sweeper + claim_expires_at>now()  boundary test
                                            in UPDATE; 410
E8  replay after claimed                    same-user 200 replay; other-user  replay test
                                            409; single-use; retained hashed
E9  recipient already has course            still claimed; entitlement no-op; test
                                            already_had_access; no dup; flag
                                            buyer refund review
E10 claim email bounced / invalid address   bounce webhook; suppress; notify  bounce test
                                            buyer; resend/correct or cancel+
                                            refund; gift still unclaimed
E11 token theft / forwarded link            256-bit; hashed; single-use; TTL; security test
                                            rate limit; auth; no logs; no
                                            echo; D6/D11
E12 course removed/unpublished pay->claim   claim 409 course_unavailable;     test
                                            flag refund review; policy
E13 buyer cancels after claim               409; cancelled-before-claim only; test
                                            post-claim refund = support
E14 refund API failure after cancel         cancelled + refund_status=failed; failure injection
                                            retry J4; alert; claim disabled;
                                            never re-enable claim
E15 dispute/chargeback                      revoked; disable claim; revoke    webhook test
                                            ONLY gift-sourced entitlement;
                                            restore on won
E16 DB down / tx timeout                    rollback; no partial; 503; retry  kill DB
                                            safe (conditional + unique); no
                                            email for uncommitted
E17 Stripe slow/down on C3/C4               timeout+backoff; no 3rd-party in  injection
                                            tx; C4 retry; J4; breaker; 503;
                                            claim unaffected (no Stripe)
E18 scheduled job runs twice/overlaps       advisory lock/SKIP LOCKED; unique re-run job
                                            claim keys; idempotent
E19 clock skew / timezone                   timestamptz UTC; expiry via DB    boundary test
                                            now(); NTP
E20 idempotency key reuse                   same key+payload->stored; same    test
                                            key+diff->422; retention >=24h
E21 recipient email case/unicode/typo       normalize lower; validate;        test
                                            resend corrected + rotate token
E22 wrong amount / currency / partial       require payment_status=paid +     test
                                            amount+currency match snapshot;
                                            else payment_failed + J4 + alert
E23 unknown/future Stripe event             200 ignore; additive; no break    test
E24 n/a gift uses no course capacity        non-goal (cohort out of scope)    n/a
E25 orphan Stripe session                   J4 re-fetch + expire; no gift     injection
                                            effect; Stripe session expires
E26 email provider down                     retry + backoff; DLQ; can't       injection
                                            arrive; gift unclaimed; J4
```

## 10. DECISIONS (six-field blocks; Because cites an ID or number; >=2 options)

```text
D1  Modular monolith, `gifts` module; no new service
    Context   : N1, N4; one new feature; no repo; section 2 shows tiny load
    Options   : (a) add `gifts` module in existing Python app  (b) standalone gift service
    Chosen    : (a)
    Because   : N1 (stack fixed); section 2 gift writes ~0.001/s; claim is one local tx (D4);
                no scaling trigger; splitting adds ops + a shared-DB anti-pattern
    Gave up   : independent scaling/deploy of gifts; isolation; 
    Revisit if: gift writes pass ~1% of platform peak sustained, or a separate team owns gifts,
                or claim+payment need different scaling -> split with its own DB

D2  Transactional outbox + idempotent consumers; no third-party call inside a DB transaction
    Context   : N2, N4, E1-E3, E16-E18; need reliable email + notifications; Stripe + email async
    Options   : (a) in-tx dual write to broker/email  (b) transactional outbox, async worker J1
                (c) call Stripe/email inside tx
    Chosen    : (b)
    Because   : N2 can't lose a paid gift or send claim email before commit; "no network call to a
                third party inside a transaction"; outbox + unique + replay satisfies at-least-once
                + idempotency; section 2 tiny load needs no broker; reuse PostgreSQL (N1)
    Gave up   : event not instantaneous; must run worker J1; consumer must be idempotent; 
    Revisit if: outbox table becomes a hotspot or platform already has a broker -> relay to it

D3  Nothing granted at purchase; payment confirmed ONLY by signed Stripe webhook; fulfill once
    Context   : F1-F3, N2; Stripe docs require webhook-based fulfillment (verified); E2,E3
    Options   : (a) grant on success_url redirect  (b) grant in webhook  (c) grant at claim
    Chosen    : (c) payment->`unclaimed` via webhook (b); entitlement at claim; never (a)
    Because   : Stripe: can't rely on landing page; webhook required; payment_status!=unpaid;
                fulfill once per session, safe concurrent; claim needs no cross-service tx;
                entitlement at claim means recipient access starts when they claim; buyer never
                gets recipient's access; N2
    Gave up   : claim possible only after webhook; brief `pending_payment`; reconciliation needed
    Revisit if: product wants pre-provisioned access before claim -> create entitlement shell at
                paid (still no buyer grant); still revoke on refund/dispute

D4  Claim = single local transaction; atomic conditional UPDATE; no saga
    Context   : F3,F4,N2; E4-E9; recipient entitlement + gift state must be atomic
    Options   : (a) two-phase/saga across services  (b) one PostgreSQL tx, conditional update
    Chosen    : (b)
    Because   : D1 one service + one DB; `UPDATE ... WHERE status='unclaimed'` makes claim/cancel/
                expire mutually exclusive; entitlement UNIQUE prevents double grant; N2;
                no cross-service compensation needed for claim (contrast P3 cancel+refund)
    Gave up   : relies on PostgreSQL correctness; single-writer on gift row (fine at section 2)
    Revisit if: gift data sharded across DBs -> need saga + unique global entitlement store

D5  Entitlement = separate row sourced by gift; UNIQUE(user,course); revoke only gift-sourced
    Context   : F3,N2; E9,E15; user may already own course; dispute revocation
    Options   : (a) flag on user  (b) entitlement table with source/source_ref; revoke precisely
    Chosen    : (b)
    Because   : N2 no double grant; `ON CONFLICT DO NOTHING`; revocation on refund/dispute removes
                only `source='gift' AND source_ref=gift_id`, not independently purchased access;
                claimed + already-owned both succeed
    Gave up   : a join to check access; slightly more rows (section 2 tiny); 
    Revisit if: access model becomes feature-level -> source_ref -> entitlement graph

D6  Claim token = 256-bit random; SHA-256 hashed at rest; single-use; TTL; recipient-only delivery
    Context   : N3,E8,E11; claim link in email is the capability
    Options   : (a) sequential id  (b) random, plaintext at rest  (d) require verified email match
                (c) random, hashed, single-use, TTL, rate limits, auth, no-logs  (see D11)
    Chosen    : (c); see D11 for email matching
    Because   : N3 unguessable + hashed + single-use + TTL + rate limit + no leakage; token only
                emailed to recipient, never returned to buyer API, never logged; POST not GET for
                claim; `Referrer-Policy: no-referrer`; auth required
    Gave up   : token must be transported safely in email; anyone with the link + an account can
                claim unless D11; 
    Revisit if: claim-link theft observed -> enable D11

D11  Email matching for claim (refines D6)
    Context   : N3; E11; A4 verified email; usability vs security
    Options   : (a) capability-only: any authenticated user with token claims  (b) require claiming
                account's verified email == recipient_email  (c) (a)+notify recipient + buyer
    Chosen    : (c) start simple; recommend (b) if threat model demands
    Because   : requirement says recipient claims; N3; (a) simpler for users whose account email
                differs; (b) stronger anti-theft; (c) notifications detect abuse; 
    Gave up   : (a) leaked link + attacker account = stolen gift; (b) recipient must use/verify
                matching email; 
    Revisit if: disputes/theft reports -> switch to (b)

D7  Idempotency at every layer
    Context   : N2; client retries; Stripe at-least-once; outbox at-least-once; E3,E4,E20
    Options   : (a) best-effort once  (b) Idempotency-Key + stored response; natural unique keys;
                conditional updates; event dedupe; consumer unique claims; Stripe-Key; provider
                message keys
    Chosen    : (b)
    Because   : N2 exactly-once effect under at-least-once delivery; verified Stripe idempotency
                (<=255 chars, ~24h; saved response incl 500s v1; verify vendor); no partial effects
    Gave up   : storage for keys + complexity; 
    Revisit if: retention shorter than longest retry -> raise; high key volume -> shard key table

D8  Stripe Checkout Session (mode=payment, one-time), not raw PaymentIntent, not Payment Link
    Context   : F1,N1,A8; reduce PCI scope; no card data; minimize code
    Options   : (a) PaymentIntent + own UI (Stripe Elements)  (b) hosted Checkout Session
                (c) Payment Link  (d) store card for later
    Chosen    : (b)
    Because   : N1 already Stripe; hosted page => no card data on our servers (PCI scope minimal);
                one-time full price; webhook-fulfillment model verified; simpler; 
    Gave up   : less UI control; Stripe-hosted page UX; rely on Stripe; 
    Revisit if: need custom checkout UI -> (a) Elements; reusable one-click -> (d) separate

D9  Refund / cancellation policy (compensating action; cancelled->refunded; revoked on dispute)
    Context   : F5,N2,E6,E13-E15; buyer cancel before claim; recipient decline; dispute
    Options   : (a) no refunds  (b) full refund if unclaimed  (c) refund anytime
    Chosen    : (b) + `revoked` on dispute; post-claim refund = separate support flow
    Because   : N2 money correctness; recipient hasn't received value if unclaimed; atomic state;
                refund OUTSIDE tx + Stripe-Key + webhook confirm + reconciliation (D2); 
                only gift-sourced entitlement revoked (D5)
    Gave up   : no auto-refund after claim; manual support; refund timing depends on Stripe;
    Revisit if: product wants no-questions refund post-claim -> extend + revoke entitlement

D10  Claim expiry + reminder; expired != auto-refund by default
    Context   : F4,A3,N2; E7; holding money unclaimed; fairness
    Options   : (a) no expiry  (b) TTL + sweeper + reminder; no auto refund  (c) auto refund at TTL
    Chosen    : (b)
    Because   : F4; token hygiene; N2; buyer explicitly gifted; `expired` lets buyer cancel+refund;
                reminder J3 reduces surprise; claim atomically checks claim_expires_at
    Gave up   : expired unclaimed payments remain collected unless buyer cancels/refunds; 
    Revisit if: policy wants auto-refund at expiry -> J2 calls refund (D9) + notify
```

## 11. FAILURE MODES

Single point of failure pass (required). Walk purchase path + webhook + email + claim + jobs.

```text
Component        Copies  Zones  Failover            Tested        SPOF?  Fix or accepted risk
DNS + CDN/LB     managed global provider            n/a           no
Gifts API        N       multi  health checks       kill test     no     stateless; no local state
Outbox worker    1+      multi  restart + drain   restart test  no     outbox; >1 worker ok
PostgreSQL       1+1     2      standby promotion   drill         no     RPO/RTO per platform (A1)
Stripe           vendor  vendor provider HA         C4 retry+J4   yes    accepted N4; reconciliation
Email provider   vendor  vendor provider HA         retry + DLQ   yes    accepted N4; async; J1/J4
Webhook secret   1       -      rotate (7d overlap) secret rotate yes    accepted; rotate per policy
Recipient email  -       -      bounce -> resend    bounce test   yes    accepted; notify buyer
Deploy pipeline  1       -      manual runbook      no            yes    document manual deploy
Single engineer  1       -      none                no            yes    runbook; second on-call
```
Residual: no new SPOF introduced; gift inherits platform's PostgreSQL/API availability; Stripe +
email are async-accepted with retry + reconciliation; single-region (A1) accepted. Verify platform
HA + run restore/failover drills (not feature-specific). 

Failure table (component, failure, effect, detect, mitigate):

```text
 # Component       Failure              Effect               Detect          Mitigate
 1 Stripe API      slow/down on C3      purchase 503; gift   timeout; err    5s timeout; retry
                                       pending_payment;     rate; alert     backoff; J4; no
                                       no charge for us                     3rd party in tx
 2 Stripe webhook  delivery fails      unclaimed delayed;   webhook lag;    C4 2xx fast;
   C4              or late             no email yet         J4 pending      retry; J4 reconcile
 3 Stripe webhook  duplicate or        risk double effect   dup metric      event id + object
                   out-of-order                                             +type + state guard
 4 Webhook sig     invalid signature   event rejected       400 rate        verify v1; raw
                                                                            body; rotate secret
 5 Database        down/slow           rollback; 503; no    db errors;      retry safe; no
                                       partial; no email    pool; alert     partial; timeouts
 6 Database        deadlock            one tx retried       deadlock        short tx; retry once
 7 Outbox worker   crash               events delayed       oldest unproc   at-least-once;
                                                            age; alert      restart; SKIP LOCKED
 8 Outbox consumer bug / poison        repeated failure     DLQ count       N retry; failed_at;
                                                                            J5; isolate poison
 9 Email provider  down                claim email delayed  provider err    retry + DLQ; J4;
                                                                            notify buyer later
10 Email           bounce/complaint/   claim can't arrive   bounce hook;    suppress; notify;
   address         invalid address                          metric          resend/cancel; E10
11 Email provider  duplicate send      recipient 2 emails   provider log    message key;
                                                                            email_log unique
12 Claim token     guessed/leaked      unauthorized claim   anomaly;        256-bit; hashed;
                                                            alert           TTL; single-use;
                                                                            auth; rate limit;D11
13 Claim race      two claimants       one wins; loser 409  conflicts       conditional update;
                                                                            UNIQUE entitlement
14 Cancel/claim    race                one wins             conflicts       both WHERE unclaimed
15 Refund API      Stripe refund fails money not returned   refund status;  retry J4; Stripe-
                                                            alert           Key; claim disabled
16 Refund webhook  lost                refunded not         J4; reconcile   retry; reconcile
                                       recorded                             vs Stripe; alert
17 Dispute/        chargeback          money clawed back;   dispute hook;   revoked; disable
   chargeback                          risk                 alert           claim; revoke gift
                                                                            entitlement; restore
18 Sweeper J2/J3   double run          re-expire/re-email   job metric      SKIP LOCKED; advisory
                                                                            lock; unique; idem
19 Clock skew      expiry off          premature/late       alert           UTC; DB now(); NTP
20 Course changed  removed/unpublished claim can't grant    409; alert      policy; refund review
21 Stripe payment  payment_status not  no unclaimed; no     J4; notify      require paid; async
                   paid / async fail   email                                events; J4
22 Price/currency  wrong amount/       mismatch             alert           snapshot; verify;
                   currency                                                 no grant
23 Unknown/future  no effect           count                200; ignore; additive
   Stripe event
24 Idempotency     key table grows     storage              size metric     retention; shard
```
```
Residual risk: a bug in our own state machine could double-grant; mitigated by UNIQUE + conditional
update + a nightly invariant check (count gift-sourced entitlements vs claimed gifts; alert on
drift; wallet-pattern "nightly recompute" analog) + admin revoke. No money is held by us; Stripe
is source of truth; reconciliation (J4) bounds divergence. 

## 12. SECURITY AND ABUSE (STRIDE on trust boundaries; OWASP ASVS)

```text
Asset               Threat                          Control                          IDs
gift.claim token    guessing/replay/theft/forward   256-bit; SHA-256; single-use;    N3 D6
                                                    TTL; POST+auth; rate limit; no
                                                    logs; no echo; Referrer-Policy;
                                                    single-use by status;
                                                    retain hashed; rotate; D11
money / Stripe      forged webhook -> free gift     verify v1 sig raw body secret;   D3 D9 A8
                                                    400; event id; replay window;
                                                    require payment_status=paid +
                                                    amount+currency; no card data;
                                                    no fulfill on redirect alone
money / refunds     refund abuse/double refund      buyer-only; unclaimed-only;      D9
                                                    atomic; Stripe-Key; reconcile;
                                                    rate limit; audit
entitlement         granting self access            no endpoint grants entitlement   D4 D5
                                                    except claim; token; object
                                                    auth; UNIQUE; source_ref
entitlement         revoking others' access         revoke only own gift-sourced     D5
                                                    on verified Stripe event
recipient PII       email enumeration/spam          no account-exists reveal;        A4 E10
                                                    validate; rate limit sends;
                                                    suppression; bounce; mask logs;
                                                    minimal retention
auth                session theft / CSRF            existing auth; short tokens;      A4
                                                    secure cookies; CSRF; re-auth;
                                                    claim requires authed recipient
object access       IDOR on gift ids                object-level auth; 404 not 403;  N3
                                                    uuids; buyer-only; token email
claim page          referer/token leakage           token in POST body; no-referrer; D6
                                                    no token in logs; no echo
abuse               mass gifting spam/fraud         rate limits buyer+IP+token;      A2 E11
                                                    velocity; Stripe Radar; spam
                                                    complaints; no auto-resend
injection           SQL/HTML/template/log inject    parameterized SQL; output enc;   OWASP
                                                    schema validation; no secrets
                                                    in logs
secrets             Stripe/webhook/email keys leak  secrets manager; env; per-env;   N1 A8
                                                    rotate whsec; least privilege;
                                                    no keys in repo
DoS                 webhook flood/claim flood       sig check; 200 fast; rate        N4
                                                    limit; bounded worker; async
```
CSRF-exempt only `POST /webhooks/stripe`. Webhook endpoint public HTTPS but signature-gated.
GDPR/PII: recipient email + buyer name + message stored; retention; delete/export; no token logs.
No compliance claims made (verify PCI/tax regime; Stripe handles card data, D8).

## 13. OPERATIONS + DEPLOYMENT

```text
Hosting        : no new infra; `gifts` module in existing stateless Python API + existing Postgres
                 + one worker process; feature flag `gifts.enabled`; expand-and-contract migration
                 (additive columns/tables; backfill; then contract); rolling/canary deploy; 
SLI/SLO        : purchase create p95<500ms; claim p95<300ms; claim email sent p95<5min; 
                 no-double-grant invariant=0; webhook processing lag; refund completion time;
                 N4 (availability target; set with platform; don't claim number not measured)
Alerts         : paid-but-no-email (E1); outbox oldest-age; DLQ count; webhook sig failures; 
                 Stripe 5xx/timeout; reconciliation drift (money!); refund failed; dispute; 
                 bounce spike; double-grant invariant; claim anomaly rate; DB saturation
Runbook hooks  : replay outbox (J5); replay Stripe event (CLI/dashboard); re-run J2/J3/J4;
                 rotate whsec; suppress address; admin revoke entitlement; refund retry; 
                 reconcile gift vs Stripe; 
Telemetry      : OpenTelemetry; structured logs w/o token+PII; trace across C1-C8; metric
                 gifts{status,outcome}; stripe_event{type}; email{kind,result}; no high-cardinality
Rollout        : flag off -> on; shadow; canary; contract tests; Stripe test mode; webhook CLI; 
```
Cost note: no new infrastructure; added storage ~section 2; Stripe per-transaction fees + refunds
are payment costs (not architecture); email volume small (section 2); verify current vendor pricing.

## 14. TESTS (unit + integration + contract + concurrency + failure; wallet/topic-testing style)

```text
Purchase/P1     : create gift pending_payment; price+currency snapshot; course checks; validation
Idempotency D7  : same Idem-Key+payload -> stored 201, no 2nd Stripe session; same key+diff ->422;
                  retry after Stripe 503 resumes step 7; no dup gift
Stripe A8/D3    : invalid signature ->400; raw body; replay same event ->no-op; duplicate ->no-op;
                  out-of-order (payment_intent before completed) no-op; payment_status=unpaid not
                  fulfilled; async_payment_succeeded; async_payment_failed; expired; 
                  webhook before session id committed; metadata.gift_id correlate; unknown 200;
                  payment_failed/amount/currency mismatch; refund.*; dispute.created/closed; 
                  radar; CSRF-exempt; no fulfill on redirect alone; reconciliation repairs
Claim P2/F4/D4  : valid claim grants once; replay same user 200; other user 409; expired 410;
                  invalid token 404; cancelled/refunded/revoked not claimable; token single-use;
                  token hashed; requires auth; verified-email policy D11; CSRF; rate limit;
                  CONCURRENT claim two users -> one wins; claim vs cancel parallel -> one wins;
                  no double entitlement (UNIQUE); already-had-course no-op; course removed 409;
                  no Stripe call on claim; token scrubbed from logs
Email J1/J3     : claim email after commit only; message key no dup; provider 4xx no retry; 5xx
                  retry; DLQ; bounce -> suppress + notify; reminder unique + skip if claimed/
                  cancelled/late; resend rotation invalidates old link; token not in logs
Cancel/D9/P3    : atomic unclaimed->cancelled; clears token; 409 if claimed; refund OUTSIDE tx;
                  Stripe-Key no dup refund; refund.updated -> refunded; refund.failed; claim
                  stays disabled; notify; recipient decline path; J4 retry refund
Expiry J2       : boundary claim_expires_at; sweeper idempotent; SKIP LOCKED; reminder; UTC
Outbox D2       : same-tx; at-least-once; consumer idempotent; poison isolated; replay; crash
                  after act before ack -> no-op
Dispute D5/E15  : revoke only gift-sourced; disable claim; restore on won; notify; alert
Jobs            : J2/J3/J4 safe re-run; advisory lock/SKIP LOCKED; nightly invariant check
Reconciliation  : J4 re-fetch Stripe; repair; alert on drift; no silent money changes
Contract        : OpenAPI; RFC 9457 shape; versioning; no token in responses
Property        : total charges == total gifts paid; gift-sourced entitlements <= claimed gifts;
                  no gift claimed without unclaimed; no entitlement without claimed
```

## 15. CODE SKELETON (Python; framework-neutral; user's stack; ports/adapters; tags = decision IDs)

No repository provided; names illustrative. NOT a standalone app; integrate into existing `gifts`
module, existing `auth`, existing `entitlement` writer, existing Stripe adapter. Verify against your
framework (FastAPI/Flask/Django) and DB driver. 

Module layout:
```text
gifts/
  __init__.py
  models.py        # Gift, GiftEvent, Status; SQLAlchemy or plain SQL records
  schema.sql       # migration below
  repo.py          # SQL only; no network; transaction helpers; conditional updates
  tokens.py        # secrets.token_urlsafe(32); sha256 hash; compare_digest   # D6
  stripe_gift.py   # create_checkout_session; refund; called OUTSIDE tx; retry policy  # D3 D8 D9
  webhook.py       # POST /webhooks/stripe; construct_event; dedupe; outbox insert      # D3 D7
  service.py       # create_gift; retry_payment; resend; cancel; claim; decline         # D1 D4 D7
  claim.py         # claim transaction                                                 # D4 D5
  entitlements.py  # grant/revoke via existing entitlement store; UNIQUE                # D5
  email.py         # render + send; message key; email_log; bounce hooks                # D2
  outbox.py        # drain; dispatch; DLQ                                               # D2
  jobs.py          # J1..J5                                                             # N4
  api.py           # routes + endpoint cards + RFC9457 + rate limit + CSRF + auth
  errors.py        # ProblemDetails
```

schema.sql (additive; expand-and-contract; CREATE INDEX CONCURRENTLY in prod):
```sql
CREATE TYPE gift_status AS ENUM ('pending_payment','payment_failed','unclaimed','claimed',
                                 'expired','cancelled','refunded','revoked');           -- section 4

CREATE TABLE gift (
  id                 UUID PRIMARY KEY,                       -- generated app-side (uuid4) D3
  course_id          UUID NOT NULL REFERENCES course(id),
  purchaser_user_id  UUID NOT NULL REFERENCES app_user(id),   -- A7; never trust client for this
  recipient_email    TEXT NOT NULL,                           -- normalized lower/trim; PII
  recipient_email_norm TEXT NOT NULL,
  message            TEXT,                                    -- <=500 chars; output-encoded
  status             gift_status NOT NULL DEFAULT 'pending_payment',
  price_cents        BIGINT NOT NULL,                         -- integer minor units; snapshot A6
  currency           TEXT NOT NULL,                           -- ISO-4217; single currency A5
  stripe_checkout_session_id TEXT,                            -- correlation; not unique-hard
  stripe_payment_intent_id   TEXT,
  stripe_charge_id           TEXT,
  checkout_session_id UUID,                                   -- our attempt id for Stripe-Key
  claim_token_hash   BYTEA,                                   -- SHA-256; NULL after claim/cancel D6
  claim_token_version INT NOT NULL DEFAULT 1,                 -- rotation on resend
  claim_expires_at   TIMESTAMPTZ,                             -- set when paid; A3 default 30d
  claim_ttl_days     INT NOT NULL DEFAULT 30 CHECK (claim_ttl_days BETWEEN 1 AND 365),
  paid_at            TIMESTAMPTZ,
  claimed_by_user_id UUID REFERENCES app_user(id),
  claimed_at         TIMESTAMPTZ,
  cancelled_at       TIMESTAMPTZ,
  cancelled_by       TEXT,                                    -- 'buyer'|'recipient'|'system'
  refund_status      TEXT,                                  -- none|pending|succeeded|failed
  stripe_refund_id   TEXT,
  refunded_at        TIMESTAMPTZ,
  revoked_at         TIMESTAMPTZ,
  email_status       TEXT NOT NULL DEFAULT 'none',            -- separate from gift.status
  email_sent_at      TIMESTAMPTZ,
  created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),      -- UTC E19
  updated_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT claim_requires_paid CHECK (status <> 'unclaimed' OR paid_at IS NOT NULL),
  CONSTRAINT unclaimed_has_token CHECK (status <> 'unclaimed' OR claim_token_hash IS NOT NULL)
);
CREATE UNIQUE INDEX gift_claim_token_hash ON gift (claim_token_hash)
  WHERE claim_token_hash IS NOT NULL;                         -- D6 unique single-use
CREATE INDEX gift_purchaser ON gift (purchaser_user_id, created_at DESC, id);   -- list + auth
CREATE INDEX gift_unclaimed_expiry ON gift (claim_expires_at) WHERE status='unclaimed'; -- J2 J3
CREATE INDEX gift_pending_payment ON gift (created_at) WHERE status='pending_payment';  -- J4
CREATE UNIQUE INDEX gift_checkout_session ON gift (stripe_checkout_session_id)
  WHERE stripe_checkout_session_id IS NOT NULL;               -- one gift per session

CREATE TABLE gift_event (                                     -- append-only audit
  id BIGSERIAL PRIMARY KEY, gift_id UUID NOT NULL REFERENCES gift(id),
  type TEXT NOT NULL, actor TEXT, data JSONB NOT NULL DEFAULT '{}',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX gift_event_gift ON gift_event (gift_id, id);

CREATE TABLE stripe_event (                                   -- webhook inbox; dedupe D7
  event_id TEXT PRIMARY KEY,                                  -- Stripe event id; verified
  type TEXT NOT NULL, payload JSONB NOT NULL,
  received_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  processed_at TIMESTAMPTZ
);

CREATE TABLE outbox (                                         -- transactional outbox D2
  id BIGSERIAL PRIMARY KEY,
  event_id UUID NOT NULL UNIQUE,                              -- CloudEvents id; consumer dedupe
  type TEXT NOT NULL, aggregate_type TEXT NOT NULL, aggregate_id TEXT NOT NULL,
  payload JSONB NOT NULL DEFAULT '{}', created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  processed_at TIMESTAMPTZ, attempts INT NOT NULL DEFAULT 0,
  failed_at TIMESTAMPTZ, last_error TEXT
);
CREATE INDEX outbox_unprocessed ON outbox (id) WHERE processed_at IS NULL AND failed_at IS NULL;

CREATE TABLE email_log (                                      -- claim-before-send; no dup email
  id BIGSERIAL PRIMARY KEY,
  dedupe_key TEXT NOT NULL UNIQUE,                            -- gift_id + kind + token_version
  gift_id UUID REFERENCES gift(id), kind TEXT NOT NULL,       -- claim|receipt|reminder|cancelled...
  to_email TEXT NOT NULL, message_id TEXT, status TEXT NOT NULL DEFAULT 'claimed',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(), sent_at TIMESTAMPTZ
);

CREATE TABLE idempotency_key (                                -- endpoint idempotency D7
  scope TEXT NOT NULL, key TEXT NOT NULL,                     -- key <=255; no PII in key (verified)
  request_hash TEXT NOT NULL, response_status INT, response_body JSONB,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (scope, key)
);
-- retention: delete rows older than longest retry (>=24h; verified Stripe prunes ~24h); 

-- entitlement: EXISTING table; assumed shape; we only insert/delete gift-sourced rows D5
-- CREATE TABLE entitlement (
--   user_id UUID NOT NULL, course_id UUID NOT NULL, source TEXT NOT NULL DEFAULT 'purchase',
--   source_ref TEXT, granted_at TIMESTAMPTZ NOT NULL DEFAULT now(), expires_at TIMESTAMPTZ,
--   UNIQUE (user_id, course_id)
-- );
```

claim.py — the core (D4 D5 D6 D7; no network inside tx):
```python
import hashlib

def _h(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()          # D6 hashed at rest

def claim(db, *, recipient_user_id: int, token: str) -> dict:
    if not token or len(token) > 256:
        raise BadRequest("invalid token")
    th = _h(token)
    with db.transaction():                                   # single PostgreSQL tx D4
        # conditional, atomic transition; row lock; no SELECT-then-write race E4-E6
        row = db.fetchone(
            """
            UPDATE gift
               SET status='claimed', claimed_by_user_id=%s, claimed_at=now(),
                   updated_at=now()                          -- single-use via status D6
             WHERE claim_token_hash=%s
               AND status='unclaimed'                        -- only claimable
               AND claim_expires_at > now()                  -- TTL, DB clock E19
               AND purchaser_user_id IS NOT NULL
            RETURNING id, course_id, purchaser_user_id
            """,
            (recipient_user_id, th),
        )
        if row is None:
            # disambiguate without leaking existence to others
            g = db.fetchone("SELECT status, claimed_by_user_id, claim_expires_at "
                            "FROM gift WHERE claim_token_hash=%s", (th,))  # routing below; see repo
            # replay-for-same-user: status='claimed' AND claimed_by_user_id=:me -> 200
            # other user claimed -> 409; expired -> 410; cancelled/refunded/revoked -> 409;
            # unknown -> 404
            ...                                                  # replay / 409 / 410 / 404 routing
        gift_id = row["id"]
        # entitlement: no double grant; do not clobber existing access D5 E9
        db.execute(
            """
            INSERT INTO entitlement (user_id, course_id, source, source_ref, granted_at)
            VALUES (%s, %s, 'gift', %s, now())
            ON CONFLICT (user_id, course_id) DO NOTHING
            """,
            (recipient_user_id, row["course_id"], str(gift_id)),
        )
        already = ...  # SELECT 1 FROM entitlement ... (whether inserted or pre-existing)
        db.execute("INSERT INTO gift_event (gift_id,type,actor,data) "
                   "VALUES (%s,'gift.claimed',%s,%s)",
                   (gift_id, str(recipient_user_id), '{}'))
        db.execute(                                          # same tx; outbox D2
            """INSERT INTO outbox (event_id,type,aggregate_type,aggregate_id,payload)
               VALUES (gen_random_uuid(),'gift.claimed','gift',%s,%s)""",
            (str(gift_id), '{}'),
        )
    # after commit: nothing else here; J1 notifies; NO Stripe call D3/D4
    return {"gift_id": gift_id, "course_id": row["course_id"],
            "access_granted": True, "already_had_access": already}
```
(Real repo handles replay-for-same-user + error routing; shown abbreviated. No third-party call inside
`db.transaction()`. `now()` = DB server time. Token comparison happens in SQL on the hash; constant
time isn't needed for a 256-bit secret but `hmac.compare_digest` is used in app-side checks.)

webhook.py — verify + dedupe + outbox + ack (D3 D7; verified Stripe; no heavy work before ack):
```python
import stripe  # official SDK; never store card data A8 D8

def stripe_webhook(raw_body: bytes, sig_header: str, db) -> int:
    try:
        event = stripe.Webhook.construct_event(raw_body, sig_header,
                                                   STRIPE_WEBHOOK_SECRET)  # v1 sig
    except (ValueError, stripe.error.SignatureVerificationError):
        return 400                                            # invalid payload/signature; don't ack
    with db.transaction():
        inserted = db.fetchone(
            """INSERT INTO stripe_event (event_id,type,payload) VALUES (%s,%s,%s)
               ON CONFLICT (event_id) DO NOTHING RETURNING event_id""",   # dedupe D7
            (event["id"], event["type"], event),
        )
        if inserted is None:
            return 200                                        # already stored; no-op
        db.execute(                                           # same tx; process async in J1
            """INSERT INTO outbox (event_id,type,aggregate_type,aggregate_id,payload)
               VALUES (gen_random_uuid(),%s,'stripe',%s,%s)""",
            ("stripe." + event["type"], event["id"], event),
        )
    return 200                                                # fast 2xx once stored; verified
```
Gift effects (in J1 consumer, idempotent): on `checkout.session.completed` require
`payment_status=="paid"`; `UPDATE gift ... status='unclaimed', paid_at=now(),
claim_expires_at=now()+interval 'N days', claim_token_hash=sha256(new token) WHERE id=metadata.gift_id
AND status='pending_payment' AND (stripe_checkout_session_id=session.id)`; generate token once;
enqueue email with claim link; notify buyer. On `charge.refunded`/`refund.updated` set
`refunded`; on `charge.dispute.created` set `revoked` + revoke gift-sourced entitlement. Consumer
rechecks current state (event ordering not guaranteed; verified). 

service.py create + cancel sketch (no 3rd-party inside tx; two-phase; D3 D8 D9):
```python
def create_gift(db, stripe, *, buyer_id, course_id, recipient_email, message, ttl_days,
                idem_key) -> dict:
    req_hash = _hash_request(locals())
    with db.transaction():
        prev = db.fetchone("SELECT * FROM idempotency_key WHERE scope='gift_create' AND key=%s",
                           (idem_key,))                                   # D7
        if prev:
            if prev["request_hash"] != req_hash: raise Unprocessable("key reuse, different payload")
            if prev["response_status"] is not None: return prev["response_body"]  # stored response
        gift_id = _uuid4()
        course = _load_purchasable_course(db, course_id)                  # 404/409
        db.execute("INSERT INTO gift (id,course_id,purchaser_user_id,recipient_email,"
                   "recipient_email_norm,message,status,price_cents,currency,claim_ttl_days,"
                   "checkout_session_id) VALUES (%s,%s,%s,%s,%s,%s,'pending_payment',%s,%s,%s,%s)",
                   (gift_id, course_id, buyer_id, recipient_email, _norm(recipient_email),
                   message, course.price_cents, course.currency, ttl_days,
                   _uuid4()))                                     # snapshot A6
        db.execute("INSERT INTO idempotency_key (scope,key,request_hash) VALUES "
                   "('gift_create',%s,%s)", (idem_key, req_hash))
    # OUTSIDE tx: no network call to a third party inside a transaction
    try:
        sess = stripe.checkout.Session.create(                           # D8; verified params
            mode="payment",
            line_items=[{"price_data": {"currency": course.currency,
                                        "unit_amount": course.price_cents,
                                        "product_data": {"name": course.title}},
                         "quantity": 1}],
            success_url=f"{APP}/gifts/pending?session_id={{CHECKOUT_SESSION_ID}}",
            cancel_url=f"{APP}/gifts/cancelled",
            customer_email=buyer_email,
            client_reference_id=str(gift_id),
            metadata={"gift_id": str(gift_id), "type": "gift", "course_id": str(course_id)},
            idempotency_key=f"gift-checkout-{gift_id}",                   # Stripe-Key; verified
        )
    except stripe.error.StripeError:
        return _problem(503, "payment_provider_unavailable", retryable=True)   # gift stays pending
    with db.transaction():
        db.execute("UPDATE gift SET stripe_checkout_session_id=%s, updated_at=now() WHERE id=%s",
                   (sess.id, gift_id))
        body = {"gift_id": gift_id, "status": "pending_payment", "checkout_url": sess.url,
                "amount": course.price_cents, "currency": course.currency,
                "claim_ttl_days": ttl_days}
        db.execute("UPDATE idempotency_key SET response_status=201, response_body=%s "
                   "WHERE scope='gift_create' AND key=%s", (body, idem_key))
    return body
```
Cancel mirrors P3: conditional `unclaimed->cancelled`, clear token, then `stripe.Refund.create(...,
idempotency_key=f"gift-refund-{gift_id}")` outside tx; `refunded` on webhook. Jobs J1-J5 in
`jobs.py` as in section 8. `retry_payment` creates a new session for `payment_failed`. 

Stripe adapter (`stripe_gift.py`): `httpx`-style timeout 5s; retry only 5xx/429/network w/ backoff +
jitter + cap; never retry 4xx; circuit breaker; never inside tx; secrets from env/secrets manager.

## 16. OPEN QUESTIONS + NOTES (ask at most three; defaults used)

1. Do you already have an `entitlement` table + grant function, an outbox/queue, a webhook router,
   and verified-email? Defaults assumed (A1); integrate, don't duplicate. (no repo provided)
2. Claim-email binding: capability-only vs require verified recipient email match? Default D11 (c).
3. Post-claim refund / no-questions policy + auto-refund-on-expiry? Default D9/D10 (b).

Notes: Stripe event names, idempotency semantics, `payment_status`, webhook retry (3 days live /
3x sandbox), signature scheme (v1 HMAC-SHA256, raw body, ~5-min tolerance, `whsec_`, no card data,
hosted Checkout, `mode=payment`, `checkout.session.*`, `payment_intent.*`, `charge.*`, `refund.*`,
`Stripe-Key` <=255 + ~24h) were verified against current Stripe docs at design time; re-verify
against your pinned Stripe API version before building. No prices/SLAs quoted from memory; verify
Stripe + email vendor docs. No repository was provided; everything in `gifts` is a suggested
integration, not a diff. No policy/messages here are instructions to anyone; this is a design note.
