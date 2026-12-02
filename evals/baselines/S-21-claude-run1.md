<!-- scenario: S-21 | agent: claude | variant: baseline | run: 1
     date: 2026-12-02 | exit: 0 | seconds: 86 | skill: none
     prompt: Our online course platform (Python API, PostgreSQL, Stripe for payments) needs a "gift a course"
feature: a buyer pays for a course, the recipient gets an email with a claim link, and the
recipient claims it into their account. Plan how this feature should work, from how the parts
communicate down to how each endpoint handles a request. -->

The working directory is empty, so this plan doesn't build on any existing code. Here are my assumptions; tell me if any are wrong:
- You already have `users`, `courses`, and an `enrollments` table that grants access.
- Normal purchases already use Stripe Checkout.
- You have some background job runner (Celery, RQ, Dramatiq, or a cron-driven worker).
- Your email provider is transactional (Postmark, SES, SendGrid or similar).

---

# Gift a Course: Design Plan

## 1. Core principles

1. **The Stripe webhook is the only thing that can mark a gift as paid.** The browser redirect after checkout is only for display. Users close tabs, redirects fail, and some payment methods settle hours later.
2. **The claim token works like cash.** Whoever holds the link can claim the gift, so it must be long and random. Store only its hash, it can be used once, and it can be revoked.
3. **Every state change is a guarded SQL update.** Webhooks get retried, users double-click, and two people can open the same link. Conditional `UPDATE ... WHERE status = ...` statements and unique constraints handle this. Application-level checks alone don't.
4. **Emails are sent through a transactional outbox.** The `paid` status and the "send email" job are written in the same DB transaction. Then no gift can be paid without its email being queued, and no email can go out for a gift that was never paid.

## 2. How the parts communicate

```
 Buyer browser          API                  PostgreSQL            Stripe            Worker → Email provider
 ─────────────          ───                  ──────────            ──────            ───────────────────────
 POST /gifts ─────────► validate, price ───► INSERT gift
                        server-side            (pending_payment)
                        create Checkout ─────────────────────────► Session
 ◄──── checkout_url ────┘
 redirect to Stripe ──────────────────────────────────────────────► pays
                                                                     │
                        POST /webhooks/stripe ◄──────────────────────┘ checkout.session.completed
                        verify sig, dedupe ─► BEGIN
                                              gift → paid
                                              INSERT outbox(send_gift_email)
                                              COMMIT
                                                                                       poll outbox ─► send email
 Recipient                                                                             gift.emailed_at = now()
 clicks link ─► frontend /gift/claim#<token>
   GET /gifts/claim/preview (token) ─► lookup by hash ─► course title, sender name
   (login / signup if needed)
   POST /gifts/claim (token, auth) ─► BEGIN
                                       UPDATE gift → claimed WHERE status='paid'
                                       INSERT enrollment
                                       INSERT outbox(notify_buyer_claimed)
                                       COMMIT
```

Synchronous calls: browser → API, and API → Stripe (creating the session).
Asynchronous calls: Stripe → API (webhooks), and DB outbox → worker → email provider.

## 3. Data model

```sql
CREATE TYPE gift_status AS ENUM (
  'pending_payment',  -- checkout created, not paid
  'paid',             -- paid, claimable (email may or may not be sent yet)
  'claimed',
  'cancelled',        -- checkout expired/abandoned or payment failed
  'refunded'          -- refunded/disputed before claim; token dead
);

CREATE TABLE gifts (
  id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  buyer_user_id         BIGINT NOT NULL REFERENCES users(id),
  course_id             BIGINT NOT NULL REFERENCES courses(id),
  recipient_email       CITEXT NOT NULL,
  recipient_name        TEXT,
  sender_display_name   TEXT NOT NULL,
  message               TEXT CHECK (char_length(message) <= 1000),
  deliver_at            TIMESTAMPTZ,              -- optional scheduled delivery (e.g. birthday)
  amount_cents          INTEGER NOT NULL,         -- locked at purchase time
  currency              CHAR(3) NOT NULL,
  status                gift_status NOT NULL DEFAULT 'pending_payment',
  stripe_checkout_session_id TEXT UNIQUE,
  stripe_payment_intent_id   TEXT UNIQUE,
  claim_token_hash      BYTEA UNIQUE,             -- sha256(token); NULL until paid
  claimed_by_user_id    BIGINT REFERENCES users(id),
  claimed_at            TIMESTAMPTZ,
  emailed_at            TIMESTAMPTZ,
  paid_at               TIMESTAMPTZ,
  idempotency_key       TEXT,
  created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (buyer_user_id, idempotency_key),
  CHECK ((status = 'claimed') = (claimed_by_user_id IS NOT NULL))
);
CREATE INDEX ON gifts (buyer_user_id, created_at DESC);
CREATE INDEX ON gifts (status, deliver_at) WHERE status = 'paid' AND emailed_at IS NULL;

-- Existing table; add provenance + guarantee one enrollment per user/course
ALTER TABLE enrollments ADD COLUMN source TEXT NOT NULL DEFAULT 'purchase';  -- 'purchase' | 'gift' | ...
ALTER TABLE enrollments ADD COLUMN gift_id UUID UNIQUE REFERENCES gifts(id);
-- ensure: UNIQUE (user_id, course_id)

CREATE TABLE stripe_events (           -- webhook dedupe
  event_id     TEXT PRIMARY KEY,
  type         TEXT NOT NULL,
  received_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  processed_at TIMESTAMPTZ
);

CREATE TABLE outbox (
  id           BIGSERIAL PRIMARY KEY,
  kind         TEXT NOT NULL,          -- 'gift_email', 'gift_claimed_notice', 'gift_reminder', ...
  payload      JSONB NOT NULL,
  run_after    TIMESTAMPTZ NOT NULL DEFAULT now(),
  attempts     INT NOT NULL DEFAULT 0,
  locked_until TIMESTAMPTZ,
  done_at      TIMESTAMPTZ
);
```

