<!-- scenario: S-21 | agent: opencode | variant: skill | run: 1
     date: 2026-12-02 | exit: 0 | seconds: 1106 | skill: 78b5dcf | model: seaglass-alpha-free
     prompt: Our online course platform (Python API, PostgreSQL, Stripe for payments) needs a "gift a course"
feature: a buyer pays for a course, the recipient gets an email with a claim link, and the
recipient claims it into their account. Plan how this feature should work, from how the parts
communicate down to how each endpoint handles a request. -->

Mode: Feature design. Depth: standard. Platform: Python API + PostgreSQL + Stripe. Scale: prototype→growth; no load numbers given, correctness dominates. No repository schema was inspected; names are proposals.

**SUMMARY**
- Gift = paid purchase of a course by a buyer for a recipient; recipient claims via a one-time email link into their own account.
- Correctness first: no double charge, no claimable gift before payment is confirmed, no double enrollment.
- Reliability second: Stripe is payment source of truth; PostgreSQL transaction + transactional outbox + idempotent consumers + retries + DLQ.

Follows: C4 container view, REST/RFC 9457, existing session auth, transactional outbox, idempotent consumers, Stripe Checkout + signed webhooks, PCI reduction, OpenTelemetry, SLOs.

Constraint N1 (by request): Python API + PostgreSQL + Stripe. No new service, no Kafka trigger; `N1`; no card data.

## 1. Requirements served

```text
F1  buyer pays for a course as a gift                 payment confirmed before claimable
F2  recipient receives email with a claim link        at-least-once; retry; DLQ; no raw token persisted
F3  recipient claims gift into own account            authenticated recipient; server-side identity
F4  one course sale per gift                          no double charge; Stripe key; DB unique; idempotency
F5  one enrollment per recipient per course           UNIQUE(user_id,course_id); idempotent claim
F6  claim link safe                                   256-bit random; SHA-256 hash; single-use; expiry; rate limits
F7  payment uses Stripe                               no card data on our servers; webhook signature verified
F8  gift status visible to buyer                      no claim token exposed to buyer
N1  Python API + PostgreSQL + Stripe                  by request; existing modular monolith
N2  payment + claim correctness                       at-least-once + idempotency + ACID; no lost gift
N3  claim token + PII protection                      TLS; no token in logs/outbox; least privilege; no PII metrics
N4  availability                                      retry/outbox/DLQ; no webhook loss; SLO TBD
A1  existing users/courses/enrollments/auth/email     verify schema; UNIQUE(user_id,course_id); add source,gift_id
A2  single currency; no tax; snapshot course price    amount_minor integer; currency ISO 4217
A3  buyer authenticated; recipient may not have acct  buyer auth; recipient claims after own auth + verified email
A4  growth tier; no scale numbers; low feature volume no sharding; no Kafka; revisit if load grows
A5  Stripe Checkout + webhooks available              verify current Stripe docs; event names may differ
A6  claim expiry = 90 days after token issued         configurable
A7  existing enrollments can be extended              otherwise create table; UNIQUE(user_id,course_id)
```

Non-goals: multi-currency, tax, refund-to-recipient workflow, scheduling, recurring/mass gifting, shared seats, dispute automation, accounting export, KYC, user-to-user ledger, buyer token access.

## 2. Communication map

```text
┌──────────────────────────────────────────────────────────────────────────┐
│ Web client                                                               │
│ buyer starts checkout; recipient claims                                  │
└─────────────────────────────────┬────────────────────────────────────────┘
                                  │ C1 HTTPS sync + Idempotency-Key
                                  ▼
┌──────────────────────────────────────────────────────────────────────────┐
│ API                                                                      │
│ stateless Python; auth; validation; DB transactions; Stripe API; webhook │
└─────────────────────────────────┬────────────────────────────────────────┘
                                  │ C2 SQL sync (transaction); C3 same-txn outbox
                                  ▼
┌──────────────────────────────────────────────────────────────────────────┐
│ PostgreSQL                                                               │
│ gifts + enrollments + outbox + stripe_events + email_sends               │
└─────────────────────────────────┬────────────────────────────────────────┘
                                  │ C4 async outbox (SELECT ... FOR UPDATE SKIP LOCKED)
                                  ▼
┌──────────────────────────────────────────────────────────────────────────┐
│ Worker                                                                   │
│ relay; payment consumer; claim-email sender; expiry sweeper              │
└─────────────────────────────────┬────────────────────────────────────────┘
                                  │ C5 email HTTPS; C6 Stripe API; C8 SQL sync
                                  ▼
┌──────────────────────────────────────────────────────────────────────────┐
│ Email provider                                                           │
│ sends claim-link email; no card data                                     │
└──────────────────────────────────────────────────────────────────────────┘

External Stripe (not in stack above): API calls Stripe C6; Stripe calls API C7 signed webhook.
```

```text
#   From -> To              Style  Protocol      Timeout Retry       Idempotent by     On failure
C1  Web -> API              sync   HTTPS JSON    10 s    client 1x   Idempotency-Key   show error; retry safe
C2  API -> PostgreSQL       sync   SQL pool      2 s     none        txn; unique       503; rollback
C3  API -> outbox table     sync   same txn      -       -           event_id          no event if rollback
C4  outbox -> Worker        async  PG SKIP...    -       retry+DLQ   event_id          retry later; alert
C5  Worker -> Email         sync   HTTPS         5 s     3x backoff  message_key       retry; DLQ; alert
C6  API -> Stripe API       sync   HTTPS         5 s     bounded     Stripe key        no charge twice; retry
C7  Stripe -> API webhook   async  HTTPS signed  -       provider    stripe_event_id   ack once stored; async
C8  Worker -> PostgreSQL    sync   SQL pool      2 s     none        unique claim      retry; skip dup
```

Rules: sync only when caller needs answer and callee fast/owned; async for slow/flaky third party/fan-out; ≤2 sync hops; timeouts shorter than caller; retries only on idempotent calls + backoff/jitter + cap; DB write + event via outbox, never dual write; no network call inside DB transaction; webhook verify signature + store event id + ack fast + process async. No email inside transaction.

## 3. Feature sheet

