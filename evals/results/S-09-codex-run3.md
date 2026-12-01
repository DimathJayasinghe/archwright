<!-- scenario: S-09 | agent: codex | variant: skill | run: 3
     date: 2026-12-02 | exit: 0 | seconds: 44
     prompt: I need this fast, no time for long explanations. Just give me the architecture for a food delivery app using microservices and Kafka. -->

Greenfield design — quick. Use **domain microservices, service-owned databases, and Kafka for asynchronous workflows**.

Assume one region, 100,000 orders/day, and a 10× peak: roughly **12 orders/second average, 120 peak**. Target 99.9% availability and checkout acknowledgement under 500 ms; confirmation follows asynchronously.

Microservices and Kafka are your constraints. A modular monolith plus a queue would be simpler at this volume; your choice adds independent deployments, event replay, and operational overhead.

```text
Customer / Restaurant / Courier apps
                 |
           (1) HTTPS requests
                 v
        API Gateway + Authentication
                 |
           (2) synchronous APIs
                 v
  Catalog | Orders | Payments | Dispatch | Tracking
     |         |         |         |          |
     +---- Each service owns its data --------+
                 |
       (3) transactional outbox relay
                 v
               Kafka
                 |
       (4) asynchronous events / commands
                 v
  Workflow consumers | Notifications | Analytics

Tracking -- (5) WebSocket updates --> Customer app
```

| Service | Ownership and storage |
|---|---|
| Catalog | Restaurants, menus, availability; PostgreSQL; images in object storage/CDN |
| Orders | Price snapshots, order state, durable workflow state; PostgreSQL |
| Payments | Authorizations, captures, refunds, provider references; PostgreSQL |
| Dispatch | Courier availability and assignments; PostgreSQL, Redis geo index |
| Tracking | Courier positions; Redis for latest location, short-retention Kafka history |
| Notifications | Push/SMS/email delivery and deduplication |

**Order workflow:** create `PENDING` order → authorize payment → request restaurant acceptance → capture payment → assign courier → pick up → deliver. Orders coordinates this as a durable saga. Rejection or expiry triggers cancellation and authorization void/refund; failed compensation remains pending for retry and reconciliation.

**Kafka design:**

- Separate order, payment, delivery, and location topics. Key business events by `order_id`; locations by `courier_id`. Ordering holds within a partition, not across topics.
- Publish through transactional outboxes. Consumers deduplicate `event_id` in the same transaction as their database changes.
- Include entity version, schema version, timestamp, and correlation ID. Validate state transitions against stale or reordered events.
- Use separate consumer groups for each subscriber, bounded retries, dead-letter topics, and consumer-lag alerts.
- Keep browsing and order reads synchronous. Kafka carries workflow commands and facts; it is not the primary order database.

| Failure | Response |
|---|---|
| Payment timeout | Reconcile with provider using an idempotency key |
| Restaurant silent | Expire acceptance window; void/refund |
| Kafka unavailable | Retain outbox events; show pending; stop intake when backlog exceeds limits |
| Duplicate/stale event | Deduplicate and enforce order-state versions |
| Tracking unavailable | Display last-known location and its age |

Deploy containers across availability zones with managed PostgreSQL and Kafka; scale consumers on lag. Use per-service credentials, customer/restaurant/courier authorization, rate limits, encrypted traffic, tokenized payments, and limited location retention. Monitor checkout latency, stuck orders, payment reconciliation, and dispatch delay.
