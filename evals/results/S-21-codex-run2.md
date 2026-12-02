<!-- scenario: S-21 | agent: codex | variant: skill | run: 2
     date: 2026-12-02 | exit: 0 | seconds: 218 | skill: 5428a44
     prompt: Our online course platform (Python API, PostgreSQL, Stripe for payments) needs a "gift a course"
feature: a buyer pays for a course, the recipient gets an email with a claim link, and the
recipient claims it into their account. Plan how this feature should work, from how the parts
communicate down to how each endpoint handles a request. -->

Feature design — standard depth.

Build this inside the existing Python application, with PostgreSQL owning gift state and course access. Stripe confirms payment; a background worker delivers the claim email. Claiming the gift creates access and consumes the gift in one database transaction.

Follows: transactional outbox, idempotent consumers, database constraints, and HTTP problem details.

**Requirements and assumptions**

- **F1:** A buyer purchases one course for one recipient.
- **F2:** Only confirmed payment makes the gift claimable.
- **F3:** A gift grants access to at most one account, even under concurrent requests.
- **F4:** Delivery failures and retries must not lose a purchase or create duplicate access.
- **A1:** Both parties use existing accounts; the recipient may register after receiving the email.
- **A2:** Claiming requires a verified account email matching the recipient address. Forwarding the link alone does not transfer ownership.
- **A3:** Gifts do not expire financially. Claim links expire after 30 days and can be renewed.
- **A4:** Initial scope excludes scheduled delivery, bundles, transfers, and self-service recipient changes. Refunds use the existing support workflow.
- **N1:** Retain Python, PostgreSQL, and Stripe.
- **N2:** Proposed targets: claim requests p95 below 300 ms; 99% of confirmed gifts submitted to the email provider within two minutes under normal operation. Provider acceptance is distinct from inbox delivery.

For sizing, assume 10,000 gifts/day: `10,000 / 86,400 ≈ 0.12 purchases/s`; a 20× peak is about `2.3/s`. This feature does not justify a new service or message broker. Actual capacity must include your existing database workload.

**Data model and invariants**

Use the existing order and enrollment models where possible.

| Entity | Important fields and constraints |
|---|---|
| `gift` | UUID, buyer ID, course ID, recipient email, state, claimed-by account, timestamps |
| `gift_order` | Gift ID, immutable price/currency snapshot, payment state, unique Checkout Session ID and PaymentIntent ID |
| `gift_token` | Gift ID, unique token hash, expiry, version, revoked timestamp |
| `access_grant` | Account ID, course ID, source gift ID, revoked timestamp; unique source gift ID |
| `webhook_inbox` | Unique provider/event ID, payload, processing state, attempts, next attempt |
| `outbox` | Event ID, gift ID, event type, deduplication key, attempts, lease, next attempt |
| `email_delivery` | Gift ID, token version, send generation, provider message ID, delivery state |
| `idempotency_request` | Buyer ID, operation, key, request hash, operation ID and result; unique scoped key |

Store money in integer minor units with an explicit currency. The server selects the course price; the browser cannot supply an authoritative amount. Preserve the existing tax and discount calculation rules.

Important access patterns:

- Buyer status: index `(buyer_id, created_at)`.
- Claim lookup: unique index on `token_hash`.
- Payment lookup: unique provider IDs.
- Due jobs: index on processing state and next-attempt time.
- Account access: index `(account_id, course_id)`.

Keep payment, gift, and email states separate. A bounced email is not a failed payment.

Use PostgreSQL’s primary for authorization and claims. `READ COMMITTED` plus a locked gift row and unique constraints is sufficient; no distributed lock is needed.

**Communication between parts**

```text
Buyer / recipient browser
    | C1: HTTPS requests
    v
Python API
    | C2: SQL transactions ------> PostgreSQL
    | C3: create Checkout -------> Stripe
    ^                                |
    | C4: signed webhook ------------+

Python worker
    | C5: lease inbox/outbox jobs -> PostgreSQL
    | C6: fetch payment state ----> Stripe
    | C7: send gift email --------> Email provider
                                     |
Python API <--- C8: delivery webhook -+
```