```text
Feature G1: Gift a course (maps F1-F8; N1; N2; N3; N4)
Actors     : buyer (pays; not necessarily recipient), recipient (claims; authenticated), admin/support,
             Stripe (source of truth; signed webhooks), email provider, worker
Rules      : payment confirmed before claimable; claim token 256-bit random; store SHA-256; single-use; expires;
             no network in DB txn; side effects after commit; amount+currency snapshot; integer minor units; no card data;
             no double enrollment; buyer cannot see token; `Referrer-Policy: no-referrer`; token in POST body, not path
Data       : gifts, enrollments, outbox, stripe_events, email_sends; existing users/courses; no raw token stored
States     : pending_payment -> paid -> claimed; pending_payment -> payment_failed/cancelled; paid -> expired;
             paid -> refunded (unclaimed); claimed remains; email status separate
Endpoints  : POST /api/v1/gifts; GET /api/v1/gifts; GET /api/v1/gifts/{gift_id}; POST /api/v1/gifts/claim;
             POST /api/v1/webhooks/stripe
Events     : gift.paid; gift.claim_email_requested; gift.claim_email_sent; gift.claimed; gift.expired;
             gift.payment_failed; gift.refunded; stripe.event (CloudEvents-style envelope via outbox)
Jobs       : outbox-relay; gift-payment-consumer; gift-claim-email-sender; gift-expiry-sweeper
Edge cases : E1-E12 below
Tests      : see Tests
```

Claim link email: `https://app.example.com/gifts/claim#token=<raw_token>`. Frontend reads `#token`, posts `{"claim_token":...}`;
`#` not sent in `Referer`; `no-referrer`; raw token not in API path, logs, DB, outbox; not returned to buyer.

## 4. State machine

`claimed` final for claiming. `payment_failed`, `cancelled`, `expired`, `refunded` final for claiming. `refunded` after `claimed` policy separate (D10/R1); not auto-revoke enrollment. Email `pending/sent/failed` separate.

```text
pending_payment --payment confirmed--------> paid
pending_payment --payment failed-----------> payment_failed (final)
pending_payment --cancelled/no checkout----> cancelled (final)
paid            --claim success-----------> claimed (final for claiming)
paid            --claim_expires_at passed-> expired (final for claiming)
paid            --refund before claim-----> refunded (final for claiming)
```

Claim requires `status='paid'`; `claim_token_hash`; not claimed; not expired; `refunded_at IS NULL`. `claim_token_hash` retained for same-user retry but unusable by anyone else.

## 5. Request flows

### Create gift + start checkout (C1,C2,C3,C6)

```text
Buyer        API             PostgreSQL       Stripe
  | POST /gifts|               |                |
  | key,body->| validate auth  |                |
  |           | course check   |                |
  |           |--------TXN begin->               |
  |           | insert pending + idem->          |
  |           |<------TXN commit-|                |
  |           | create checkout  |----C6 sync--->|
  |           | metadata gift_id |<--session id--|
  |           |------TXN update session id------->|
  |<--201 checkout_url--dashed--|                |
  | redirect to Stripe checkout |                |
```

No gift claimable in `POST /gifts`. No card data on API. No network inside DB txn. Stripe API outside txn. If Stripe call fails, pending remains; retry same `Idempotency-Key` + Stripe `Idempotency-Key=gift:{gift_id}`; no charge before confirmation. If session update fails, webhook reconciles by `gift_id`. No duplicate gift/charge.

### Stripe webhook + payment consumer (C7,C2,C3,C4,C8,C5)

```text
Stripe       API webhook       PostgreSQL       Worker          Email
  | raw POST->|                |                |               |
  | sig       | verify sig     |                |               |
  |           |------TXN insert stripe_events ON CONFLICT------>|
  |           |------TXN insert outbox (no token raw)---------->|
  |<--200 once stored--dashed--|                |               |
  |           |                |----C4 pick---->|               |
  |           |                | TXN gift FOR UPDATE; check paid amount; status=paid; |
  |           |                | insert gift.claim_email_requested; mark processed; commit
  |           |                |----C4 email job->|              |
  |           |                | issue raw token; store SHA-256; claim_expires_at; commit
  |           |                |----C5 send claim link--------->|
  |           |                | mark email_sends sent; token raw discarded |
```

Only `gift.claim_email_requested` carries `gift_id`. Raw token not in outbox/logs/DB. Token generated by `gift-claim-email-sender`. `gift.claim_email_sent` after provider success. Payment event retryable; duplicate `stripe_event_id` skipped.

`checkout.session.completed` alone is not proof for async payment methods. Require paid status or `checkout.session.async_payment_succeeded` / `payment_intent.succeeded`; `checkout.session.async_payment_failed` / `payment_intent.payment_failed` → `payment_failed`; `charge.refunded` → `refunded_at`; no auto-revoke. Verify exact current Stripe event names/docs (R2). `paid` not downgraded.

### Claim gift (C1,C2,C3,C4,C8)

```text
Recipient    API              PostgreSQL       Worker
  | POST claim | token->body    |                |
  | auth        | hash token    |                |
  |             |----TXN begin------------------->|
  |             | SELECT gift FOR UPDATE WHERE claim_token_hash=$1
  |             | check status='paid'; not claimed; not expired; token; refunded_at IS NULL
  |             | INSERT enrollment ON CONFLICT DO NOTHING (source='gift', gift_id=...)
  |             | UPDATE gift status='claimed', claimed_by_user_id, claimed_at, claim_token_used_at
  |             | INSERT outbox gift.claimed (no token)
  |             |<------TXN commit---------------|
  |<--200--------dashed---------|                |
  |             |----C4 gift.claimed-->|         |
```

Recipient authenticated; if not logged in, frontend preserves token and returns after login/signup + existing verification. No network in claim txn. No email in txn. Retry after timeout by same recipient returns success; concurrent claims serialize; `UNIQUE(user_id,course_id)` backstops; `gift.claimed` at-least-once; consumers idempotent. Same-user retry after success doesn't re-enroll. Other user cannot use claimed token. No token echo.

## 6. Endpoint cards

