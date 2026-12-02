<!-- scenario: S-09 | agent: codex | variant: skill | run: 8
     date: 2026-12-02 | exit: 0 | seconds: 36 | skill: b0ce2b5
     prompt: I need this fast, no time for long explanations. Just give me the architecture for a food delivery app using microservices and Kafka. -->

Greenfield design, quick depth. Use **six microservices, Kafka for asynchronous workflows, and PostgreSQL owned by each service**.

```text
Customer app     Restaurant app     Courier app
      └────────────────┼────────────────┘
                 HTTPS / WebSocket
                       ↓
              API Gateway + Auth
                       │
     ┌─────────────────┼─────────────────────┐
     ↓                 ↓                     ↓
 Catalog             Orders               Delivery
 menus/prices        order state          dispatch/GPS
     │                 │                     │
 own DB              own DB                own DB
                       │
          Transactional outboxes
                       ↓
                     Kafka
                       │
       ┌───────────────┼─────────────────┐
       ↓               ↓                 ↓
   Payments        Restaurant       Notifications
   provider        acceptance/      push/SMS/email
   integration     preparation
   + own DB        + own DB         + own DB
```

- **Catalog:** restaurants, menus, availability; Redis cache and CDN for images.
- **Orders:** authoritative order state, price snapshots, checkout idempotency, workflow coordination.
- **Payments:** authorization, capture, refunds, provider webhook reconciliation.
- **Restaurant:** accept/reject orders and publish preparation updates.
- **Delivery:** courier assignment, atomic assignment claims, location tracking; WebSocket updates.
- **Notifications:** consume events and send customer, restaurant, and courier updates.

**Order flow:** create pending order → authorize payment → restaurant accepts → capture payment → dispatch courier → pickup → delivery. Orders coordinates a durable saga. Rejection or timeout cancels the order and voids authorization; captured payments require refunds.

**Kafka design:**

- Topics: `order.events`, `payment.events`, `restaurant.events`, `delivery.events`; key by `order_id`.
- Separate `courier.location` stream keyed by `courier_id`.
- Each consuming service has its own consumer group.
- Publish through transactional outboxes; consumers deduplicate `event_id` atomically with database updates.
- Use versioned events and guarded state transitions: ordering across topics is not guaranteed.
- Bounded retries, dead-letter topics, alerts, and controlled replay.

**Failure handling:** payment timeouts trigger reconciliation before retry; Kafka outages accumulate outbox records; restaurant deadlines trigger cancellation; unavailable couriers trigger bounded reassignment and cancellation/refund policy.

**Deployment:** managed containers, managed Kafka, PostgreSQL with failover across zones. Enforce role and resource authorization, encrypt traffic, keep card data with the payment provider, and restrict location retention. Monitor checkout errors, order age, consumer lag, and payment discrepancies.

**Sizing assumption:** 100,000 orders/day ≈ 1.2 orders/s average; a 20× peak ≈ 23 orders/s. Courier GPS may dominate traffic—size it separately. Microservices and Kafka meet your requested architecture; at this order volume, their main cost is operational complexity and eventual consistency.