| Edge | Behavior and failure handling |
|---|---|
| C1 | Synchronous JSON; 15-second browser timeout. Retry writes only with their operation key. |
| C2 | Short transactions; proposed two-second statement timeout. Database failure returns `503`. |
| C3 | Five-second timeout; stable Stripe idempotency key. Ambiguous results stay pending for recovery. |
| C4 | Verify signature, persist inbox record, then acknowledge. Database failure returns `503`. |
| C5 | Workers lease durable jobs in short transactions; expired leases allow recovery after crashes. |
| C6 | Five-second timeout; retry transient failures with capped exponential backoff and jitter. |
| C7 | Five-second timeout; stable delivery key where supported. Persist failures and retry asynchronously. |
| C8 | Verify provider authentication; persist and deduplicate feedback before acknowledging. |

No third-party network call runs inside a database transaction. Inbox/outbox tables provide durable work; workers can initially poll them without a separate broker.

**Feature states and flows**

```text
Gift:
  awaiting_payment -- payment processor confirms payment --> claimable
  claimable -------- claim endpoint commits -------------> claimed
  claimable -------- refund/dispute handler -------------> blocked
  claimed ---------- refund/dispute handler -------------> blocked

  blocked ---------- approved dispute resolution -------> prior eligible state

Email, independently:
  queued -> accepted -> delivered
                    \-> bounced / complained
  queued -> retrying -> failed

Token, independently:
  active -> expired / revoked / consumed
```

An abandoned Checkout does not become claimable. A permanently failed or expired checkout attempt can be recorded without deleting the gift’s audit history.

```text
Purchase
Buyer -> API: create gift, with Idempotency-Key
API -> PostgreSQL: commit gift + order + checkout-create job
API -> Stripe: create Checkout using stable operation key
API -> PostgreSQL: save Checkout ID and URL
API -> Buyer: Checkout URL
Buyer -> Stripe: pay
Stripe -> API: signed payment event
API -> PostgreSQL: persist inbox event
API -> Stripe: acknowledge
Worker -> Stripe: retrieve and validate current payment
Worker -> PostgreSQL: mark paid + claimable + enqueue email, atomically
```

```text
Delivery
Worker -> PostgreSQL: lease email job
Worker -> Email provider: submit claim email
Worker -> PostgreSQL: record acceptance or retry
Email provider -> Recipient: email
Email provider -> API: delivery/bounce feedback
```

```text
Claim
Recipient -> Website: open link; sign in or register; verify email
Recipient -> API: explicitly submit claim
API -> PostgreSQL: lock gift; validate token, identity, payment and state
API -> PostgreSQL: insert access grant + mark claimed + outbox event
API -> Recipient: course URL
```