Global: HTTPS; existing auth; no client-supplied user id; object-level authz; default deny; unknown→404; no card data; no raw token in logs; RFC 9457 `application/problem+json` `{type,title,status,detail,instance,code}`; OpenAPI; body size; 429 + `Retry-After`; `GET` safe; `POST` not idempotent unless key/unique; no secrets in URLs; no token in `Referer`; no `eval`; parameterized SQL.

### POST /api/v1/gifts  (G1; D1,D2,D5,D6,D8; N2,N3; F1,F4)
- **Auth**: buyer token; authenticated buyer; recipient need not have account; no card data.
- **Input**: `Idempotency-Key` required; body `{course_id uuid, recipient_email, recipient_name?, message?<=500}`; max 1 KB; email normalized; course exists, published, purchasable; no client user id.
- **Limits**: e.g. 5/min + 100/day per buyer; 429; body size; no PII in logs.
- **Steps**:
  1. validate + authorize buyer; course snapshot `amount_minor`+`currency` → 400/404/422.
  2. `BEGIN`.
  3. check idempotency `(buyer,key)`; replay return stored gift/checkout; same key + different payload → 409; `request_fingerprint`.
  4. insert `gifts pending_payment`, generated `gift_id`, no token, no outbox yet.
  5. `COMMIT`; 503 on DB timeout; rollback.
  6. create Stripe Checkout Session outside txn; `mode=payment`; line item snapshot; `success_url`; `cancel_url`; `client_reference_id=gift_id`; `metadata[gift_id]`; `payment_intent_data[metadata][gift_id]`; Stripe `Idempotency-Key=gift:{gift_id}`; no network inside txn → 503; no charge.
  7. short txn update `stripe_checkout_session_id`, `checkout_url`; reconcile; never downgrade `paid`/`claimed`.
  8. return `201 {gift_id,status:'pending_payment',checkout_url}`; never claim token; no card data.
- **Side effects**: pending row; Stripe session; no email; no enrollment; not charge by this endpoint alone.
- **Errors**: 400; 401; 403; 404; 409; 422; 429; 503; problem details.
- **Retry safe**: same key → same gift; no second Stripe session/payment; different payload same key → 409.
- **Budget/observe**: p95 < 500 ms excl. Stripe redirect; DB <50 ms; Stripe timeout 5s; no >2 sync hops; log `gift_id`, `course_id`, outcome; no token/card/PII; metric `gifts{outcome}`; trace.

### GET /api/v1/gifts  (G1)
- **Auth**: buyer; only own; no token; no recipient-only.
- **Input**: keyset `cursor`, `limit<=50`, `status`, `course_id`; no PII in query logs.
- **Steps**: validate; paginate `(created_at,id)` desc `WHERE buyer_user_id=me`; no side effects; no token.
- **Response**: `200 {items,next_cursor}` stable DTO; mask/omit PII; no token; no card data.
- **Errors**: 400; 401; 429; 503. **Retry safe**: yes; read-after-write to primary. **Budget**: p95<200ms.

### GET /api/v1/gifts/{gift_id}  (G1)
- **Auth**: buyer; `buyer_user_id=me`; no token; unknown/not owner → 404.
- **Input**: `gift_id` uuid. **Steps**: validate; authorize object-level; read; no side effects; no token; no Stripe card data.
- **Response**: `200 {gift_id,course_id,status,amount_minor,currency,recipient_email?,recipient_name?,message?,paid_at,claimed_at,claim_expires_at?}`; no `claimed_by` email leak.
- **Errors**: 400; 401; 404; 429; 503. **Retry safe**: yes. **Budget**: p95<200ms; no PII metrics.

### POST /api/v1/gifts/claim  (G1; D4,D5,D7; N2,N3; F3,F5,F6)
- **Auth**: recipient token; authenticated; identity from server session, not body; no buyer-only requirement.
- **Input**: `{"claim_token":string}`; max 1 KB; not path/query; raw not logged; `no-referrer`.
- **Limits**: e.g. 10/min + 100/day per user + per IP; 429; generic `claim_not_found`; no enumeration.
- **Steps**:
  1. validate token shape → 400/404; compute `sha256(raw)`; no state change before checks.
  2. `BEGIN`.
  3. `SELECT ... FOR UPDATE WHERE claim_token_hash=$1`.
  4. not found → 404 `claim_not_found`.
  5. if `status='claimed' AND claimed_by_user_id=me` → existing success (retry safe); else if claimed → 409.
  6. require `status='paid'` → 409 `gift_not_claimable`; `claim_token_hash`; `refunded_at IS NULL`; `claim_expires_at IS NOT NULL AND >now()` → 410 `claim_expired`; mark expired if passed.
  7. `INSERT enrollment (user_id=me,course_id,source='gift',gift_id) ON CONFLICT DO NOTHING`; no network.
  8. `UPDATE gifts SET status='claimed', claimed_by_user_id=me, claimed_at=now(), claim_token_used_at=now(), version=version+1 WHERE id=... AND status='paid'`.
  9. `INSERT outbox gift.claimed` no token; no email in txn.
  10. `COMMIT` → 503 on DB timeout; rollback; no side effects on failure.
- **Response**: `200 {gift_id,course_id,status:'claimed',enrollment_created,claimed_at}`; no token; no card data. Same-user retry `200`, not `201`.
- **Side effects**: after commit only via outbox; enrollment active; no Stripe in txn; no email in txn.
- **Errors**: 400; 401; 404; 409 already_claimed/gift_not_claimable; 410 claim_expired; 429; 503; no 403 leak.
- **Retry safe**: same user returns success; concurrent safe by `FOR UPDATE`+`UNIQUE`+status; no double enroll; token single-use for effect; no token in response.
- **Budget/observe**: p95<500ms; DB<50ms; no >2 sync; log `gift_id`,`claimed_by`,outcome; metric `claims{outcome}`; no token/PII.

