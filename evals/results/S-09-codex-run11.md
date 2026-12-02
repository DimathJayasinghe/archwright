<!-- scenario: S-09 | agent: codex | variant: skill | run: 11
     date: 2026-12-02 | exit: 0 | seconds: 80 | skill: 5428a44
     prompt: I need this fast, no time for long explanations. Just give me the architecture for a food delivery app using microservices and Kafka. -->

**Greenfield design — quick.** Use six microservices, service-owned databases, and Kafka for asynchronous workflows. Orders coordinates checkout using a saga.

Assumptions: 100,000 orders/day, 10× peak, one region. Microservices and Kafka fit independent teams and replayable events; this traffic alone doesn’t require them. Their cost is six deployments, broker operations, and eventual consistency; a modular monolith plus queue would be simpler.

**1. Requirements and scale**

Browse menus, order, pay, dispatch couriers, track delivery, send notifications. Target 99.9% availability and checkout acknowledgment p95 under 500 ms; payment completion is asynchronous.

- Orders: `100,000 / 86,400 ≈ 1.16/s`; peak `1.16 × 10 ≈ 12/s`.
- Tracking assumption: `10,000 active couriers / 5 seconds = 2,000 updates/s`. Scale tracking separately.
- Non-goals: multi-region writes and route optimization.

**2. Architecture**

```text
Customer app       Restaurant app       Courier app
      \                  |                  /
       +-------- 1. HTTPS / WebSocket -----+
                         |
                   API Gateway
                 Auth + rate limits
                         |
       +-----------------+--------------------+
       |                 |                    |
   Catalog            Orders               Delivery
 menus, prices     order state + saga    assignment, tracking
       |                 |                    |
       |              Payments                |
       |          authorization/refunds        |
       |                 |                    |
       +---- 2. Owned DB + transactional outbox+
                         |
                   3. Relay -> Kafka
                         |
             4. Independent consumer groups
            /             |                 \
     Fulfillment     Notifications      Other services
 restaurant accept,  push/SMS/email      saga responses
 preparation status
```

Each service owns its PostgreSQL data; no cross-service writes. Orders stores immutable item/price snapshots. Delivery uses Redis for latest courier positions and nearby-courier lookup; durable assignments remain in PostgreSQL.

**3. Order flow**

```text
Create PENDING order
 -> Authorize payment
 -> Restaurant accepts and reserves availability
 -> Capture payment
 -> Assign courier
 -> Pick up -> Deliver
```

Orders persists saga progress and deadlines. Rejection voids authorization; cancellation after capture triggers a refund. Courier assignment uses an atomic claim to prevent double assignment.

**4. Key decisions**

| Decision | Alternative | Reason / cost | Revisit |
|---|---|---|---|
| Six bounded services | Finer service split | Independent ownership; more deployments | Split when ownership or scaling diverges |
| Kafka + transactional outbox | Direct DB/event dual writes | Avoid lost events; relay maintenance | Tune when outbox age exceeds workflow deadlines |
| Persisted order saga | Pure event choreography | Explicit compensation and timeouts; coordinator complexity | Separate workflow engine when recovery becomes difficult |

Kafka topics: `order.events`, `payment.events`, `restaurant.events`, `delivery.events`, keyed by `order_id`; `courier.location` keyed by `courier_id`. Ordering is per partition, not across topics.

Use event IDs, schema versions, aggregate versions, idempotent consumers, and commit offsets after durable processing. Kafka transactions alone don’t make external payment effects exactly once. [Kafka delivery semantics](https://apache.googlesource.com/kafka/%2Bshow/HEAD/docs/design/design.md)

**5. Failure handling**

| Failure | Response |
|---|---|
| Duplicate checkout/event | Request idempotency key; transactional consumer deduplication |
| Payment timeout | Reconcile provider status before retrying |
| Restaurant rejects/no courier | Saga deadline; void or refund |
| Kafka unavailable | Retain outbox; alert on backlog; bound pending orders |
| Database outage | Multi-zone failover; tested backups and restoration |

**6. Security and deployment**

Use managed containers, managed PostgreSQL and Kafka across availability zones. Apply per-order authorization, tokenized payments, encrypted PII, restricted location access, and rate limits. Monitor checkout latency, saga age, consumer lag, failed refunds, and stale courier locations. A region-wide outage remains an accepted risk.