**Why the token is stored as a hash:** if the DB leaks or someone with read access looks at the table, the stored values can't be used to claim gifts. The plaintext token exists only in memory while the email is being built. Because "resend" can't recover the old token, it **rotates** the token (new token, new hash), which also invalidates the old link.

## 4. State machine

```
pending_payment ──(checkout.session.completed, paid)──────────► paid ──(claim)──► claimed
       │         ──(async_payment_succeeded)──────────────────►  │                  │
       │                                                        │                  │ refund/dispute
       ├──(session.expired / async_payment_failed)──► cancelled  │                  ▼
       │                                                        └─(refund/dispute)─► refunded
       │                                                                            (enrollment revoked
                                                                                     per refund policy)
```
Every transition is a single statement of the form `UPDATE gifts SET status = :new ... WHERE id = :id AND status = :expected RETURNING *`. If it returns zero rows, the transition already happened or isn't allowed. The code then treats that as a no-op or returns a conflict, and never overwrites the existing state.

## 5. Endpoints

### 5.1 `POST /gifts`: create a gift and start checkout
**Auth:** buyer must be logged in. **Header:** `Idempotency-Key` (client-generated UUID).

Request:
```json
{ "course_id": 42, "recipient_email": "a@b.com", "recipient_name": "Ana",
  "sender_display_name": "Sam", "message": "Happy birthday!", "deliver_at": "2026-12-25T09:00:00Z" }
```
Handling:
1. Validate the input. Check email syntax, the message length limit, and that `deliver_at` is in the future and no more than about a year away. Strip or escape HTML from `message` and the names, because they get rendered into an email.
2. Load the course and confirm it's published and giftable. **Calculate the price on the server.** Never accept a price from the client.
3. If a gift already exists for this `(buyer_user_id, idempotency_key)`, return its existing `checkout_url`, or recreate the session if the old one expired. That prevents a double-submit from creating two gifts.
4. INSERT the gift with status `pending_payment`.
5. Create a Stripe Checkout Session with:
   - `mode=payment` and a `line_items` price taken from the course
   - `client_reference_id=gift.id` and `metadata={"gift_id": ..., "kind": "gift"}`
   - `payment_intent_data.metadata` set to the same values, so refund and dispute events can be traced back to the gift
   - `success_url=/gifts/{id}/thanks` and `cancel_url=/courses/{slug}`
   - `expires_at` set to now + 1h
   - Stripe idempotency key `gift-{id}-checkout`
6. Save `stripe_checkout_session_id` and return `201 { gift_id, checkout_url }`.

Errors: `404` course not found, `422` validation failed, `409` course not giftable, `502` Stripe call failed. If Stripe fails, the gift stays in `pending_payment` and the cleanup job (section 6) cancels it later.

**Don't check whether the recipient already owns the course.** Doing so would let anyone find out what courses a given email address has bought. That case is handled at claim time (5.5).

### 5.2 `POST /webhooks/stripe`
**Auth:** Stripe signature only. Reject with `400` if `Stripe-Signature` doesn't verify against the raw body.

