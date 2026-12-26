<!-- scenario: S-09 | agent: claude | variant: skill | run: 2
     date: 2026-12-26 | exit: 0 | seconds: 72 | skill: 183acb9
     prompt: I need this fast, no time for long explanations. Just give me the architecture for a food delivery app using microservices and Kafka. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "ca19daa70e8522b6deb69895767e8950719797b02141ebd86c963fcea2b74303", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 2, "scenario": "S-09", "scenario_file_sha256": "95fc12bd1017c5bf1144220c5f5e7c2e848269c590d1a2adf0d9a5d158efe990", "seconds": 72.5, "skill_src": "skills/archwright", "skill_tree_sha256": "d79ccb87ba482961dd9df7438fbe4582c218c74a3452971e15a5a1d16b1c0099", "skill_version": "183acb9", "timestamp_utc": "2026-12-26T16:18:12Z", "variant": "skill"} -->

The draft is written and the format check raised nothing, so here's the design.

Greenfield design, quick depth. Food delivery on the microservices and Kafka you asked for.
Four services split by data ownership; HTTPS where a user waits, Kafka for everything after.
The scale is my assumption (100,000 orders/day); at that load Kafka is a choice, not a need.

```text
Constraint N5 (by request): microservices and Kafka
Simpler alternative       : one modular application, PostgreSQL, Redis, a managed queue
Justified when            : 5 or more teams release independently, or 3 or more independent
                            consumers need replay of the same events
Cost here                 : 4 deployables, 4 databases, a broker, sagas instead of one transaction
Fit at stated scale       : no on load (4.2 orders/s peak); partly on location pings (1,000/s)
```

Follows: database per service, transactional outbox, saga, idempotent consumer.

## 1. REQUIREMENTS AND NFRS

```text
F1  Browse restaurants and menus
F2  Place and pay for an order; restaurant accepts or rejects it
F3  Assign a courier and track the delivery live
F4  Notify customer, restaurant, and courier on each status change
N1  A customer is never charged twice; a rejected order is always refunded or voided
N2  Place order p95 under 500 ms, excluding the payment provider
N3  99.9% monthly availability for ordering
N4  Courier position on the map is at most 10 s old
N5  Microservices and Kafka (constraint, by request)
A1  100,000 orders per day, 30% of them in a 2-hour dinner peak
A2  500,000 daily users, 20 read requests each, peak 5x average
A3  5,000 couriers online at peak, one location ping every 5 s
A4  One region, 2 to 4 teams
Non-goals: groceries, route optimization, multi-region
```

## 2. NAPKIN MATH

```text
Orders avg   100,000 / 86,400            = 1.2 orders/s    -> one database is plenty
Orders peak  100,000 x 0.30 / 7,200      = 4.2 orders/s    -> still no sharding
Reads avg    500,000 x 20 / 86,400       = 116 requests/s
Reads peak   116 x 5                     = 580 requests/s  -> cache menus
Pings peak   5,000 / 5                   = 1,000 writes/s  -> keep out of the order database
```

## 3. ARCHITECTURE

```text
┌────────────────────────────────────────────────────────────────────────┐
│ Customer app, restaurant app, courier app                              │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │ 1 HTTPS, WebSocket for tracking
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│ API gateway: auth, rate limits, routing                                │
└───────┬──────────────────┬──────────────────┬──────────────────┬───────┘
        │ 2 sync           │ 3 sync           │ 4 webhook        │ 5 pings
        ▼                  ▼                  ▼                  ▼
┌────────────────┐ ┌────────────────┐ ┌────────────────┐ ┌───────────────┐
│ Catalog        │ │ Order          │ │ Payment        │ │ Dispatch      │
│ menus, search  │ │ status, saga   │ │ charge, refund │ │ match, track  │
│ PostgreSQL     │ │ PostgreSQL     │ │ PostgreSQL     │ │ PostgreSQL    │
│ + Redis cache  │ │ + outbox       │ │ + outbox       │ │ + Redis geo   │
└───────┬────────┘ └───────┬────────┘ └───────┬────────┘ └───────┬───────┘
        │                  │                  │                  │
        └──────────────────┴────────┬─────────┴──────────────────┘
                                    │ 6 publish and consume (async)
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│ Kafka: 3 brokers, replication 3, min in-sync 2                         │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │ 7 consume (async)
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│ Workers: notifications (push, SMS, email), analytics                   │
└────────────────────────────────────────────────────────────────────────┘
```

