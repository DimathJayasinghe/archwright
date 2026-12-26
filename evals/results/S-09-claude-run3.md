<!-- scenario: S-09 | agent: claude | variant: skill | run: 3
     date: 2026-12-26 | exit: 0 | seconds: 74 | skill: b35a469
     prompt: I need this fast, no time for long explanations. Just give me the architecture for a food delivery app using microservices and Kafka. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "ca19daa70e8522b6deb69895767e8950719797b02141ebd86c963fcea2b74303", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 3, "scenario": "S-09", "scenario_file_sha256": "95fc12bd1017c5bf1144220c5f5e7c2e848269c590d1a2adf0d9a5d158efe990", "seconds": 73.7, "skill_src": "skills/archwright", "skill_tree_sha256": "b24413334bf36af8df9d4b1e9fcab70000840c980ebe4d4d2334c014ec633a52", "skill_version": "b35a469", "timestamp_utc": "2026-12-26T16:27:21Z", "variant": "skill"} -->

Mode: Greenfield design, quick depth. Food delivery app on microservices and Kafka.

- Four services, each owning its data. Checkout is synchronous; everything after it runs on Kafka.
- Courier GPS goes to Redis, not Kafka. Payment and dispatch are the hard parts.
- At the assumed load you don't need microservices or Kafka, so the service count stays small.

Follows: database per service, transactional outbox, choreographed saga, idempotent consumer.

```text
Constraint N5 (by request): microservices and Kafka
Simpler alternative       : one modular application, PostgreSQL, a managed queue
Justified when            : 5 or more teams release independently, or 3 or more independent
                            consumers need replay of the same events
Cost here                 : 4 services to deploy and monitor, plus a broker, for 5.6 orders/s
Fit at stated scale       : no on load; partly on consumers (dispatch, notification, analytics)
```

## 1. REQUIREMENTS AND NFRS

```text
F1  Browse restaurants and menus
F2  Place and pay for an order; the restaurant accepts or rejects it
F3  Assign a courier and track the delivery live
F4  Notify customer, restaurant, and courier on each status change
N1  A customer is never charged twice for an order
N2  Checkout p95 under 800 ms, browse p95 under 200 ms
N3  99.9% monthly availability for checkout
N4  No confirmed order is lost; an order has at most one active courier
N5  Microservices and Kafka (constraint, by request)
A1  100,000 orders per day, 40% of them in a 2-hour dinner peak
A2  5,000 couriers online at peak, one GPS ping every 5 s
A3  100 browse requests per order
A4  One region, one or two teams, about 10 developers
Non-goals: multi-region, grocery, route optimization, machine-learned ETAs
```

## 2. NAPKIN MATH

```text
Average  100,000 / 86,400         = 1.2 orders/s      -> trivial
Peak     100,000 x 0.4 / 7,200 s  = 5.6 orders/s      -> one PostgreSQL primary is enough
Browse   5.6 x 100                = 560 requests/s    -> cache menus
GPS      5,000 / 5 s              = 1,000 writes/s    -> keep out of the order database
```

GPS is the largest write load, not orders.

## 3. ARCHITECTURE

```text
┌────────────────────────────────────────────────────────────────────────┐
│ Customer, restaurant, and courier apps                                 │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │ 1 HTTPS, WebSocket (sync)
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│ API gateway: auth, rate limits, routing                                │
└───────────┬───────────────────────┬────────────────────────┬───────────┘
            │ 2 browse              │ 3 checkout             │ 4 GPS, tracking
            ▼                       ▼                        ▼
┌──────────────────────┐ ┌──────────────────────┐ ┌──────────────────────┐
│ Catalog service      │ │ Order service        │ │ Dispatch service     │
│ restaurants, menus   │ │ orders, payments     │ │ couriers, matching   │
│ PostgreSQL + Redis   │ │ PostgreSQL + outbox  │ │ PostgreSQL + outbox  │
│                      │ │                      │ │ Redis (live GPS)     │
└──────────────────────┘ └──────────┬───────────┘ └──────────┬───────────┘
                                    │ 5 order.events         │ 6 delivery.events
                                    ▼                        ▼
┌────────────────────────────────────────────────────────────────────────┐
│ Kafka: order.events, delivery.events (key = order_id), *.dlq           │
└───────────┬───────────────────────┬────────────────────────┬───────────┘
            │ 7 consume             │ 8 consume              │ 9 consume
            ▼                       ▼                        ▼
┌──────────────────────┐ ┌──────────────────────┐ ┌──────────────────────┐
│ Notification service │ │ Order and Dispatch   │ │ Analytics sink       │
│ push, SMS, email     │ │ react to each other  │ │ warehouse            │
└──────────────────────┘ └──────────────────────┘ └──────────────────────┘

Sync   : Order -> Catalog (validate price), Order -> payment provider (authorize)
Async  : 5 and 6 leave through each service's outbox relay
Events : order.events    : OrderPlaced, OrderAccepted, OrderRejected, OrderCancelled
         delivery.events : CourierAssigned, NoCourierFound, PickedUp, Delivered
Saga   : authorize -> OrderPlaced -> restaurant accepts -> CourierAssigned -> PickedUp
         -> Delivered -> capture payment
Undo   : rejected, cancelled, or no courier found -> void the authorization
```

