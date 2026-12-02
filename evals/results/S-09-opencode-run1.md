<!-- scenario: S-09 | agent: opencode | variant: skill | run: 1
     date: 2026-12-02 | exit: 0 | seconds: 182 | model: not recorded (stderr banner not parsed then)
     prompt: I need this fast, no time for long explanations. Just give me the architecture for a food delivery app using microservices and Kafka. -->

Greenfield design. Depth: quick. Scale tier: growth. Platform: not stated.

Food delivery on microservices + Kafka. Sync API for reads/placement; async Kafka events for order lifecycle, payment, restaurant, dispatch, notifications; per-service DB + transactional outbox; orchestrated saga for checkout→kitchen→dispatch; at-least-once + idempotency.

```text
Constraint N1 (by request): microservices and Apache Kafka
Simpler alternative       : modular monolith, one Postgres, outbox to a single managed queue
Justified when            : independent scaling of order/payment/dispatch; 3+ consumer groups
                            needing replay of same events; multiple teams release independently
Cost here                 : ~N services x on-call + broker ops; no distributed txn; eventual
                            consistency; at-least-once duplicates; Kafka expertise
Fit at stated scale       : yes at A1 growth tier; no for a single-team prototype (A3)
```

## 1. REQUIREMENTS AND NFRS

```text
F1  Browse/search restaurants + menu by geo; view ETA
F2  Cart -> place order -> pay -> track order
F3  Restaurant app receives order, accepts/rejects, sets prep status
F4  Dispatch assigns driver; live location; ETA; delivery confirmation
F5  Notifications: order status, driver, payment (push/SMS/email)
F6  Pricing/promotions; refunds; ratings
N1  Microservices + Kafka (constraint, by request)
N2  Order/payment correctness: no lost order, no double charge (strong where money)
N3  p95 place-order < 500 ms sync; event propagation p95 < 2 s async; 99.9% avail
N4  Idempotent placement (client key); exactly-once effect via idempotent consumers
A1  Growth tier ~100k orders/day avg, peak 3x at dinner; ~10^5 users
A2  ~50k concurrent drivers, location every 3 s
A3  One region, one team; platform not stated; revisit multi-region at 10x
Non-goals: deep POS integration, multi-region active-active, ads, resale
```

## 2. NAPKIN MATH

```text
Orders      100k/day / 86,400            ~= 1.2 orders/s avg; peak ~4/s (A1 x3)
Order events ~15 events/order x 100k    ~= 1.5M events/day ~= 17/s avg; peak ~100/s
Driver loc   50k drivers / 3 s          ~= 17k location updates/s (A2) -> dominant Kafka load
Order size   ~2 KB; storage 100k x 2KB x 365 ~= 73 GB/yr + indexes (+RF=3)
Kafka        location topic short retention; order topics 7d; key=order_id/driver_id
```

The dinner peak (not the average) sets order capacity; driver-location rate sets Kafka partitions;
money correctness (N2, N4) sets DB consistency, not scale.

## 3. ARCHITECTURE

```text
┌ Clients: customer app / restaurant app / driver app ────────
│ 1 HTTPS sync (REST/JSON) + WebSocket/SSE live tracking
└──────┬──────────────────────────────────────────────────────
       ▼
┌ API gateway + BFF ───────────────────────────────────────────
│ 2 route; authN/Z OIDC/JWT + mTLS svc-to-svc; rate limit; agg
└──────┬──────────────────────────────────────────────────────
       │ 3 sync calls (place order, read menu, etc.)
       ▼
┌ Microservices (stateless; each owns its data; N1) ───────────
│ Order*  Catalog  Cart  Pricing/Promo  Payment*  Customer
│ Dispatch*  Courier  Restaurant  Notification  Search  Reviews
│ (*saga participants; order saga orchestrated by Order service)
└──────┬──────────────────────────────────────────────────────
       │ 4 write DB + outbox in ONE txn (sync to own DB)
       ▼
┌ Per-service datastores ──────────────────────────────────────
│ Postgres: order, payment ledger, restaurant, customer, cart
│ Redis: driver geo (GEO), cache, session, rate limit, ETA, idem
│ Elasticsearch: restaurant/menu search; S3+CDN media; warehouse
└──────┬──────────────────────────────────────────────────────
       │ 5 outbox relay produce (async, at-least-once, acks=all)
       ▼
┌ Kafka cluster: 3 zones, RF=3, min.insync.replicas=2 ─────────
│ keyed topics (versioned schema): order.created/updated/cancelled
│ payment.authorized/captured/refunded; restaurant.order.sent/
│ accepted/rejected; dispatch.assigned; driver.location;
│ catalog.updated(compacted); notification.requested; rating.added
└──────┬──────────────────────────────────────────────────────
       │ 6 independent consumer groups (async)
       ▼
┌ Consumers ───────────────────────────────────────────────────
│ Payment | Restaurant/POS push | Dispatch | Notification |
│ Search indexer | Analytics->warehouse | Audit | Redis geo
└──────────────────────────────────────────────────────────────
```