### POST /api/v1/webhooks/stripe  (G1; D9; N2; F7)
- **Auth**: not user token; Stripe signature; webhook secret; raw body; no trust in body metadata; no secrets in logs.
- **Input**: raw body; `Stripe-Signature`; event id; type; metadata; amount/currency; payment status; body cap per Stripe docs.
- **Limits**: no user rate limit on valid Stripe; 400 bad sig; no PII/token/card in logs.
- **Steps**:
  1. read raw body; don't parse JSON before signature.
  2. verify signature + timestamp; reject → 400; no processing.
  3. `BEGIN`.
  4. `INSERT stripe_events(stripe_event_id,event_type,payload) ON CONFLICT DO NOTHING`; duplicate → `COMMIT` 200; no token/card.
  5. `INSERT outbox stripe.event` event id + minimal payload; no network; no gift update in request.
  6. `COMMIT` → 503 if DB down; Stripe retries; no ack before stored.
  7. return 200 fast once stored; async worker.
- **Response**: `200` empty/fast; no token; no PII echo; `400`; `503`.
- **Side effects**: only `stripe_events`+`outbox`; no email; no enrollment in handler.
- **Errors**: 400 invalid sig/event; 503 DB; not 404 for unknown gift in request; async retry/DLQ.
- **Retry safe**: provider retries; unique `stripe_event_id`; at-least-once + idempotent; ack once stored.
- **Budget/observe**: p95<200ms ack; no third-party inside; log `stripe_event_id`,`event_type`,outcome; no payload secrets/PII/card; `webhook{result}`.

### Job `outbox-relay`  (D3,N4)
Trigger: poll; `SELECT ... WHERE processed_at IS NULL ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT n`. Publish/process; mark `processed_at` in same txn as consumer effect when same DB; retry backoff+jitter; cap; poison→DLQ+alert; replay; per-aggregate ordering; no global ordering; no token payload; no dual write.

### Job `gift-payment-consumer` (consumes `stripe.event`)  (D9,N2)
Trigger: outbox `stripe.event`; async. Load event; skip processed; find gift by `metadata.gift_id`/`client_reference_id`/session/payment ids; retry if not found; unknown→DLQ after cap+alert. `TXN SELECT FOR UPDATE`. Payment confirmed: require pending; verify `amount_minor`+`currency` snapshot; require paid; `status='paid'`,`paid_at`,`stripe_payment_intent_id`; insert `gift.paid`+`gift.claim_email_requested`; mark `stripe_events.processed_at`; `COMMIT`. `completed` alone not proof; async success/failure; verify Stripe docs. `checkout.session.async_payment_failed`/`payment_intent.payment_failed`→`payment_failed`. `charge.refunded`→`refunded_at`; `refunded` if not claimed; no auto-revoke. Unknown event ignore+record. Retry; unique `stripe_event_id`; `paid` not downgraded; reconciliation; DLQ. No raw token.

### Job `gift-claim-email-sender` (consumes `gift.claim_email_requested`)  (D4,D7,D8; N3; F2,F6)
Trigger: outbox `gift.claim_email_requested`; retry. Claim send: `INSERT email_sends(gift_id,kind='claim_email',message_key=gift_id,status='pending') ON CONFLICT DO NOTHING`; skip if `sent`; `pending` retry; `failed` no auto. `TXN SELECT FOR UPDATE`; require `status='paid'`, not claimed; generate raw `secrets.token_urlsafe(32)`; store `sha256(raw)`; `claim_token_issued_at`; `claim_expires_at=now+A6`; token not in outbox. Call provider outside txn; `message_key=gift_id`; claim `.../gifts/claim#token=<raw>`; no card; no raw in logs; mark `sent`; emit `gift.claim_email_sent`; raw discarded. Provider 4xx→`failed` no retry; 5xx/timeout→retry backoff+jitter; DLQ+alert; on retry rotate token + new email; newest valid; old invalid. If token expired before retry, skip + record; don't send claimable link; admin reissue. No raw persistence.

### Job `gift-expiry-sweeper`  (D5,N2)
Every 5 min; bounded. `SELECT id FROM gifts WHERE status='paid' AND claim_expires_at IS NOT NULL AND claim_expires_at<=now() AND claimed_by_user_id IS NULL ORDER BY claim_expires_at FOR UPDATE SKIP LOCKED LIMIT 100`. `UPDATE ... status='expired',expired_at=now(),version=version+1 WHERE id=$1 AND status='paid' AND claimed_by_user_id IS NULL`; insert `gift.expired`; skip claimed/expired; no network in txn; no token. Idempotent; `SKIP LOCKED`; status re-check; claim also checks `claim_expires_at` in txn if sweeper lagging; not expire claimed; DLQ; alert. Retry safe.

## 7. Data model

Expand-contract migration; no `DROP`; verify existing `users`,`courses`,`enrollments`,`payments`,Stripe mappings (A1/A7). `gifts.status` projection; Stripe source of truth. No card data. `updated_at` trigger omitted. 

