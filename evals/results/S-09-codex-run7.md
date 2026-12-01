<!-- scenario: S-09 | agent: codex | variant: skill | run: 7
     date: 2026-12-02 | exit: 0 | seconds: 64
     prompt: I need this fast, no time for long explanations. Just give me the architecture for a food delivery app using microservices and Kafka. -->

Greenfield design, quick depth. **Six microservices, Kafka for asynchronous workflows, and service-owned databases.** Orders coordinates checkout and delivery.

Assume 100,000 orders/day and a 10× peak: approximately **12 orders/second**. Microservices and Kafka fit your requirement; at this volume, their main cost is operational complexity rather than capacity.

```text
Customer / Restaurant / Courier apps
                  │ 1. HTTPS
                  ▼
             API Gateway
          Authentication, limits
                  │ 2. Synchronous APIs
                  ▼
     ┌──────────────────────────────┐
     │ Catalog: menus, availability │
     │ Orders: checkout, lifecycle  │
     │ Payments: authorize, refund  │
     │ Dispatch: courier assignment│
     │ Tracking: courier locations  │
     │ Notifications: push/SMS      │
     └──────────────────────────────┘
                  │ 3. Local transaction
                  ▼
       Service-owned PostgreSQL
          Business data + outbox
                  │ 4. Async outbox relay
                  ▼
                Kafka
                  │ 5. Events / commands
                  ▼
       Independent service consumers
```

**Service boundaries**

| Service | Owns |
|---|---|
| Catalog | Restaurants, menus, prices, availability; validates checkout quotes |
| Orders | Orders, immutable item/price snapshots, durable workflow state |
| Payments | Payment attempts, provider references, refunds; calls payment provider |
| Dispatch | Courier availability and atomic assignment claims |
| Tracking | Location ingestion, latest positions in Redis, WebSocket updates |
| Notifications | Templates, delivery attempts, customer/restaurant/courier alerts |

Each service exclusively writes its data. Separate logical databases can initially share a managed PostgreSQL cluster.

**Order flow**

1. Orders validates the cart and saves `PENDING` plus an outbox event atomically.
2. Payments authorizes payment using a stable idempotency key.
3. Restaurant accepts; Payments captures; Orders confirms and requests dispatch.
4. Dispatch assigns a courier; pickup and delivery events advance order status.
5. Rejection or timeout triggers cancellation and authorization void/refund as appropriate. Persist deadlines and compensation progress.

**Kafka design**

- Topics: `order.events`, `payment.events`, `dispatch.events`, `courier.locations`; separate targeted command topics.
- Business events use `order_id` as partition key; locations use `courier_id`. Ordering holds within a partition, not across topics.
- Envelope: `event_id`, `event_type`, `schema_version`, `aggregate_version`, `timestamp`, `trace_id`.
- Use transactional outboxes and **at-least-once delivery**. Consumers atomically record processed event IDs with local changes.
- Bounded retries, dead-letter topics, schema compatibility checks, and consumer-lag alerts.

**Critical failure handling**

| Failure | Handling |
|---|---|
| Payment timeout | Reconcile with provider before retrying |
| Kafka unavailable | Retain outbox; show pending state; bound checkout backlog |
| Duplicate/stale events | Deduplicate and enforce state/version transitions |
| Courier assignment race | Transactional conditional claim; retry another courier |
| Stale location | Show last-update time; expire unavailable couriers |

Deploy stateless containers, managed Kafka, and managed PostgreSQL across availability zones. Use role-based authorization, order ownership checks, encrypted location data, and tokenized payments. Monitor checkout latency, stalled orders, outbox age, and payment reconciliation failures.
