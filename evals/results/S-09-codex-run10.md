<!-- scenario: S-09 | agent: codex | variant: skill | run: 10
     date: 2026-12-02 | exit: 0 | seconds: 36 | skill: 394033f
     prompt: I need this fast, no time for long explanations. Just give me the architecture for a food delivery app using microservices and Kafka. -->

Greenfield design, quick depth. **Use six microservices, service-owned databases, and Kafka for asynchronous workflows.**

Assume one region, 100,000 orders/day, and a 10× peak: approximately **12 orders/s average, 116/s peak**. Microservices and Kafka fit your requirement; this order volume alone doesn’t require them. Their cost is more deployments, monitoring, and eventual consistency.

```text
Customer app       Restaurant app       Courier app
      \                   |                   /
       +------ 1. HTTPS / WebSocket --------+
                          |
                   API Gateway
                  Auth + rate limits
                          |
          2. Synchronous API routing
                          |
    +----------+----------+----------+------------+
    |          |          |          |            |
 Catalog     Orders    Payments   Delivery   Notifications
 menus       workflow  provider   dispatch   push/SMS/email
 restaurants status    refunds    tracking
    |          |          |          |
    +--- Each service owns its database ---------+
               |
       3. Transactional outbox
               |
             Kafka
               |
       4. Events to independent consumers
          Payments / Delivery / Notifications / Orders
```

- **Catalog:** restaurants, menus, prices, availability. PostgreSQL; cache popular menus.
- **Orders:** immutable price snapshots, order state, restaurant acceptance, and durable workflow coordination.
- **Payments:** authorization, capture, refunds, provider reconciliation.
- **Delivery:** courier availability, atomic assignment, delivery status; Redis for latest locations.
- **Notifications:** consumes events and sends updates.
- **Identity:** managed identity provider for customers, restaurant staff, and couriers, behind gateway authentication.

**Order flow:** create pending order → authorize payment → restaurant accepts → capture payment → assign courier → picked up → delivered. Rejection or timeout triggers cancellation and authorization release/refund. Return `202 Accepted` with an order ID; clients follow status updates.

**Kafka rules:**

- Topics: `order.events`, `payment.events`, `delivery.events`; separate `courier.locations`.
- Key business events by `order_id`; location events by `courier_id`. Ordering applies within a partition, not across topics.
- Publish through transactional outboxes. Consumers deduplicate `event_id` in the same transaction as their database changes.
- Use versioned events and explicit state transitions; delivery is **at least once**.
- Bounded retries, dead-letter topics, alerts, and controlled replay.

| Failure | Handling |
|---|---|
| Payment timeout | Reconcile provider status; retry with the same idempotency key |
| Restaurant rejects or times out | Cancel; release authorization or refund |
| Duplicate/stale event | Deduplication and state/version checks |
| Kafka unavailable | Buffer in outboxes; show pending status and bound backlog |
| Two couriers claim an order | Atomic database assignment with a uniqueness constraint |

Deploy stateless containers across availability zones with managed PostgreSQL and Kafka. Keep databases private, enforce resource authorization, tokenize payments, restrict location access, and monitor checkout latency, stuck orders, consumer lag, and outbox age.