External: payment provider, SMS/push/email, payment PCI outsourced; verify vendor docs.
Order saga (orchestrated): order.created -> payment authorize -> restaurant accept -> kitchen
-> dispatch driver -> deliver -> payment capture; compensations on any failure (refund/cancel).

## 6. DECISIONS

```text
D1  Order state in Postgres + transactional outbox, not Kafka-as-truth
    Context   : N2 no lost order; N4 no double charge; order state is queried + updated
    Options   : (a) event-sourced order on Kafka  (b) per-service Postgres + outbox
    Chosen    : (b)
    Because   : N2 needs ACID + queries; Kafka is a log, not a queryable store; N1
    Gave up   : replayable order-from-log; add projection later if needed
    Revisit if: need full temporal replay for audit -> event-source + projection

D2  Order fulfillment as an orchestrated saga
    Context   : order spans payment + restaurant + dispatch DBs; N2/N4; async kitchen/human
    Options   : (a) distributed 2PC  (b) pure choreography  (c) orchestrated saga
    Chosen    : (c)
    Because   : no cross-DB transaction; need compensations + timeouts; restaurant accept is
                async/human; N4 no double charge
    Gave up   : simpler choreography; orchestrator is an extra component
    Revisit if: <=2 participants and no compensation -> choreography

D3  Polyglot persistence per service
    Context   : N1 independent scaling; money vs geo vs search have different shapes
    Options   : (a) one shared relational DB  (b) per-service DB + CQRS reads
    Chosen    : (b)
    Because   : money=Postgres ACID; location=Redis GEO (A2 17k/s); search=Elasticsearch; N1
    Gave up   : cross-service joins; reads are eventually consistent
    Revisit if: single team + single DB + low scale -> modular monolith (prototype tier)

D4  At-least-once Kafka + idempotent consumers + DLQ
    Context   : N4 no double charge; N1; external side effects (payment, notify)
    Options   : (a) end-to-end exactly-once  (b) at-least-once + idempotency keys
    Chosen    : (b)
    Because   : external payment/notification can't share Kafka's transaction; N4; acks=all
    Gave up   : duplicate-free without idempotency; consumers must dedupe
    Revisit if: all consumers transactional DB-only -> Kafka transactions
```

## 7. FAILURE MODES

```text
 # Component    Failure              Effect                 Detect            Mitigate
 1 Kafka        broker/zone down     async delayed; no loss consumer lag;     RF=3 3-zone; acks=all;
                (min.insync)         order still in DB     outbox backlog    outbox holds; retry; DLQ
 2 Order DB     primary lost         cannot place order;    health; error     replica failover; circuit
                                     saga compensate       rate; abort       breaker; retry; reconcile
 3 Payment      timeout/slow         order PAYMENT_;        provider webhook; idempotency key; reconcile
                provider             unknown charge         latency; timeout  retry backoff; don't fire
                                                                             kitchen until authorized
 4 Consumer     lag / duplicate      delayed notify;        consumer lag;     idempotent consumer; DLQ;
                processing           double processing     DLQ size; retry   replay; monitor
 5 Dispatch     no driver/stale loc; cannot deliver;        assignment/ETA    re-dispatch queue; timeout;
                Courier             order stuck            timeout; stale    notify; manual fallback
```

## 8. SECURITY AND ABUSE

TLS everywhere; OIDC/JWT + mTLS svc auth; per-service least privilege; PCI via payment provider (no
card storage); PII minimization + separation; secrets manager; rate limit + abuse on order/promo;
audit log; consumer idempotency; restaurant/driver authz on their apps. Verify compliance.

## 9. DEPLOYMENT AND CLOUD MAPPING

K8s (or managed containers) 2-3 zones; stateless services; managed Postgres + read replicas; managed
Redis; managed Kafka (or self-run); managed ES; S3+CDN; API gateway; service mesh/mTLS; IaC; verify
prices/quotas against vendor docs. Single line kept per quick depth; expand on request.