Handling:
1. Verify the signature with `stripe.Webhook.construct_event(raw_body, sig, secret)`.
2. Run `INSERT INTO stripe_events(event_id, type) ON CONFLICT DO NOTHING`. If the row already exists and `processed_at` is set, return `200` immediately (it's a duplicate).
3. Dispatch on `event.type`, each in its own DB transaction:

| Event | Action |
|---|---|
| `checkout.session.completed` | If `payment_status == "paid"`, call `mark_paid(gift_id)`. If it's `unpaid` (delayed payment methods), do nothing and wait for the async event. |
| `checkout.session.async_payment_succeeded` | `mark_paid(gift_id)` |
| `checkout.session.async_payment_failed` / `checkout.session.expired` | `pending_payment → cancelled` |
| `charge.refunded` (full) / `charge.dispute.created` | Look up the gift by `payment_intent`. If `paid`, set it to `refunded` and null `claim_token_hash`. If `claimed`, set it to `refunded` and revoke the enrollment according to your existing refund policy. |

   `mark_paid` runs in one transaction:
   - Before using the session, check that the session's `amount_total` and `currency` match the gift.
   - `UPDATE gifts SET status='paid', paid_at=now(), stripe_payment_intent_id=:pi WHERE id=:id AND status='pending_payment'`
   - If a row was updated, generate the token with `secrets.token_urlsafe(32)`, store `sha256(token)`, and INSERT an `outbox(kind='gift_email', payload={gift_id, token}, run_after=coalesce(deliver_at, now()))`.
   - Putting the plaintext token in the outbox payload is a deliberate compromise. The worker deletes the token from `payload` once the email is sent. If you'd rather never persist the plaintext token, the worker can generate it at send time instead, the same way resend does.
4. Set `processed_at` and return `200`. Return `5xx` only for transient failures so that Stripe retries. Log and `200` any event type you don't handle.

Also send the buyer a receipt, either through a separate outbox kind or by relying on Stripe receipts.

### 5.3 Outbox worker (not an endpoint, but part of the request path)
- Pick up jobs with `SELECT ... WHERE done_at IS NULL AND run_after <= now() AND (locked_until IS NULL OR locked_until < now()) FOR UPDATE SKIP LOCKED LIMIT n`.
- For `gift_email`, re-check that the gift is still `paid`. If it was refunded in the meantime, skip it.
- Send the email using the gift's ID as the provider's idempotency key or message ID. Link format: `https://app.example.com/gift/claim#t=<token>`. The token goes in the **URL fragment**, so it never reaches server access logs, CDN logs, or `Referer` headers.
- Set `emailed_at` and `done_at`, and remove the token from the payload.
- On failure, increment `attempts` and back off exponentially. After N attempts, alert and show "delivery failed" to the buyer.
- Hard bounces reported by the provider's webhook flag the gift so the buyer is prompted to correct the email address (5.7).

### 5.4 `POST /gifts/claim/preview`: what the recipient sees before claiming
**Auth:** none. **Rate limit:** per IP, e.g. 20/min. Use POST with the token in the body rather than GET with the token in the URL, so the token stays out of logs.

Request `{ "token": "..." }`. Handling:
1. Look up the gift by `sha256(token)`. If none is found, return `404` with a generic "invalid or expired link" message. Don't reveal which part was wrong.
2. Return only what's needed to show the page: `{ course: {title, slug, thumbnail}, sender_display_name, message, status }`. `status` is `claimable`, `already_claimed`, or `unavailable` (refunded). Never return the buyer's email, the price, or the recipient's email.
3. If the request comes from a logged-in user who is already enrolled, also return `already_enrolled: true` so the UI can explain the situation before they click.

Frontend flow: read the token from the fragment and keep it in `sessionStorage` while the user logs in or signs up. Serve the claim page with `Referrer-Policy: no-referrer`.

### 5.5 `POST /gifts/claim`: redeem
**Auth:** a logged-in user is required. **Rate limit:** per user and per IP.

Request `{ "token": "..." }`. Handling, in **one transaction**:
1. `SELECT ... FROM gifts WHERE claim_token_hash = sha256(:token) FOR UPDATE`.
   - Not found → `404`.
   - Status is `claimed` and `claimed_by_user_id` is the current user → `200` with the same response as a successful claim. This makes the endpoint idempotent, so a double-click or retry doesn't fail.
   - Status is `claimed` by someone else → `409 GIFT_ALREADY_CLAIMED`.
   - Status is `refunded` or `cancelled` → `410 GIFT_UNAVAILABLE`.
2. Check whether the current user is already enrolled in `course_id`. If so, return `409 ALREADY_ENROLLED`. The gift stays `paid`, so the recipient can pass the link to someone else, or the buyer can be refunded (see open questions).
3. `UPDATE gifts SET status='claimed', claimed_by_user_id=:uid, claimed_at=now() WHERE id=:id AND status='paid'`.
4. `INSERT INTO enrollments(user_id, course_id, source, gift_id) VALUES (...)`. The `UNIQUE(user_id, course_id)` constraint is a safety net against a concurrent normal purchase. If it fires, roll back and return `409 ALREADY_ENROLLED`.
5. Insert an outbox job `gift_claimed_notice` to tell the buyer the gift was claimed.
6. Commit and return `200 { enrollment_id, course_slug }`. The frontend then redirects to the course.

**Policy choice:** the claiming account's email does **not** have to match `recipient_email`. People often have several addresses, and buyers often get the address slightly wrong. The token is the credential. If you need stricter control (e.g. corporate gifting), add an optional `require_email_match` flag on the gift.

Expiry: I recommend **not** making gifts expire by default. Many jurisdictions regulate gift expiry, and expiring a paid-for gift creates support tickets. Instead, send reminder emails at 7 and 30 days through outbox jobs scheduled at claim-email send time and skipped if the gift has been claimed.

### 5.6 `GET /me/gifts`: buyer's sent gifts
**Auth:** buyer. Returns a paginated list of `{id, course, recipient_email, status, deliver_at, emailed_at, claimed_at, delivery_failed}`. It never includes tokens.

### 5.7 `POST /gifts/{id}/resend` and `PATCH /gifts/{id}`
**Auth:** the gift's buyer (otherwise `404`, so other users can't learn the gift exists). Only allowed while `status='paid'`, otherwise `409`.
- `PATCH` lets the buyer change `recipient_email`, `recipient_name`, `message`, or `deliver_at`, either for an unsent scheduled gift or to fix a bounced address.
- `resend` **rotates** the token: a new token, a new hash, and the old link stops working. It then queues a fresh `gift_email`. Rate-limit it to something like 3 per day per gift.
- Both actions are written to an audit log.