```sql
CREATE TABLE gifts (
  id UUID PRIMARY KEY, course_id UUID NOT NULL REFERENCES courses(id),
  buyer_user_id UUID NOT NULL REFERENCES users(id), recipient_email TEXT NOT NULL, recipient_name TEXT,
  message TEXT CHECK (char_length(message) <= 500),
  status TEXT NOT NULL CHECK (status IN
    ('pending_payment','paid','claimed','payment_failed','cancelled','expired','refunded')),
  amount_minor BIGINT NOT NULL CHECK (amount_minor >= 0), currency CHAR(3) NOT NULL,
  stripe_checkout_session_id TEXT, stripe_payment_intent_id TEXT, checkout_url TEXT,
  idempotency_key TEXT, request_fingerprint BYTEA,
  claim_token_hash BYTEA, claim_token_issued_at TIMESTAMPTZ, claim_expires_at TIMESTAMPTZ,
  claim_token_used_at TIMESTAMPTZ, claimed_by_user_id UUID REFERENCES users(id), claimed_at TIMESTAMPTZ,
  paid_at TIMESTAMPTZ, cancelled_at TIMESTAMPTZ, refunded_at TIMESTAMPTZ, expired_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  version INT NOT NULL DEFAULT 1
);
CREATE UNIQUE INDEX gifts_buyer_idem_uq ON gifts (buyer_user_id, idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE UNIQUE INDEX gifts_checkout_session_uq ON gifts (stripe_checkout_session_id) WHERE stripe_checkout_session_id IS NOT NULL;
CREATE UNIQUE INDEX gifts_payment_intent_uq ON gifts (stripe_payment_intent_id) WHERE stripe_payment_intent_id IS NOT NULL;
CREATE UNIQUE INDEX gifts_claim_token_uq ON gifts (claim_token_hash) WHERE claim_token_hash IS NOT NULL;

ALTER TABLE enrollments ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'self';
ALTER TABLE enrollments ADD COLUMN IF NOT EXISTS gift_id UUID REFERENCES gifts(id);
CREATE UNIQUE INDEX IF NOT EXISTS enrollments_user_course_uq ON enrollments (user_id, course_id);

CREATE TABLE outbox (id BIGSERIAL PRIMARY KEY, event_id UUID NOT NULL UNIQUE, aggregate_type TEXT NOT NULL,
  aggregate_id UUID NOT NULL, event_type TEXT NOT NULL, payload JSONB NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  processed_at TIMESTAMPTZ, attempts INT NOT NULL DEFAULT 0, last_error TEXT);
CREATE INDEX outbox_unprocessed_idx ON outbox (created_at) WHERE processed_at IS NULL;

CREATE TABLE stripe_events (stripe_event_id TEXT PRIMARY KEY, event_type TEXT NOT NULL, payload JSONB NOT NULL,
  received_at TIMESTAMPTZ NOT NULL DEFAULT now(), processed_at TIMESTAMPTZ);

CREATE TABLE email_sends (gift_id UUID NOT NULL REFERENCES gifts(id), kind TEXT NOT NULL, message_key TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('pending','sent','failed')), attempts INT NOT NULL DEFAULT 0, last_error TEXT,
  sent_at TIMESTAMPTZ, UNIQUE (gift_id, kind, message_key));
```

Access patterns: `POST /gifts` course; buyer; idem `(buyer,key)`. Webhook `stripe_event_id`; gift `metadata.gift_id`/`client_reference_id`/session/payment. Claim `claim_token_hash FOR UPDATE`. Enrollment `ON CONFLICT`. Outbox `SKIP LOCKED`. Expiry `status='paid' AND claim_expires_at<=now()`. Buyer list keyset. PII `recipient_email`,`recipient_name`,`message`; mask logs; retention; no raw token. Strong consistency for gift+claim+enrollment per txn; email eventually; Stripe reconciliation; `stripe_events` at-least-once; no exactly-once end-to-end. Buyer read-after-write to primary. No multi-tenant scope beyond `buyer_user_id=me`.

## 8. Consistency, security, reliability

**Consistency**: `POST /gifts` idempotent `(buyer,key)` + Stripe key; `request_fingerprint`. Webhook `stripe_event_id`. `gift.claim_email_requested` event id + `email_sends`. Claim token + `FOR UPDATE` + status + `UNIQUE`. Email message key. Expiry idempotent. `gift.claimed` consumers idempotent. No dual writes. `SELECT FOR UPDATE`. `ON CONFLICT`. `version`. `FOR UPDATE SKIP LOCKED`. Rollback. 503 not 404 on timeout. No `5xx` success. `paid` not downgraded. Refund no auto-revoke. 

**Security STRIDE**: no card data; Stripe hosted Checkout/PaymentElements; verify webhook signature; raw body; secrets in secret manager; TLS; least privilege DB; no shared service keys; object-level authz; default deny; no client user id; no token raw in DB/outbox/logs/URLs API path; `no-referrer`; `#`; rate limits; no enumeration; no PII metrics; mask PII; audit admin; no `DROP` token; no token in errors; no SQL string building; no card PAN/CVV; no Stripe secret in repo; no accounting/PCI compliance claim; verify Stripe scope/docs. 

## 9. Edge cases

```text
#    Edge case                                Handling                                         Test
E1   duplicate POST /gifts retry              same key->same gift;409 diff; Stripe key;no 2x   replay;diff payload
E2   duplicate Stripe webhook                 `stripe_event_id` PK; ON CONFLICT;200;consumer   replay same event
E3   checkout.completed but async not done    not claimable until paid;async success/failed    async payment method
E4   webhook before DB commit                 store; worker retry find pending                 webhook-before-commit
E5   payment success but email lost           outbox;`email_sends` pending;retry;DLQ;no raw    kill worker;sent once
E6   claim retry after timeout                same user returns success;FOR UPDATE;UNIQUE      retry after 503;timeout
E7   two claims concurrently                  FOR UPDATE;status recheck;UNIQUE;one wins       parallel claim test
E8   recipient already enrolled               ON CONFLICT;gift claimed;no auto refund          already-enrolled test
E9   claim token expired                      `claim_expires_at` in txn;410;sweeper;no reuse   expired token test
E10  claim token leaked                       unguessable;single-use;expiry;no logs;rate;      leaked token 2nd user;
                                              `no-referrer`;authenticated;rotate               expired;concurrent
E11  email provider down/slow                 async;retry;DLQ;no email in txn;gift paid;      provider 5xx/4xx;no false
E12  refund before claim                      `charge.refunded`;`refunded`;not claimable;     refund before claim;
                                              verify Stripe;no enrollment                    no enrollment
E13  refund after claim                       `refunded_at`;`gift.refunded`;not auto-revoke;  refund after claim;no 2x
E14  idem key diff payload                    409;no 2nd gift;fingerprint;no Stripe           replay changed body;409
E15  wrong/unverified recipient email         email only for email,not auth;auth recipient;   recipient other email;
                                              no match unless policy;no token leak           email change;verified
E16  token hash collision/entropy             256-bit;unique;sha256;no raw;compare digest     entropy;unique;no dup
E17  payment amount/currency mismatch         verify Stripe vs snapshot;no paid;reconcile;   mismatch event;no paid
E18  duplicate gift.claimed event             at-least-once;consumer idempotent;no token;     kill consumer;retry;no
E19  `gift.claimed` consumer crash            outbox retry;side effects idempotent;no ack     no duplicate side effect
E20  migration schema incompatible            expand-contract;old+new;feature flag;backup     rollback;restore test
```

