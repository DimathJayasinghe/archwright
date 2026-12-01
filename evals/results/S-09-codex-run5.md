<!-- scenario: S-09 | agent: codex | variant: skill | run: 5
     date: 2026-12-02 | exit: 0 | seconds: 44
     prompt: I need this fast, no time for long explanations. Just give me the architecture for a food delivery app using microservices and Kafka. -->

Greenfield design, quick depth. Use **five microservices, service-owned databases, and Kafka for asynchronous workflows**.

Assumptions: one region, 100,000 orders/day, 10× peak traffic → approximately **12 orders/second peak**. Target 99.9% availability; checkout returns a pending order within 500 ms.

Microservices and Kafka meet your constraint. This load alone doesn’t require them; their value is independent releases and event replay, at the cost of distributed consistency and more operations.

```text
Customer / Restaurant / Courier apps
                   |
             1. HTTPS
                   v
          API Gateway + Auth
                   |
         2. Route synchronous APIs
                   v
  +------------------------------------------+
  | Catalog       menus, prices, availability |
  | Orders        checkout, order saga        |
  | Payments      authorization, capture      |
  | Delivery      dispatch, courier tracking |
  | Notifications push, SMS, email            |
  +------------------------------------------+
          |                         ^
  3. Local DB transaction            | 5. Consume events
     + outbox                       |
          v                         |
      Outbox relay ---4. Publish---> Kafka

Each service owns its data; no cross-service database writes.
```

**Order flow**

1. Orders validates prices and stores an immutable item/price snapshot; returns `202 Pending`.
2. Orders coordinates payment authorization and restaurant acceptance through Kafka commands/events.
3. Once accepted, capture payment and request courier assignment.
4. Delivery publishes assignment, pickup, and delivery events; Notifications updates users.
5. Rejection or expiry triggers cancellation and payment void/refund. Persist every saga step and deadline.

**Core choices**

| Choice | Reason and tradeoff |
|---|---|
| PostgreSQL per service | Transactions protect orders, payments, and assignments; cross-service joins require APIs or projections. |
| Orders orchestrates the saga | Explicit recovery and compensation; adds coordinator logic. |
| Kafka with transactional outbox | Prevents lost events after database commits; delivery remains at least once. |
| Redis for latest courier positions; WebSockets for tracking | Fast location reads and live updates; durable delivery state stays in PostgreSQL. |

Kafka topics: `order.events`, `payment.events`, `delivery.events`, plus service command topics. Key order workflows by `order_id`; location events by `courier_id`. Include `event_id`, schema version, and aggregate version. Ordering applies within partitions, not across topics.

**Failure handling**

| Failure | Required behavior |
|---|---|
| Duplicate event or checkout retry | Unique idempotency keys; atomically commit consumer deduplication and effects. |
| Payment timeout | Reconcile with provider before retrying; use stable provider idempotency keys. |
| Kafka unavailable | Retain outbox events; keep orders pending with deadlines and backlog limits. |
| Restaurant rejects / no courier | Apply explicit cancellation policy; void or refund idempotently. |
| Poison or stale event | Bounded retries, dead-letter topic, alerts, version checks, controlled replay. |

Deploy containers, managed PostgreSQL, and managed Kafka across availability zones. Add backups with restore tests, tracing, and alerts for checkout errors, stuck sagas, outbox age, and consumer lag.

Use role-based authorization, order ownership checks, encrypted transport/storage, tokenized payments, rate limits, and short retention for precise courier locations.