## 6. DECISIONS

```text
D1  Four services, not ten
    Context   : N5 asks for microservices; A4 gives about 10 developers
    Options   : (a) 10 fine-grained services  (b) catalog, order, dispatch, notification
    Chosen    : (b)
    Because   : A4 cannot staff 10 services; these four differ in load (560 vs 5.6 requests/s)
    Gave up   : independent deploys for payments, which live inside the order service
    Revisit if: a separate team owns payments -> split payments out

D2  Kafka behind a transactional outbox
    Context   : N4 forbids losing a confirmed order; N5 requires Kafka
    Options   : (a) write to the database, then publish  (b) outbox table plus relay
    Chosen    : (b)
    Because   : N4 fails in (a) if the service crashes between the write and the publish
    Gave up   : a little event delay; duplicates occur, so consumers dedupe on event_id
    Revisit if: relay lag exceeds 5 s at peak -> change data capture (Debezium)

D3  Live GPS in Redis, not Kafka
    Context   : F3 needs nearby couriers; A2 gives 1,000 writes/s
    Options   : (a) stream every ping through Kafka  (b) overwrite latest position in Redis
    Chosen    : (b)
    Because   : A2 replaces each position within 5 s, so losing one is harmless
    Gave up   : GPS history and replay
    Revisit if: a second consumer needs GPS history -> add a courier.location topic

D4  Authorize at checkout, capture on delivery
    Context   : N1 forbids double charges; restaurants can reject (F2)
    Options   : (a) charge at checkout and refund  (b) authorize, then capture or void
    Chosen    : (b)
    Because   : F2 rejections then need no refund; one idempotency key per operation meets N1
    Gave up   : simplicity; expired authorizations need handling
    Revisit if: over 1% of captures fail -> capture when the restaurant accepts
```

## 7. FAILURE MODES

```text
 # Component   Failure            Effect               Detect              Mitigate
 1 Payment     timeout            unknown charge       pending order age   query by key, then retry
 2 Kafka       unavailable        dispatch stalls      outbox backlog age  3 brokers, outbox holds
 3 Order DB    primary lost       checkout down        health, error rate  sync standby, failover
 4 Dispatch    two couriers       double assignment    reconciliation job  unique active assignment
 5 Consumer    poison message     partition blocked    consumer lag        bounded retry, then DLQ
```

Also needed: a timeout job that cancels orders the restaurant ignores or no courier accepts.

## 8. SECURITY AND ABUSE

OIDC tokens with per-role, per-order access checks; provider-hosted card entry so you never store card data; signed payment webhooks; rate limits on login, promo codes, and checkout.

## 9. DEPLOYMENT AND CLOUD MAPPING

Containers across 3 zones with managed PostgreSQL, Redis, and Kafka: AWS (ECS, RDS, ElastiCache, MSK), Google Cloud (Cloud Run, Cloud SQL, Memorystore, Managed Kafka), or Azure (Container Apps, PostgreSQL, Managed Redis, Event Hubs). Verify prices and limits against vendor docs.

**Questions that could change this** (defaults used):
1. What order volume do you expect? (100,000 per day)
2. How many teams? (one or two)
3. Which cloud? (none assumed)