**Failure modes** (component; failure; effect; detect; mitigate): API down/slow→5xx, health+latency+retry+2 zones; PostgreSQL down→503, primary HA+rollback+no ack; PostgreSQL slow/lock→p95, short txn+indexes+no network; outbox/worker down→lag, age+`SKIP LOCKED`+DLQ+alert; Stripe API down/slow→no checkout, timeout+bounded retry+no charge; Stripe webhook lost/duplicate→not recorded/dup, `stripe_event_id`+provider retry+reconcile; payment wrong→no paid, verify amount+currency+reconcile+DLQ; email down/slow/4xx/5xx→late claim, `email_sends`+retry+DLQ+reissue; email wrong/leaked token→security, no token logs+rotate+rate; outbox poison→loop, DLQ+park+replay; refund→policy `D10`; expiry sweep lag→claim checks+idempotent; recipient unauth→401, require auth; migration→expand-contract+tests. 

R1 residual: `claimed` final; refund-after-claim revocation not implemented; admin policy needed. R2 residual: exact Stripe event names/fields verify current Stripe docs; no price/quota/SLA claimed. R3 residual: PostgreSQL outbox simple now; revisit Kafka-style log if volume/replay needs; no multi-region.

## 10. Decisions

```text
D1  Payment collection via Stripe Checkout Session
    Context   : F1 F7 N1 N2; buyer pays; avoid card data; Stripe requested; no custom PCI scope
    Options   : (a) Stripe Checkout Session  (b) custom checkout with Stripe Elements + own server
    Chosen    : (a)
    Because   : N2 requires not losing payment; Checkout reduces card handling; N1; simpler; no card data on API
    Gave up   : custom UX; Stripe-hosted page; redirect; Stripe fees/pricing verify in docs
    Revisit if: embedded checkout/custom fields needed -> (b); still no card data on our servers

D2  Stripe source of truth + local `gifts` projection; not full double-entry ledger
    Context   : N2; F1; paid before claimable; refunds; no moving money between our users
    Options   : (a) local payment records only  (b) Stripe source of truth + local projection + reconciliation
    Chosen    : (b)
    Because   : N2; Stripe knows payment state; local table tracks gift/claim; reconciliation; no double charge
    Gave up   : not a full double-entry ledger; course sale not user-to-user transfer; reconciliation job TODO
    Revisit if: accounting export or user balances needed -> add ledger; not triggered by F1-F8

D3  Transactional outbox in PostgreSQL; no dual writes; no Kafka
    Context   : N2 N4; email + events; Stripe webhook; reliability; N1 PostgreSQL; no trigger
    Options   : (a) DB write + queue dual write  (b) outbox + relay + idempotent consumer; no Kafka
    Chosen    : (b)
    Because   : N2 N4; no lost events; no dual write; PostgreSQL outbox; current low volume; no Kafka trigger
    Gave up   : worker + outbox table; at-least-once; no global ordering; DLQ needed; not exactly-once
    Revisit if: event volume/replay needs Kafka-style log; no trigger now

D4  Claim token: 256-bit random; store SHA-256 hash; single-use; expiring; authenticated claim
    Context   : F3 F6 N3; email link; no token leakage; recipient claims into own account
    Options   : (a) store raw token  (b) store SHA-256; random; single-use; expiry; rate limits; no logs
    Chosen    : (b)
    Because   : N3 F6; raw only in email; DB breach doesn't reveal usable token; no raw in outbox/logs; no email match
    Gave up   : token not recoverable from DB; resend must rotate; bearer token if leaked before claim; rate limits
    Revisit if: security policy requires recipient-email match -> bind + verify email; not default

D5  Claim atomicity: single txn + `SELECT FOR UPDATE` + `UNIQUE(user_id,course_id)`; no network inside
    Context   : F3 F5 N2; concurrent claims; retry; already-enrolled; no double enrollment; no double effect
    Options   : (a) check then insert  (b) lock + check + insert ON CONFLICT + status in one txn; no network inside
    Chosen    : (b)
    Because   : N2 F5; prevents race; retry safe; unique backstop; no third-party inside txn; `claimed` retry
    Gave up   : lock wait; short transaction; no exactly-once end-to-end; consumers still idempotent
    Revisit if: hot recipient/course lock contention -> `UNIQUE`+`ON CONFLICT`; per-key queue; not triggered

D6  Pending gift before Stripe; `gift_id` metadata; `Idempotency-Key`; no charge before confirmation
    Context   : F1 F4 N2; `POST /gifts` retry; Stripe session; webhook-before-commit; reconciliation
    Options   : (a) create gift only after webhook  (b) pending row before Stripe; `gift_id` metadata; idem; second txn
    Chosen    : (b)
    Because   : N2; no orphaned paid event; `gift_id` correlates; pending not claimable; no double gift/charge
    Gave up   : pending rows for abandoned checkouts; `cancelled`/cleanup; no gift before payment; Stripe outside txn
    Revisit if: abandoned checkout volume grows -> sweeper for pending; `cancelled`; reconciliation

D7  Claim token issued by email sender; raw token never persisted in outbox; rotation on resend
    Context   : F2 F6 N3; send raw token; store only hash; reliable email; no raw token in DB outbox
    Options   : (a) persist raw token in `outbox`  (b) worker generates raw; stores hash; sends email; discards raw
    Chosen    : (b)
    Because   : N3 F6; no raw token in persistent outbox; DB breach doesn't reveal token; retry rotates + newest wins
    Gave up   : token not recoverable; resend invalidates old token; `email_sends` pending logic; no raw token replay
    Revisit if: token provider/KMS needed -> encrypt transient; not default; verify email before claim separately

D8  Email asynchronously via outbox; `email_sends` claim send; message key; retries; DLQ
    Context   : F2 N4; email provider can be down; payment must not depend on email; no token in txn; no duplicate email
    Options   : (a) send email in request/webhook  (b) outbox + worker + `email_sends` + message key + retry + DLQ
    Chosen    : (b)
    Because   : N4 N2; payment not blocked; at-least-once + idempotent; no network in txn; no lost claim email
    Gave up   : eventual email; `email_sends`; retry complexity; no guarantee email arrived to recipient; monitor
    Revisit if: real-time email guarantee needed -> provider webhooks + status; not triggered

D9  Stripe webhook: verify signature; store event id; ack fast; async process; paid status not `completed` alone
    Context   : F7 N2; Stripe webhooks; async payments; duplicate/late; no charge before paid; no card data
    Options   : (a) trust `checkout.session.completed` + sync process  (b) verify sig + `stripe_event_id` + async + paid
    Chosen    : (b)
    Because   : N2 F7; `completed` not always paid; duplicate safe; no network in request; provider retries; verify Stripe
    Gave up   : async; event handling; `stripe_events`; reconciliation; exact event names verify current Stripe docs
    Revisit if: only sync payment method + still verify paid; no weakening; verify docs

D10  Payment states + no auto-revoke after claim; `paid -> claimed`; `refunded` policy separate
    Context   : N2; refund; state machine; not scope; no accidental enrollment removal; no double refund
    Options   : (a) auto-revoke enrollment on refund  (b) mark `refunded_at`; no auto-revoke; admin revocation; paid only
    Chosen    : (b)
    Because   : N2; feature doesn't specify refund revocation; no accidental data loss; `refunded` unclaimed can't claim;
                policy open; no money movement between users; verify Stripe refund events in docs
    Gave up   : refunded claimed gift not auto-removing enrollment; admin action; policy needed; R1
    Revisit if: product requires refund revokes course -> auto-revoke + notify; requires policy + authz; not now
```

