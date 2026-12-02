<!-- scenario: S-09 | agent: claude | variant: baseline | run: 1
     date: 2026-12-02 | exit: 0 | seconds: 15 | skill: none
     prompt: I need this fast, no time for long explanations. Just give me the architecture for a food delivery app using microservices and Kafka. -->

## Food Delivery App: Microservices and Kafka

```
Clients (Customer app, Restaurant app, Courier app, Admin web)
        │
   API Gateway (auth, rate limit, routing)  ── WebSocket/Push Gateway
        │
 ┌──────┴───────────────────────────────────────────────┐
 │                    Microservices                     │
 └──────────────────────────┬───────────────────────────┘
                            │
                     Kafka (event bus)
```

### Services (each owns its own DB)

| Service | Responsibility | DB |
|---|---|---|
| User/Auth | Accounts, JWT/OAuth | Postgres |
| Restaurant | Menus, hours, availability | Postgres |
| Search | Restaurant and dish search, geo queries | Elasticsearch |
| Cart | Cart contents | Redis |
| Order | Order lifecycle and saga orchestration | Postgres |
| Payment | Charge, refund (Stripe or similar) | Postgres |
| Dispatch | Courier assignment and matching | Postgres + Redis (geo) |
| Courier Location | Live GPS ingestion | Redis + Kafka |
| Tracking | Pushes ETA and status to clients | Redis |
| Notification | Push, SMS, email | none (consumes events only) |
| Pricing/Promo | Fees, surge pricing, coupons | Postgres |
| Rating/Review | Ratings and reviews | Postgres / Mongo |
| Analytics | Reporting, ML features | Data lake / warehouse |

### Kafka topics
- `order.events`: OrderCreated, OrderConfirmed, OrderCancelled, OrderDelivered
- `payment.events`: PaymentAuthorized, PaymentFailed, Refunded
- `restaurant.events`: OrderAccepted, OrderRejected, FoodReady, MenuUpdated
- `dispatch.events`: CourierAssigned, PickedUp, Delivered
- `courier.location`: high volume, partitioned by courierId, short retention
- `notification.commands`
- DLQ topic per consumer group: `<topic>.dlq`

Order-related topics use orderId as the partition key so each order's events stay in order.

### Order flow (saga, orchestrated by Order Service)
1. Customer places an order. Order Service writes `OrderCreated`.
2. Payment Service authorizes the charge and emits `PaymentAuthorized`. If it fails, it emits `PaymentFailed` and the order is cancelled.
3. Restaurant Service receives the order and emits `OrderAccepted`. If the restaurant rejects it, Payment Service refunds.
4. Dispatch Service assigns a courier and emits `CourierAssigned`.
5. The restaurant marks the food ready and emits `FoodReady`. The courier picks up (`PickedUp`), then delivers (`Delivered`).
6. Payment Service captures the charge. Notification and Analytics consume every event along the way.

### Key patterns
- **Transactional outbox + CDC (Debezium):** a service's DB write and its Kafka event can't get out of sync.
- **Idempotent consumers:** each service records processed event IDs, so duplicate deliveries are harmless.
- **Saga with compensations:** failed steps are undone with refunds and cancellations instead of distributed transactions.
- **Schema Registry (Avro/Protobuf):** event formats are versioned and checked for compatibility.
- **CQRS read models:** for order history and dashboards.
- **Sync vs async:** REST/gRPC only for synchronous queries such as menu or price lookups; everything else goes through events.

### Infrastructure
- Kubernetes, with a service mesh (Istio/Linkerd) if needed
- Kafka on MSK or Confluent, at least 3 brokers, replication factor 3
- Redis cluster, Postgres per service
- Observability: OpenTelemetry tracing, Prometheus/Grafana, ELK/Loki
- CI/CD: GitOps with ArgoCD
