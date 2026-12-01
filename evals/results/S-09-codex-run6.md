<!-- scenario: S-09 | agent: codex | variant: skill | run: 6
     date: 2026-12-02 | exit: 0 | seconds: 38
     prompt: I need this fast, no time for long explanations. Just give me the architecture for a food delivery app using microservices and Kafka. -->

**Greenfield architecture — quick version.** Assume one region and 100,000 orders/day: ~1.2 orders/sec average, ~24/sec at a 20× peak. Microservices and Kafka fit your requested design; their main cost is distributed consistency and operating multiple services.

```text
Customer / Restaurant / Courier apps
                  |
             HTTPS / WebSocket
                  |
           API Gateway + Auth
                  |
     +------------+------------------------------+
     |            |             |                |
  Catalog       Orders       Payments         Delivery
 menus, prices  lifecycle    authorization     dispatch,
 availability   saga        capture/refund    GPS tracking
     |            |             |                |
  Own DB       Own DB        Own DB           Own DB
                  |
       Transactional outboxes in each service
                  |
                Kafka
                  |
       +----------+-----------+
       |                      |
 Notifications          Analytics
 push / SMS             reporting
```

- **Data:** PostgreSQL per service, with exclusive ownership. Orders store immutable item/price snapshots. Delivery owns courier assignments; Redis holds latest locations and nearby-courier lookups.
- **Checkout:** `POST /orders` with an idempotency key → persist pending order → return order ID. Orders orchestrates payment authorization → restaurant acceptance → payment capture → dispatch → delivery. Rejection cancels the order and voids authorization; failures after capture trigger a refund.
- **Kafka:** Topics `orders.events`, `payments.events`, `delivery.events`, and `courier.locations`. Key business events by `order_id`, locations by `courier_id`. Use separate consumer groups for independent subscribers. Ordering applies within a partition, not across topics.
- **Correctness:** Write state and outbox together. Consumers deduplicate `event_id`, validate state transitions, and commit offsets after durable processing. Payment calls use stable idempotency keys; unknown outcomes require reconciliation.
- **Live tracking:** Courier GPS → Delivery → Redis + location topic → WebSocket updates. Keep location traffic separate from order processing.

| Failure | Handling |
|---|---|
| Kafka unavailable | Buffer in outboxes; orders remain pending with deadlines |
| Payment timeout | Reconcile with provider before retrying |
| Restaurant rejects / times out | Cancel and void or refund payment |
| Duplicate or stale event | Deduplicate; enforce state/version checks |
| No courier available | Retry within a deadline, then cancel/refund by policy |

Deploy managed containers, PostgreSQL and Kafka across availability zones. Monitor checkout latency, stuck orders, consumer lag, outbox age and payment reconciliation. Use role-based authorization, signed payment webhooks, tokenized payments, and restricted location access.