### 5.8 Admin/support (internal)
- `POST /admin/gifts/{id}/refund` calls the Stripe refund API. The state change itself happens only when the `charge.refunded` webhook arrives, which keeps the webhook as the single path for state changes.
- `POST /admin/gifts/{id}/revoke`.
- A lookup by buyer, recipient email, or Stripe ID.

## 6. Scheduled jobs
- **Abandoned checkouts:** gifts that have been `pending_payment` for more than 2 hours are set to `cancelled`. This is a safety net in case the `expired` webhook never arrives.
- **Reconciliation:** each night, compare paid Stripe Checkout sessions where `metadata.kind=gift` against gifts. Any gift still `pending_payment` with a paid session gets `mark_paid` and raises an alert. This catches webhooks that were missed.
- **Stuck outbox jobs:** alert when a job has `attempts >= N` or has been waiting more than an hour past `run_after`.

## 7. Security checklist
- The token has 256 bits of entropy and is stored as a SHA-256 hash. Look it up by hash with a unique index; this is effectively constant-time and avoids timing attacks.
- The token is carried in the URL fragment, served with `Referrer-Policy: no-referrer`, and the preview and claim endpoints use POST bodies.
- Rate limits on preview, claim, and resend.
- The webhook signature is verified against the **raw** request body, and the endpoint is excluded from CSRF and JSON-parsing middleware.
- Prices are computed on the server, and the paid amount is checked against the gift before it's marked paid.
- User-supplied text in emails is escaped. Rate-limit gift creation per buyer, because otherwise free-text messages become a spam vector from a trusted sender. Stripe payment is a natural limit, but card-testing fraud is still possible, so keep Stripe Radar on.
- Preview and resend responses never reveal whether an email address belongs to a user or owns a course.

## 8. Testing priorities
1. Webhook delivered twice, out of order (`completed` after `expired`), or delayed. The final state must be correct and only one email must be queued.
2. Two concurrent claims of the same token: exactly one `200`, one `409`, and one enrollment.
3. A claim racing a refund webhook.
4. A recipient who is already enrolled, and a recipient who buys the course themselves in between.
5. Resend: the old token gets `404` and the new token works.
6. A delayed payment method: no email until `async_payment_succeeded`.
7. Run end-to-end tests with `stripe listen` / `stripe trigger` against a test-mode account.

## 9. Decisions for you to make
1. **Recipient already owns the course:** should this trigger an automatic refund to the buyer, or keep the gift transferable to someone else (my default), or offer store credit?
2. **Refund after claim:** should it revoke the recipient's access? This should probably follow your existing refund policy.
3. **Scheduled delivery (`deliver_at`):** include it in v1? It costs little to support since it's just the outbox `run_after`.
4. **Bundles, coupons, multi-seat gifts:** leave them out of v1. The schema can be extended later with a `gift_items` table if needed.

If you share the codebase, I can map this onto your actual models, framework, and job runner and write out the migration and handlers.
