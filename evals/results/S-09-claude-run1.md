<!-- scenario: S-09 | agent: claude | variant: skill | run: 1
     date: 2026-12-02 | exit: 0 | seconds: 95 | skill: 6755f1f
     prompt: I need this fast, no time for long explanations. Just give me the architecture for a food delivery app using microservices and Kafka. -->

This is a short design with microservices and Kafka, as you asked. Kafka earns its place here mainly because couriers send a constant stream of location updates that several services need to read. Orders on their own come in too slowly to need it.

Patterns used: transactional outbox, saga (choreography), idempotent consumer, database per service.

```text
Constraint N5 (by request): microservices and Kafka
Simpler alternative       : modular monolith, one Postgres, Redis for courier locations
Justified when            : 3+ consumers need the same stream with replay, or >1,000 events/s,
                            or 3+ teams deploying independently
Cost here                 : 6 services x on-call + broker operations
Fit at stated scale       : yes for courier locations (1,250 msgs/s, A3); weak for orders (4/s)
```

## 1. REQUIREMENTS AND NFRS

```text
F1  Browse restaurants and menus, place and pay for an order
F2  Restaurant accepts the order and marks it ready
F3  Assign a nearby courier; customer tracks the courier live
N1  Never charge twice; never lose an accepted order
N2  Browse p95 < 300 ms; place-order p95 < 800 ms
N3  Courier position on the customer map is at most 10 s old
N4  99.9% monthly availability for ordering
N5  Microservices and Kafka (constraint, by request)
A1  100,000 orders/day; 40% of them in a 3-hour dinner peak
A2  1,000,000 browse sessions/day, 20 reads each
A3  5,000 couriers online at peak, one ping every 4 s
A4  One region, payments through an external payment provider (PSP)
Non-goals: grocery, multi-region, courier payroll, ads
```

## 2. NAPKIN MATH

```text
Orders avg   100,000 / 86,400                  = 1.2 orders/s   -> one Postgres is plenty
Orders peak  40,000 / 10,800 s                 = 3.7 orders/s   -> still trivial
Browse avg   1,000,000 x 20 / 86,400           = 231 reads/s
Browse peak  231 x 3                           = ~700 reads/s   -> cache menus (Redis)
Pings        5,000 / 4 s                       = 1,250 msgs/s   -> Kafka, partitioned by courier
Ping bytes   1,250 x 200 B                     = 250 KB/s       -> small; keep 24 h = ~21 GB
```

Location pings set the load. Making orders correct (N1) sets the design.

## 3. ARCHITECTURE

```text
 Customer app      Restaurant tablet      Courier app
      └──────────────────┬───────────────────┘
                         │ 1 HTTPS + WebSocket (sync)
                         ▼
│ API gateway: auth, rate limits, WebSocket push to clients
└──┬─────────────────┬──────────────────────────┬──────────────
   │ 2 sync          │ 3 sync                   │ 7 pings, 1,250/s (sync ingest)
   ▼                 ▼                          ▼
│ Catalog svc       │ Order svc                │ Location svc
│ menus + Redis     │ Postgres + outbox table  │ stateless
                    │ 4 sync -> Payment svc -> PSP (idempotency key)
                    │ 5 outbox relay (async)    │ 8 produce, key = courier_id
                    ▼                           ▼
│ Kafka
│   order.events      key = order_id   (placed, paid, accepted, ready, delivered)
│   courier.locations key = courier_id (24 h retention)
│   dispatch.events   key = order_id   (courier assigned, picked up)
└──┬──────────────────────┬────────────────────────┬────────────────
   │ 6 consume (async)    │ 9 consume (async)      │ 10 consume (async)
   ▼                      ▼                        ▼
│ Restaurant svc        │ Dispatch svc           │ Tracking + Notification svc
│ accept / ready        │ Redis GEO of couriers  │ push position to customer WS,
│ emits to order.events │ emits dispatch.events  │ SMS / push on status change
```

The Order service reads dispatch and restaurant events to move each order to its next status (the saga). Each service has its own database, and no tables are shared.

## 6. DECISIONS

```text
D1  Order writes go through a transactional outbox
    Context   : N1 (never lose an accepted order); N5 requires Kafka
    Options   : (a) write DB then publish to Kafka (b) write order + outbox row in one transaction
    Chosen    : (b)
    Because   : (a) loses events when the process dies between the two writes, breaking N1
    Gave up   : a relay process and ~1 s extra event latency
    Revisit if: outbox lag p99 > 5 s -> switch relay to CDC (Debezium)

D2  Saga by choreography over order.events
    Context   : F1-F3 span Order, Payment, Restaurant, Dispatch services
    Options   : (a) distributed transaction (2PC) (b) saga with compensations (refund, reassign)
    Chosen    : (b)
    Because   : 3.7 orders/s (section 2) needs no 2PC; compensations cover reject and no-courier
    Gave up   : one place to see the whole flow; needs order_id tracing
    Revisit if: more than 6 steps or frequent stuck orders -> orchestrator (Temporal)

D3  Courier locations in Kafka, latest position in Redis GEO
    Context   : A3 gives 1,250 msgs/s; N3 needs <= 10 s staleness; 2 readers (dispatch, tracking)
    Options   : (a) write each ping to Postgres (b) Kafka stream, Redis holds only the latest
    Chosen    : (b)
    Because   : 1,250 writes/s of throwaway data would burden the order DB; Kafka gives replay
    Gave up   : position history beyond 24 h retention
    Revisit if: couriers exceed 50,000 (12,500 msgs/s) -> add partitions, shard Redis by city

D4  Six services, not fifteen
    Context   : N5 asks for microservices; 1.2 orders/s average (section 2)
    Options   : (a) one service per noun (b) six services split on scaling and ownership
    Chosen    : (b)
    Because   : only Location/Tracking scale differently (1,250/s vs 3.7/s); the rest is small
    Gave up   : independent deploys inside Order (cart, promos stay in Order svc)
    Revisit if: a separate team owns promos or a module deploys > 5x weekly -> split it out
```

## 7. FAILURE MODES

```text
 # Component   Failure            Effect                 Detect              Mitigate
 1 Order DB    primary lost       no new orders          health, error rate  sync replica failover
 2 PSP         timeout            unknown charge state   webhook, timeouts   idempotency key,
                                                                             reconcile first
 3 Kafka       broker down        status/tracking stall  consumer lag alert  3 brokers, RF=3,
                                                                             outbox buffers
 4 Consumer    duplicate event    double courier assign  dedupe table hits   idempotent consumers
 5 Dispatch    no courier nearby  order stuck            order age > 10 min  widen radius, then
                                                                             cancel + refund
```

Edge cases:
- **E1:** if the restaurant rejects an order after payment, the customer is refunded (the compensation step).
- **E2:** if a courier's app goes offline and the last ping is older than 30 s, the courier is dropped from Redis GEO.

## 8. SECURITY AND ABUSE

- **Login:** OAuth2/JWT at the gateway, with separate scopes for customers, restaurants and couriers.
- **Card data:** handled only by the payment provider, which keeps your services out of PCI scope.
- **Abuse:** limit order creation and promo use per user and per device.

## 9. DEPLOYMENT AND CLOUD MAPPING

Run on Kubernetes or managed containers across 3 zones, with managed Postgres (multi-AZ), managed Redis and managed Kafka (AWS MSK, Azure Event Hubs Kafka API, or Confluent on GCP). Check prices and limits in the vendor docs.

**Open questions** (I assumed these defaults):
- **Scale:** 100k orders/day (A1)?
- **Cloud provider:** none chosen, so the design doesn't depend on one.
- **Team size:** one team?
