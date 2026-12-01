<!-- scenario: S-09 | agent: codex | variant: baseline | run: 1
     date: 2026-12-01 | exit: 0 | seconds: 27
     prompt: I need this fast, no time for long explanations. Just give me the architecture for a food delivery app using microservices and Kafka. -->

```mermaid
flowchart TD
    Apps[Customer / Restaurant / Courier Apps] --> Gateway[API Gateway + Auth]
    Gateway --> Catalog[Restaurant & Menu Service]
    Gateway --> Orders[Order Service]
    Gateway --> Tracking[Tracking Service]

    Orders --> Kafka[Kafka Event Bus]
    Kafka <--> Payments[Payment Service]
    Kafka <--> Restaurant[Restaurant Operations Service]
    Kafka <--> Dispatch[Dispatch Service]
    Kafka --> Notifications[Notification Service]
    Kafka --> Analytics[Analytics]

    Dispatch --> Tracking
    Tracking --> Live[WebSocket / SSE Updates]
    Live --> Apps
```

| Service | Owns | Storage |
|---|---|---|
| Identity | Users, roles, authentication | PostgreSQL |
| Restaurant & Menu | Restaurants, menus, availability | PostgreSQL + Redis |
| Order | Order lifecycle, prices captured at checkout, saga state | PostgreSQL |
| Payment | Authorizations, captures, refunds, provider webhooks | PostgreSQL |
| Restaurant Operations | Acceptance, rejection, preparation status | PostgreSQL |
| Dispatch | Courier availability, assignment, delivery status | PostgreSQL + Redis GEO |
| Tracking | Courier locations, live customer updates | Redis with TTL |
| Notification | Push, SMS, email delivery | PostgreSQL |

**Order flow:**  
`OrderCreated → PaymentAuthorized → RestaurantAccepted → CourierAssigned → OrderPickedUp → OrderDelivered`

- Order Service coordinates a **saga**. Rejection or timeout triggers cancellation, payment void/refund, and courier release.
- Capture payment after restaurant acceptance; handle capture failure before fulfillment.
- Use REST/gRPC for queries and immediate responses; Kafka for asynchronous business events.
- Kafka topics: `order.events`, `payment.events`, `restaurant.events`, `delivery.events`, `courier.location`. Partition order-related events by `orderId`; location events by `courierId`.
- Each service owns its database. Use a **transactional outbox**, idempotent consumers, retries, and dead-letter topics. Assume at-least-once delivery.
- Put an idempotency key on checkout/payment requests. Never store raw card details.
- Deploy on Kubernetes with managed Kafka/PostgreSQL, OpenTelemetry tracing, centralized logs, and alerts for consumer lag and stuck orders.
