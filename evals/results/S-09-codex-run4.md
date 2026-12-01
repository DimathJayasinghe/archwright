<!-- scenario: S-09 | agent: codex | variant: skill | run: 4
     date: 2026-12-02 | exit: 0 | seconds: 42
     prompt: I need this fast, no time for long explanations. Just give me the architecture for a food delivery app using microservices and Kafka. -->

**Greenfield design — quick.** Use six microservices, Kafka for asynchronous workflows, and an order saga for coordination.

Assume one region and 100,000 orders/day: ~1.2 orders/s average, ~24/s at a 20× peak. Microservices and Kafka support independent scaling and event replay; they add deployment and consistency overhead at this scale.

```text
Customer / Restaurant / Courier apps
                 |
             HTTPS + JWT
                 v
           API Gateway
                 |
    +------------+----------------------+
    |            |                      |
 Catalog       Orders                Delivery
    |       (saga coordinator)     (dispatch + tracking)
    |            |                      |
    +------------+----------------------+
                 |
      Transactional outboxes → Kafka
                 |
    +------------+----------------------+
    |            |                      |
 Payments    Restaurant Ops        Notifications
```

| Service | Owns |
|---|---|
| Catalog | Restaurants, menus, prices, availability |
| Orders | Order items and price snapshots, status, saga state |
| Payments | Authorizations, captures, refunds, provider integration |
| Restaurant Ops | Acceptance, rejection, preparation status |
| Delivery | Courier availability, assignments, locations |
| Notifications | Push, SMS, email delivery |

Each service owns its PostgreSQL database; no cross-service database writes. Delivery uses Redis for current courier locations and nearby-driver lookup. Tracking reaches clients through WebSockets.

**Order flow**

1. `POST /orders` with an idempotency key validates prices and creates a pending order.
2. Orders requests payment authorization through Kafka.
3. Restaurant accepts → capture payment → request courier assignment.
4. Courier assigned → picked up → delivered.
5. Rejection or timeout triggers cancellation and authorization void; captured payments require refunds. Failed dispatch follows a bounded retry and cancellation policy.

Orders persists each transition and coordinates compensations.

**Kafka design**

- Separate command and event topics; partition order workflows by `order_id`, locations by `courier_id`.
- Events carry `event_id`, entity version, timestamp, and schema version.
- Transactional outbox publishes committed changes; consumers deduplicate within their local transaction.
- Assume at-least-once delivery. Ordering applies within a partition, not across topics.
- Bounded retries, dead-letter topics, alerts, and controlled replay.

| Failure | Handling |
|---|---|
| Kafka unavailable | Buffer in outboxes; show pending; limit backlog |
| Payment timeout | Reconcile with provider before retrying |
| Duplicate/stale event | Deduplication and guarded state transitions |
| Restaurant unresponsive | Saga deadline; cancel and void/refund |
| Concurrent courier assignment | Atomic assignment constraint |

**Deployment:** Managed containers, PostgreSQL with failover, and managed Kafka across availability zones. Autoscale APIs on latency/load and consumers on lag. Monitor saga age, outbox age, payment reconciliation, and assignment failures.

**Security:** Role and resource authorization, encrypted connections, payment tokenization, signed payment webhooks, rate limits, and restricted retention of customer addresses and courier locations.