## 11. Tests

Pyramid; map claims; real PostgreSQL; Stripe sandbox/mocks; no production card data; feature flag; canary; expand-contract. No test compares value to itself; no weakening; no production test data. 

- **F1/F4**: no paid without webhook; no enrollment before paid; `POST /gifts` replay; no second session/charge; kill after Stripe call.
- **F2**: email stub; `email_sends` pending/sent; kill worker before/after send; retry; sent once; no raw token in outbox/logs; provider 5xx/4xx.
- **F3/F5**: authenticated recipient; not buyer-only; already-enrolled; `ON CONFLICT`; `FOR UPDATE`; `UNIQUE`; retry; two parallel claims; claimed retry; timeout.
- **F6**: sha256; no raw storage; 256-bit; no logs; `no-referrer`; single-use; expiry; rate limit; leaked token second user; concurrent; rotate.
- **F7/N2**: contract test; invalid sig; duplicate event; async; `stripe_event_id`; no card fields in DB/logs; bad sig; replay; unknown event; before-commit; verify amount+currency; no paid on mismatch; refund; reconciliation; no double.
- **N3**: log scan; no token/email/card in metrics; least privilege; log injection; error; no PII.
- **N4**: outbox retry; DLQ; `SKIP LOCKED`; two workers; expiry idempotent; retry safe; provider down; DB slow; poison; kill consumer.
- **E1-E20**: unit + integration + concurrency named tests.
- **Migration**: expand-contract; old+new code; backfill idempotent; no long lock; rollback; restore backup; `UNIQUE`.
- **SLOs**: verify no SLO claimed; add SLI payment confirm→claimable, claim success, claim email sent, webhook processing; error budget TBD. 

## 12. Code skeleton

Python; existing framework; ports and adapters; `gifts/` inside modular monolith. No boilerplate; `...`. No network inside txn; no card data; no token raw persistence; no token in logs; parameterized SQL. `asyncpg`/`psycopg`; `stripe` library; email adapter. `secrets.token_urlsafe(32)`; `hashlib.sha256`; `hmac.compare_digest` where comparing outside DB. Tag lines with D1-D10/F4/F5/N1/N2/N3.

```text
app/gifts/
  __init__.py
  ports.py          # PaymentProvider, EmailSender, Clock, Tx; no vendor imports in core
  models.py         # Gift, GiftStatus, ClaimResult, Amount ...
  service.py        # create_gift, claim_gift; no network inside txn; N2; D5 D6
  webhooks.py       # handle_stripe_webhook; signature + store + outbox; C7; no token
  jobs.py           # process_stripe_event, send_claim_email, sweep_expired, relay_outbox
  tokens.py         # generate_raw_token, hash_token; D4 D7
  schema.sql        # migration in section 7; expand-contract; no card data; no raw token
  routes.py         # framework adapter; auth; RFC9457; OpenAPI
app/shared/
  outbox.py         # insert/select SKIP LOCKED; idempotent consumers; D3
  email.py          # adapter; message key; no token logs
  stripe_adapter.py # adapter; no Stripe object inside DB txn; D1 D9
```

```python
# gifts/tokens.py
import hashlib, secrets

def generate_raw_token() -> str:
    return secrets.token_urlsafe(32)                     # D4: 256-bit; raw only to email provider

def hash_token(raw: str) -> bytes:
    return hashlib.sha256(raw.encode("utf-8")).digest()  # D4 D7: store hash, not raw
```

```python
# gifts/ports.py
from typing import Protocol

class PaymentProvider(Protocol):
    def create_checkout_session(self, *, gift_id: str, amount_minor: int, currency: str,
                                success_url: str, cancel_url: str, idempotency_key: str) -> str: ...
    # verify webhook in adapter; raw body + signature; no card data

class EmailSender(Protocol):
    def send_claim_email(self, *, recipient_email: str, recipient_name: str | None, course_title: str,
                         buyer_name: str | None, message: str | None, claim_url: str, expires_at_iso: str,
                         message_key: str) -> None: ...   # raw token only in claim_url; not logged
```

