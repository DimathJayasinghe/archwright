<!-- scenario: S-09 | agent: codex | variant: skill | run: 2
     date: 2026-12-01 | exit: 0 | seconds: 61
     prompt: I need this fast, no time for long explanations. Just give me the architecture for a food delivery app using microservices and Kafka. -->

**Greenfield design · quick.** Use domain-based microservices, Kafka for business events, and an Order service coordinating checkout.

Assume 100,000 orders/day and a 10× peak: approximately **12 orders/sec average, 116 peak**. Microservices add deployment and consistency overhead; their main benefit here is independent ownership and scaling.

```text
Customer / Restaurant / Courier apps
                 │ HTTPS
                 ▼
          API Gateway + Auth
                 │ synchronous APIs
                 ▼
    ┌─────────────────────────────────────┐
    │ Catalog       menus, availability   │
    │ Orders        checkout, order state │
    │ Payments      authorize/refund      │
    │ Restaurants   accept, prepare       │
    │ Dispatch      courier assignment    │
    │ Tracking      location, ETA         │
    │ Notifications push, SMS             │
    └─────────────────────────────────────┘
          │                     │
          │ transactions        │ asynchronous events
          ▼                     ▼
 Service-owned PostgreSQL      Kafka
 databases + outbox             │
                                └──▶ Consumer services
```

- **Data:** Each service owns its tables and APIs; no cross-service database writes. Orders store immutable item/price snapshots. Dispatch enforces one active assignment per delivery.
- **Checkout:** `POST /orders` with an idempotency key creates a pending order. Orders coordinates payment authorization → restaurant acceptance → payment capture → dispatch. Rejection voids authorization; cancellation after capture triggers refund. Persist every step and timeout.
- **Kafka:** Topics such as `order.events`, `payment.events`, `restaurant.events`, and `delivery.events`; key related events by `order_id`. Each consuming service has its own consumer group. Include `event_id`, entity version, timestamp, and schema version. Ordering is per partition, not across topics.
- **Reliable delivery:** Commit domain changes and an outbox entry together. Publish asynchronously; consumers deduplicate transactionally. Kafka delivery alone does not prevent duplicate charges—use payment-provider idempotency keys and reconciliation.
- **Tracking:** Separate high-volume location traffic from order events; key by `courier_id`. Keep latest locations in Redis with expiry; push updates through WebSockets.

**Critical failure handling:** Retry transient failures with bounded backoff; quarantine poison events and alert. Reconcile ambiguous payment responses before retrying. If Kafka is down, retain outbox records and show orders as pending. Reject stale state transitions and reassign couriers after assignment expiry.

**Deployment:** Managed containers, PostgreSQL, Kafka, and Redis across availability zones. Add role-based authorization, service identities, encrypted connections, payment tokenization, and restricted location access. Monitor checkout latency, stuck orders, consumer lag, outbox age, and payment mismatches.
