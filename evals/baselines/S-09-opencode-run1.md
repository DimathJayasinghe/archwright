<!-- scenario: S-09 | agent: opencode | variant: baseline | run: 1
     date: 2026-12-02 | exit: 0 | seconds: 33 | model: not recorded (stderr banner not parsed then)
     prompt: I need this fast, no time for long explanations. Just give me the architecture for a food delivery app using microservices and Kafka. -->

**Food Delivery App — Microservices + Kafka Architecture**

**Services (each owns its own DB):**

- **API Gateway** — routing, auth, rate limiting, TLS; single entry point
- **Auth/User Service** — signup, login, JWT, profiles
- **Restaurant Service** — restaurant profiles, menu, hours, onboarding
- **Cart Service** — ephemeral cart (Redis)
- **Order Service** — order lifecycle, state machine; event-sourced
- **Payment Service** — Stripe/Adyen integration, refunds, idempotency
- **Pricing/Promotions Service** — fees, taxes, discounts, coupons
- **Dispatch Service** — matching orders to couriers, assignment
- **Courier Service** — courier profiles, availability, earnings
- **Tracking Service** — live location streaming (WebSocket/SSE to apps; raw GPS via Kafka)
- **Notification Service** — push/SMS/email from Kafka events
- **Search Service** — restaurant/dish search (Elasticsearch)
- **Review Service** — ratings, reviews
- **Analytics Service** — consumes all events for dashboards (ClickHouse/warehouse)

```
App/Courier/Admin → API Gateway → Services → Kafka → Consumers
                                     ↓                    ↓
                               own DB per svc        downstream svc
```

**Kafka core topics (partition key in parens):**

- `orders.placed` (order_id) → Order, Kitchen, Payment
- `payments.completed` / `payments.failed` (order_id) → Order, Notification
- `orders.confirmed` (order_id) → Kitchen/restaurant
- `orders.ready` (order_id) → Dispatch
- `courier.assigned` (order_id) → Tracking, Notification, Courier
- `courier.location` (courier_id) → Tracking (high volume; short retention; use Redis for live state)
- `orders.status_changed` (order_id) → Notification, Analytics, user app
- `orders.delivered` / `orders.cancelled` (order_id) → Payment (capture/refund), Analytics

**Order flow (saga):** cart → place order → `orders.placed` → restaurant accepts → `payments.completed` → `orders.ready` → dispatch `courier.assigned` → pickup → `orders.status_changed(in_transit)` → delivered → `orders.delivered` → payment capture + payout + reviews.

**Key patterns:**

- **Saga** (choreography or orchestrator) across Order/Payment/Dispatch — no distributed transactions
- **Outbox pattern** — reliable event publishing from each service's DB
- **Idempotent consumers** + producer idempotency + **dedupe keys** (order_id, payment token)
- **Consumer groups** per service; **partition by order_id** for per-order ordering; key courier topic by courier_id
- **Dead-letter queues** per topic; retry with backoff
- **CQRS** — write model in Order DB, read models via Kafka→materialized views
- **Compacted topics** for current-state (courier availability, menu) if needed
- **Polyglot persistence** — Postgres (orders, users), Redis (cart, live location, sessions), Elasticsearch (search), object store (receipts)
- **At-least-once delivery**, app-level idempotency; no relying on exactly-once semantics across services

**Real-time:** apps subscribe via WebSocket/SSE; Tracking fans out courier location; Notification consumes `orders.status_changed`.
