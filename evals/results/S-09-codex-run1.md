<!-- scenario: S-09 | agent: codex | variant: skill | run: 1
     date: 2026-12-01 | exit: 0 | seconds: 7269
     prompt: I need this fast, no time for long explanations. Just give me the architecture for a food delivery app using microservices and Kafka. -->

Greenfield design — quick. Microservices + Kafka, as requested. This adds deployment and consistency overhead; it fits best when teams need independent releases.

Assumptions: one region, 100,000 orders/day, 10× peak traffic; target 99.9% availability and checkout acknowledgment under 500 ms, with payment completed asynchronously.

Capacity: `100,000 ÷ 86,400 × 10 ≈ 12 peak orders/sec`. At 10 events/order, approximately 120 events/sec. Courier tracking scales separately: 10,000 active couriers updating every 5 seconds means 2,000 updates/sec.

```text
Customer app       Restaurant app       Courier app
     └───────────────────┬───────────────────┘
                 1. HTTPS / WebSocket
                         ▼
                API Gateway + Auth
                         │
                  2. Sync routing
                         ▼
 ┌─────────┬────────────┬──────────┬──────────┬────────────┐
 │ Catalog │ Orders    │ Payments │ Dispatch │ Tracking  │
 │ & menus │ saga owner│          │          │           │
 └─────────┴────────────┴──────────┴──────────┴────────────┘
       Each service owns its database; no cross-service SQL
                         │
              3. Async events via outbox
                         ▼
                       Kafka
                         │
              4. Async consumer groups
                         ▼
           Services / Notifications / Analytics
```

- **Catalog:** restaurants, menus, availability; relational storage, cached reads.
- **Orders:** order items, immutable price snapshots, status, restaurant acceptance and saga state.
- **Payments:** payment attempts, provider references, refunds; unique idempotency keys.
- **Dispatch:** courier availability and assignments; enforce one active assignment per order.
- **Tracking:** latest courier location and timestamps; push updates over WebSocket. Keep location streams separate from order events.
- **Notifications:** push, SMS and email; independent retries.

Use PostgreSQL for transactional service data. Index orders by `(customer_id, created_at)` and assignments by courier. Redis can hold expiring latest locations; order and payment correctness must rely on durable transactions.

**Checkout flow**

1. `POST /orders` with an idempotency key validates prices and creates `PENDING` plus an outbox event in one transaction; return `202` with the order ID.
2. Orders orchestrates payment authorization → restaurant acceptance → payment capture → dispatch.
3. Rejection or timeout triggers void/refund compensation. Track uncertain payment outcomes until reconciled.
4. `GET /orders/{id}` reads authoritative order state; notifications and analytics update asynchronously.

**Three decisions**

- **Microservices over a modular monolith:** honors your constraint and enables independent releases; costs distributed testing and on-call work. Reconsider if one team owns every deployment.
- **Kafka over direct calls/simple queues:** supports independent consumers and replay; costs broker operations and schema management. Use synchronous APIs for immediate reads.
- **Saga + outbox over distributed transactions:** keeps local writes atomic while coordinating services; costs intermediate states and compensation logic. Keep tightly coupled invariants within one service.

Kafka events carry `event_id`, `order_id`, `version`, `timestamp`, and `trace_id`. Partition order events by `order_id`; ordering applies within a partition. Consumers deduplicate transactionally. Payment-provider calls also require provider idempotency—Kafka cannot make external charges exactly once.

```text
Failure                  Response
Duplicate/stale event    Deduplicate; validate state/version
Kafka unavailable        Retain outbox; alert on backlog; bound intake
Payment timeout          Reconcile provider status before retry
Restaurant silence       Expire acceptance window; void/refund
Stale courier location   Display freshness; exclude stale dispatch candidates
```

Deploy stateless containers with managed Kafka and PostgreSQL across availability zones. Use authentication, order-level authorization, service identities, encryption, rate limits and limited location retention.

Monitor checkout latency, saga age, payment mismatches, outbox backlog and consumer lag. At 10× load, scale tracking consumers first and load-test database writes before introducing sharding.