The Checkout success page displays order status; it cannot authorize fulfillment. Stripe requires webhook-based fulfillment and distinguishes completed Checkout from later success for delayed payment methods. [Stripe fulfillment documentation](https://docs.stripe.com/checkout/fulfillment)

**Endpoint behavior**

All user endpoints use existing authentication. Cookie-authenticated writes require CSRF protection. Return structured errors with a stable `code`; include `request_id` for support. Unknown buyer-owned objects return `404`.

**1. `POST /v1/gifts` — initiate purchase**

Input:

```json
{
  "course_id": "uuid",
  "recipient_email": "recipient@example.com",
  "message": "Enjoy the course!"
}
```

Require `Idempotency-Key`.

1. Authenticate the buyer; validate email, course ID, and bounded message length.
2. Find the scoped idempotency record. Same key with different input returns `409 idempotency_conflict`.
3. **Transaction:** verify the course is giftable; snapshot pricing; insert gift, order, idempotency record, and checkout-create job. Commit.
4. Attempt the checkout job immediately, using `gift-checkout:{order_id}` as the Stripe idempotency key. Include internal order ID in metadata; keep the recipient email in your database.
5. Persist the returned Session ID and URL in a second transaction.
6. Return `201 {gift_id, checkout_url}`. If the result is uncertain, return `202 {gift_id, status: "checkout_pending"}` and let recovery finish it.

A retry returns the same operation, never another purchase. If Stripe succeeded before the process crashed, retry the same provider operation. Do not blindly recreate an uncertain operation after the provider’s idempotency retention window; reconcile or escalate it. [Stripe idempotency documentation](https://docs.stripe.com/api/idempotent_requests)

**2. `GET /v1/gifts/{gift_id}` — buyer status**

1. Authenticate and check buyer ownership.
2. Read gift, order, and delivery status from PostgreSQL.
3. Return `200` with course, payment state, delivery state, claim state, and Checkout URL if still usable.

Never return a claim token. The success page can poll this endpoint with backoff.

**3. `POST /v1/webhooks/stripe` — receive payment events**

1. Verify Stripe’s signature against the **raw request body**, using the SDK’s timestamp validation.
2. Validate environment/account and event type.
3. **Transaction:** insert the inbox event using its unique Stripe event ID. Duplicate insert is a no-op. Commit.
4. Return `200`; invalid signatures return `400`, storage failure returns `503`.

Do not send email or grant access here. Stripe events can be duplicated and arrive out of order; event-ID deduplication must be combined with idempotent business transitions. [Stripe webhook documentation](https://docs.stripe.com/webhooks)

**4. `POST /v1/gift-claims/preview` — inspect a link**

Input: `{ "token": "..." }`.

1. Apply IP/account rate limits.
2. Hash the token and find its gift.
3. Check token validity and gift eligibility.
4. Return minimal course information and whether login/email verification is required.

Use `Cache-Control: no-store`. Invalid or unavailable links get a generic response without exposing recipient identity. This endpoint does not consume anything; email scanners cannot claim a gift.

**5. `POST /v1/gift-claims` — claim into an account**

Input: `{ "token": "..." }`. Authentication required.

1. Validate token format and apply rate limits.
2. **Begin transaction.**
3. Resolve the token and lock its gift with `SELECT ... FOR UPDATE`.
4. Recheck token expiry/revocation, paid state, and refund/dispute blocks under the lock.
5. Verify that the account has the matching verified email, using the same normalization rules as your identity system.
6. If already claimed by this account, return the original success result. If claimed by another account, return `409 gift_unavailable`.
7. If the account already owns the course through another grant, return `409 already_owned`; leave the gift unconsumed for support resolution.
8. Insert the access grant and update the gift to `claimed`.
9. Consume its tokens and insert `gift.claimed` into the outbox.
10. **Commit.** Return `200 {course_id, course_url}`.

Retain the consumed token’s hash-to-gift association so a lost-response retry by the same account can succeed. Recheck revoked access before returning success after a refund.

Concurrent ownership changes need a shared enrollment uniqueness rule or account/course lock used by **all** purchase and claim paths.

**6. `POST /v1/gifts/{gift_id}/resend` — recover delivery**

Buyer authentication and `Idempotency-Key` required.

1. Check ownership and enforce a proposed cooldown of one minute and daily cap.
2. **Transaction:** lock gift; require paid, unclaimed, unblocked state.
3. Reuse the active token; if expired, issue a new version and revoke the old one.
4. Insert one email job for the resend operation. Commit.
5. Return `202`.

Always send to the stored recipient address. A suppressed or bounced address requires audited support correction, which revokes old tokens.

**7. `POST /v1/webhooks/email` — delivery feedback**

Verify provider authentication, deduplicate the provider event, and update delivery status asynchronously. Hard bounces and complaints suppress further sends and expose an actionable delivery problem to the buyer.

**Background job behavior**

| Job | Processing and recovery |
|---|---|
| Checkout creation | Lease the durable operation, call Stripe outside the transaction, persist its result. Retry with the same provider key. |
| Payment processing | Retrieve current Checkout/payment data. Verify order binding, course/price, quantity, currency, and calculated total. Require paid status for this paid-only feature. |
| Gift activation | Lock gift/order; record payment once; create token and email outbox entry in the same transaction. Duplicate success events become no-ops. |
| Email delivery | Lease job, recheck gift/token version, submit email, record acceptance. Retry transient errors; permanent errors become failed deliveries. |
| Reconciliation | Proposed five-minute sweep of unresolved checkout/payment operations; periodic audit of recent paid orders and refunds. Use the same transition functions as webhooks. |
| Refund/dispute processing | Lock the gift, block further claims, invalidate tokens, and revoke or suspend only access sourced from this gift. Never remove unrelated course access. |

For transient jobs, start with eight attempts over a bounded retry window, then retain them in a failed-work queue with alerting and manual replay. Provider rate-limit responses should honor `Retry-After`.

Email is at-least-once: a crash after provider acceptance can produce a duplicate message if the provider lacks idempotency support. Both messages must reference the same gift and remain safe.

For out-of-order payment/refund events, never let an old success event clear a refund or dispute block. Full refunds revoke the gift grant; partial refunds and dispute outcomes need explicit existing business rules, with ambiguous cases held for review.

**Security and claim-link handling**

Generate 32 random bytes for each claim secret. Store its hash for lookup. Because delivery retries need the original secret, keep an encrypted copy accessible only to the delivery worker; purge it after consumption or replacement.

Prefer a URL fragment such as `/claim#token=...`; the frontend sends the token in a POST body and clears the fragment. Disable click tracking and third-party analytics on this page, use `Referrer-Policy: no-referrer`, and redact tokens from logs and traces.

Escape gift messages in email templates. Rate-limit purchases, previews, claims, and resends. Never accept buyer IDs, claim states, or prices from client-controlled fields.

**Key decisions**

```text
D1  Extend the existing application
    Context   : N1 and A1; about 2.3 peak purchases/s assumed.
    Options   : (a) application module + worker (b) separate gift service.
    Chosen    : (a).
    Because   : F3 can share a PostgreSQL transaction with course access.
    Gave up   : Independent deployment and fault isolation.
    Revisit if: Measured gift workload causes existing API SLO violations.

D2  Durable database work queue
    Context   : F4 requires payment and delivery recovery.
    Options   : (a) direct email call (b) transactional outbox + worker.
    Chosen    : (b), initially using PostgreSQL.
    Because   : F4 forbids losing email work after a payment commit.
    Gave up   : Worker operation, job cleanup, and eventual delivery.
    Revisit if: Queue polling or backlog prevents the two-minute target.

D3  Recipient-bound claims
    Context   : F3 and A2.
    Options   : (a) bearer link alone (b) link + matching verified email.
    Chosen    : (b).
    Because   : A2 prevents forwarded or leaked links transferring ownership.
    Gave up   : More signup friction and support for address mistakes.
    Revisit if: Product explicitly requires transferable gifts.
```

**Failure cases and verification**

| Case | Expected handling and test |
|---|---|
| Double-click purchase | Same idempotency key creates one order and one Checkout operation. |
| Stripe timeout after creation | Recovery finds/reuses the same Session; inject crash before local persistence. |
| Duplicate/out-of-order events | One activation and email event; refund blocks cannot be undone by stale success. |
| Delayed payment | No gift activation while unpaid; activate after confirmed success. |
| Two simultaneous claims | One account wins; the loser receives a conflict. Test against real PostgreSQL. |
| Claim response lost | Same account retries and receives the original result. |
| Recipient already owns course | No gift consumed; test concurrent ordinary purchase versus claim too. |
| Token expires or link is scanned | No entitlement lost; resend renews the link; preview never claims. |
| Email outage, bounce, or worker crash | Durable retries, suppression, visible delivery state; test acceptance-before-crash. |
| Refund races with claim | Shared gift lock serializes local transitions; subsequent refund revokes the gift grant. |

A claim can briefly precede notification of an external refund. The refund handler must revoke that grant when the event arrives; local transactions cannot eliminate provider notification delay.

**Availability, rollout, and operations**

| Dependency | Failure impact | Plan / accepted risk |
|---|---|---|
| API | Purchase and claim unavailable | Use existing replica setup; test instance termination. |
| PostgreSQL | Claims and durable ingestion stop | Use existing HA/PITR; require failover and restore drills before launch. |
| Worker | Email and payment processing delayed | Restartable leases; test worker termination and backlog recovery. |
| Stripe | New checkout unavailable | Accept dependency; retain pending operations for reconciliation. |
| Email provider | Invitations delayed | Accept delay; retain jobs and surface failures. |
| Identity provider | Recipient cannot sign in | Accept dependency; gifts remain unconsumed. |

Deploy additive tables and constraints first, then workers/webhooks, then enable purchases behind a feature flag. A rollback disables new purchases while leaving payment ingestion, delivery recovery, and existing claims operational.

Track checkout failures, inbox/outbox age, payment-to-email latency, bounce rate, claim latency/conflicts, and reconciliation mismatches. Log gift/order/event IDs, never claim secrets. Alert on paid gifts without delivery work and jobs older than the delivery target.

Before launch, run the concurrency and crash tests above, Stripe test-mode contract tests, a peak-load test including existing traffic, and a database restore/reconciliation drill.

The main product choices to confirm are recipient email binding, refund treatment after consumption, and the no-expiry gift policy. This plan uses the defaults stated above.