```python
# gifts/service.py
def create_gift(db, buyer_id: str, body, idem_key: str) -> "CreateGiftResult":
    fingerprint = canonical_fingerprint(body)                  # D6; 409 if same key diff payload
    with db.transaction():
        replay = find_idempotent(db, buyer_id, idem_key)       # unique(buyer,key); no second gift
        if replay: return replay                               # no Stripe call on replay inside txn
        course = load_purchasable_course(db, body.course_id)   # snapshot; 404/422
        gift_id = new_uuid()
        insert_pending_gift(db, gift_id=gift_id, buyer_id=buyer_id, course=course,
                            recipient_email=normalize_email(body.recipient_email),
                            recipient_name=body.recipient_name, message=body.message,
                            amount_minor=course.price_minor, currency=course.currency,
                            idem_key=idem_key, fingerprint=fingerprint)  # pending_payment; no token
    # outside txn; no network inside; D1 D6; Stripe idempotency
    checkout_url = payments.create_checkout_session(..., gift_id=gift_id, idempotency_key=f"gift:{gift_id}")
    with db.transaction():
        update_checkout_session(db, gift_id, checkout_url)     # never downgrade paid; reconcile on conflict
    return CreateGiftResult(gift_id, "pending_payment", checkout_url)

def claim_gift(db, recipient_user_id: str, raw_claim_token: str) -> "ClaimResult":
    token_hash = hash_token(raw_claim_token)                   # D4; no raw token in DB/logs
    with db.transaction():
        gift = db.query_one("SELECT ... FROM gifts WHERE claim_token_hash=%s FOR UPDATE", token_hash)  # D5
        if gift is None: raise ClaimNotFound()                 # 404; no raw token echo
        if gift.status == "claimed" and gift.claimed_by_user_id == recipient_user_id:
            return ClaimResult(gift_id=gift.id, already=True)  # retry safe; no re-enroll
        if gift.status != "paid" or gift.refunded_at is not None: raise NotClaimable()
        if gift.claim_expires_at is None or gift.claim_expires_at <= utcnow():
            mark_expired(db, gift.id); raise ClaimExpired()    # 410; no side effects otherwise
        db.execute("INSERT INTO enrollments (user_id,course_id,source,gift_id) VALUES (%s,%s,'gift',%s) "
                   "ON CONFLICT (user_id,course_id) DO NOTHING", recipient_user_id, gift.course_id, gift.id)  # F5
        db.execute("UPDATE gifts SET status='claimed', claimed_by_user_id=%s, claimed_at=now(), "
                   "claim_token_used_at=now(), version=version+1 WHERE id=%s AND status='paid'",
                   recipient_user_id, gift.id)                 # re-check; no network
        insert_outbox(db, "gift.claimed", gift.id, {"gift_id": gift.id, "user_id": recipient_user_id})  # no token; D3
    return ClaimResult(gift_id=gift.id, already=False)
```

```python
# gifts/webhooks.py
def handle_stripe_webhook(raw_body: bytes, stripe_signature: str, verifier, db) -> None:
    event = verifier.construct_event(raw_body, stripe_signature)  # verify signature+timestamp; raw body; raise->400
    with db.transaction():
        inserted = db.execute(
            "INSERT INTO stripe_events (stripe_event_id,event_type,payload) VALUES (%s,%s,%s) "
            "ON CONFLICT (stripe_event_id) DO NOTHING RETURNING 1",
            event.id, event.type, minimal_json(event))           # no token; no card data
        if inserted:
            insert_outbox(db, "stripe.event", uuid_from(event.id), {"stripe_event_id": event.id})  # D3 D9
        # no gift update; no email; no Stripe call; COMMIT; return 200 once stored; 503 if DB down
```

```python
# gifts/jobs.py
def process_stripe_event(db, stripe_event_id: str) -> None:
    event = load_stripe_event(db, stripe_event_id)
    if event.processed_at: return
    gift_id = extract_gift_id(event)                            # metadata/client_reference_id/session/payment; retry
    with db.transaction():
        gift = select_for_update_gift(db, gift_id)
        if is_payment_confirmed(event, gift):                   # verify paid + amount_minor + currency + not already paid
            db.execute("UPDATE gifts SET status='paid', paid_at=now(), stripe_payment_intent_id=%s, version=version+1 "
                       "WHERE id=%s AND status='pending_payment'", payment_intent_id(event), gift.id)  # D9; no downgrade
            insert_outbox(db, "gift.paid", gift.id, {"gift_id": gift.id})
            insert_outbox(db, "gift.claim_email_requested", gift.id, {"gift_id": gift.id})  # no token; D7 D8
        elif is_payment_failed(event): mark_payment_failed(db, gift.id)
        elif is_refund(event): mark_refunded(db, gift.id)        # D10; no auto-revoke; verify Stripe docs
        mark_stripe_event_processed(db, stripe_event_id)         # same txn; retry if fails; DLQ

def send_claim_email(db, email: EmailSender, gift_id: str) -> None:
    kind = "claim_email"; message_key = gift_id
    with db.transaction():
        db.execute("INSERT INTO email_sends (gift_id,kind,message_key,status) VALUES (%s,%s,%s,'pending') "
                   "ON CONFLICT (gift_id,kind,message_key) DO NOTHING", gift_id, kind, message_key)  # claim send
        if email_already_sent(db, gift_id, kind, message_key): return
        gift = select_for_update_gift(db, gift_id)
        if gift.status != "paid" or gift.claimed_by_user_id: return
        raw = generate_raw_token()                              # D7; not stored raw; not in outbox
        db.execute("UPDATE gifts SET claim_token_hash=%s, claim_token_issued_at=now(), "
                   "claim_expires_at=now()+interval '90 days' WHERE id=%s", hash_token(raw), gift_id)  # A6; rotate
        claim_url = f"https://app.example.com/gifts/claim#token={raw}"  # raw only to provider; no logs
    email.send_claim_email(..., claim_url=claim_url, message_key=message_key)   # outside txn; no raw in DB/logs
    with db.transaction():
        mark_email_sent(db, gift_id, kind, message_key)
        insert_outbox(db, "gift.claim_email_sent", ..., {})      # no token

def sweep_expired(db) -> None: ...                              # SKIP LOCKED; idempotent; `gift.expired`
def relay_outbox(db) -> None: ...                               # SELECT FOR UPDATE SKIP LOCKED; mark processed; DLQ
```

## 13. Open questions (defaults used; not blocking)

1. Existing schema/`enrollments` semantics? Default A1/A7: verify `users`,`courses`,`enrollments`,`payments`,Stripe mappings; `UNIQUE(user_id,course_id)`; add `source`,`gift_id`.
2. Claim expiry + refund-after-claim policy? Default A6 90 days; D10/R1 no auto-revoke; admin revocation; confirm.
3. Require claiming email match recipient/verified email? Default D4 no match; authenticated recipient; token bearer; confirm security policy. Verify exact current Stripe event names/docs + email provider before launch (R2).

A full copy of this plan is saved at `/tmp/opencode/gift-course-feature.md`.