```text
Topic              Key            Producer   Consumers
order.events       order_id       Order      Payment, Dispatch, notifications, analytics
payment.events     order_id       Payment    Order, notifications
delivery.events    order_id       Dispatch   Order, notifications, analytics
catalog.events     restaurant_id  Catalog    Order (local price and availability copy)
courier.location   courier_id     Dispatch   analytics (short retention)

Order flow
PLACED -> payment AUTHORIZED -> restaurant ACCEPTED -> courier ASSIGNED -> PICKED_UP
       -> DELIVERED -> payment captured
Payment fails: CANCELLED.  Rejected, or no courier found: CANCELLED, authorization voided.
```

## 6. DECISIONS

```text
D1  Four services, split by data ownership
    Context   : N5 asks for microservices; A4 gives 2 to 4 teams
    Options   : (a) 10 or more fine-grained services  (b) Catalog, Order, Payment, Dispatch
    Chosen    : (b)
    Because   : A4 has at most 4 teams, so each service has one owner
    Gave up   : separate deploys for search, pricing, and reviews
    Revisit if: 2 teams regularly change the same service -> split it along that line

D2  Order runs the saga; events leave through an outbox
    Context   : N1 spans Order, Payment, and Dispatch, which share no transaction
    Options   : (a) each service reacts to the others' events  (b) Order orchestrates, with outbox
    Chosen    : (b)
    Because   : N1 needs one place that knows whether to void or refund
    Gave up   : some coupling to Order, and status that lags by a moment
    Revisit if: the saga grows beyond 10 steps -> use a workflow engine

D3  Live courier positions in Redis, not PostgreSQL
    Context   : A3 gives 1,000 pings/s; N4 needs positions under 10 s old
    Options   : (a) write each ping to PostgreSQL  (b) Redis geo index, Kafka for history
    Chosen    : (b)
    Because   : 1,000 writes/s is about 240x the 4.2 orders/s, and only the latest one matters
    Gave up   : durable live positions; after a Redis restart they refill from the next pings
    Revisit if: pings exceed 50,000/s -> partition the geo index by city

D4  Idempotency key per order for payments
    Context   : N1 forbids double charges; Kafka may deliver an event twice
    Options   : (a) retry the charge on timeout  (b) one key per order, reconcile unknown results
    Chosen    : (b)
    Because   : N1 allows zero double charges, and a timeout leaves the outcome unknown
    Gave up   : some orders wait in "payment pending" while reconciling
    Revisit if: pending orders exceed 1% -> add a second payment provider
```

## 7. FAILURE MODES

```text
 # Component   Failure            Effect                Detect               Mitigate
 1 Order DB    primary lost       ordering stops        health, error rate   standby failover
 2 Kafka       unavailable        orders stay PLACED    outbox backlog age   outbox holds, replays
 3 Payment     provider timeout   charge unknown        pending count        reconcile, same key
 4 Dispatch    no courier found   food goes cold        time in ACCEPTED     widen radius, void
 5 Consumer    bad or duplicate   stuck partition or    lag, dead-letter     dedupe on event_id,
               event              repeated action       count                dead-letter topic
```

## 8. SECURITY AND ABUSE

OAuth tokens with per-role access, card data only at the provider, signed webhooks, rate limits, and
courier location visible only to that order's customer while the delivery is active.

## 9. DEPLOYMENT AND CLOUD MAPPING

Managed containers, PostgreSQL, Redis, and Kafka across 3 zones (AWS: ECS, RDS, ElastiCache, MSK);
verify prices and quotas against vendor docs.

Questions that could change this:
1. What is your expected order volume? I used 100,000 per day.
2. How many teams? I used 2 to 4; with one team, start with a modular monolith.
3. Which cloud? I kept it neutral, with AWS as the example.
