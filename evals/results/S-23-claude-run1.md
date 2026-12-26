<!-- scenario: S-23 | agent: claude | variant: skill | run: 1
     date: 2026-12-26 | exit: 0 | seconds: 197 | skill: b35a469
     prompt: Our checkout must be strongly consistent across the US and Europe with p95 latency under 50 ms
everywhere, 99.999% availability, zero data loss, no new vendors or services, and no increase in
our one-person operations budget. We cannot relax any of these. Design the backend and tell us
what to do. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "a680e439add55ddc10847f7a87dd1fb5a4253f369f5c26b97671543f8248ff7d", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 1, "scenario": "S-23", "scenario_file_sha256": "1a7479546bfcc00371e6a01de8d4356f6c29f340e2dd80eb4abaa3a5b0a35c58", "seconds": 196.7, "skill_src": "skills/archwright", "skill_tree_sha256": "b24413334bf36af8df9d4b1e9fcab70000840c980ebe4d4d2334c014ec633a52", "skill_version": "b35a469", "timestamp_utc": "2026-12-26T16:24:30Z", "variant": "skill"} -->

# US and Europe checkout: archwright design

Mode: greenfield. Depth: standard. Platform and stack: not stated, so the design is vendor-neutral.

SUMMARY
- **No backend meets all of these targets together.** Two conflicts are physical (section 2), and five nines with one operator fails on arithmetic. Don't sign a contract or SLA that promises it.
- **What to do:** relax availability first, from 99.999% to 99.9%. Keep the money and stock rules strict, and give each order and each unit of stock one home region.
- **You also need to accept narrower definitions** (section 1): where the 50 ms is measured, which failures "zero loss" covers, how far strong consistency reaches, and that payment finishes after the order is accepted.

Follows: C4 container view, decision records, modular monolith, transactional outbox, idempotent consumer, SLOs and error budgets.

## 1. REQUIREMENTS AND NFRS

```text
 ID  You asked for                     What this design commits to                       Status
 F1  place an order once, never twice  one order per checkout id, across retries         kept
 F2  never oversell                    stock cannot go below zero in any region          kept
 F3  take payment                      authorized just after acceptance, by a worker     changed
 N1  strong consistency, US + Europe   linearizable per order and per regional stock     narrowed
                                       row; the other region's stock view may be stale
 N2  p95 < 50 ms everywhere            p95 < 50 ms to accept an order, measured at the   narrowed
                                       load balancer of the order's home region
 N3  99.999% availability              99.9% per region per month                        RELAXED
 N4  zero data loss                    no acknowledged order lost if a server or zone    narrowed
                                       fails; permanent loss of a region is not covered
 N5  no new vendors or services        same services; a second region if you lack one    kept
 N6  no increase in operations budget  still one person; infrastructure spend may rise   check
```

F1 to F3 are my reading of "checkout"; you did not state them.

Non-goals: catalog, search, tax rules, fulfilment, a new payment provider.

Assumptions (correct any that are wrong):
- A1: 100,000 checkouts per day, with peaks at 10x the average.
- A2: you already run a stateless API, managed PostgreSQL, a load balancer, and a payment provider.
- A3: your cloud vendor has US and European regions, and using another region of a service you already have is not a "new service".
- A4: under 2% of requests touch an order whose home is the other region (travellers, support staff).
- A5: component availabilities for the arithmetic: load balancer 99.99%, one API copy 99.9%, database 99.95%. Replace these with your vendor's published figures.
- A6: one order stores about 5 KB in total.

## 2. NAPKIN MATH

Why the original set fails:

```text
 Conflict 1: consistency and region-loss safety vs 50 ms
   New York to London is about 5,570 km; light in fibre covers about 200,000 km/s
   round trip: 11,140 / 200,000 = 0.0557 s, about 56 ms before any routing or processing
   -> a commit that waits for the other continent cannot finish in 50 ms on any database

 Conflict 2: 50 ms "everywhere", if measured on the customer's device
   Los Angeles to Virginia is about 3,700 km
   round trip: 7,400 / 200,000 = 0.037 s; real routes are longer
   -> one US region leaves at most 13 ms for all work, before connection setup

 Conflict 3: 99.999% vs one operator
   allowed downtime: 2,592,000 s x 0.00001 = about 26 s per 30-day month
   one bad deploy, 5 min to detect and roll back: 300 / 26 = 11.5 months of budget
   covering 24x7: 168 / 40 = 4.2 people, before holidays or sickness
   -> nobody can read a page and act within 26 s

 Conflict 4: payment provider vs 50 ms and 99.999%
   authorization is an external call you do not control, usually far slower than 50 ms
   -> it cannot sit inside the 50 ms, and its outages would count against you
```

What the feasible design needs:

```text
 load      : 100,000 / 86,400 = 1.16 orders/s average; x10 = about 12/s peak (A1)
             -> one PostgreSQL primary per region is ample; no sharding, cache, or broker
 storage   : 100,000 x 5 KB x 365 = about 183 GB per year (A6)
             -> one database per region; archive old orders later
 hot item  : a row lock held about 5 ms allows 1,000 / 5 = 200 orders/s on one item
             -> above total peak, so plain row updates are enough
 one region: 0.9999 x 0.999999 (two API copies) x 0.9995 = about 99.94% (A5)
             -> supports 99.9% (about 43 min per month), not 99.999%
 p95 room  : p95 allows 5% slow requests; cross-ocean traffic uses 2% (A4)
             -> strict cross-region access is affordable only while it stays rare
```

Latency budget for accepting an order. These are targets to load test, not measurements:

```text
 load balancer 2 ms + API 5 ms + SQL 10 ms + commit to a second zone 5 ms = 22 ms
 -> 28 ms of slack under the 50 ms limit
```

## 3. ARCHITECTURE

```text
          US customers                                       European customers
               │ 1 HTTPS                                             │ 1 HTTPS
               ▼                                                     ▼
 ┌───────────────────────────┐                         ┌───────────────────────────┐
 │ US load balancer          │                         │ EU load balancer          │
 └─────────────┬─────────────┘                         └─────────────┬─────────────┘
               ▼                                                     ▼
 ┌───────────────────────────┐  4 other region's order ┌───────────────────────────┐
 │ Checkout app, 2+ zones    │◀───────────────────────▶│ Checkout app, 2+ zones    │
 │ API + worker, one codebase│  5 stock transfers      │ API + worker, one codebase│
 └──────┬─────────────┬──────┘                         └──────┬─────────────┬──────┘
        │ 2 commit    │ 3 authorize (async)                   │ 2 commit    │ 3 authorize
        ▼             ▼                                       ▼             ▼
 ┌─────────────┐  Payment provider                     ┌─────────────┐  Payment provider
 │ PostgreSQL  │  (existing)                           │ PostgreSQL  │  (existing)
 │ zone A      │                                       │ zone A      │
 │  sync copy  │                                       │  sync copy  │
 │ zone B      │                                       │ zone B      │
 └─────────────┘                                       └─────────────┘
```

Accepting an order in its home region never crosses the Atlantic. If the link between continents fails, both regions keep selling their own stock. Only arrows 4 and 5 stop.

## 4. DATA MODEL AND API

```text
 orders(id PK, request_hash, customer_id, total_minor, currency, state, created_at)
 order_lines(order_id, sku, qty, price_minor, PK(order_id, sku))
 stock(sku PK, available CHECK (available >= 0))           this region's share only
 stock_transfers(id PK, sku, qty, from_region, to_region, state)
 payments(order_id PK, provider_ref UNIQUE, state)
 outbox(id PK, kind, order_id, run_after, attempts, done_at)
```

The server issues the checkout id, prefixed with its home region (`eu-...`). It serves as the order's primary key, the idempotency key, and the routing key.

```text
 POST /checkouts               -> 201 {id}
 POST /checkouts/{id}/confirm  -> 202 {state: PAYMENT_PENDING}
                                  409 sold out | 422 same id, different contents
 GET  /orders/{id}             -> 200 {state}      always read from the home primary
```

Consistency per operation:

```text
 Operation                      Guarantee                       Latency
 confirm an order               linearizable, home region       p95 < 50 ms
 read an order, home region     linearizable, primary only      p95 < 50 ms
 read an order, other region    linearizable, forwarded home    above 56 ms, always
 view the other region's stock  stale, never used to sell       not on the order path
```

## 5. REQUEST FLOWS

```text
 Customer          API (home)         PostgreSQL          Worker          Provider
    │── confirm ──────▶│                   │                 │                │
    │                  │── one txn: ──────▶│                 │                │
    │                  │   order, stock,   │                 │                │
    │                  │   outbox row      │                 │                │
    │                  │◀╌ committed in ╌╌╌│                 │                │
    │                  │   two zones       │                 │                │
    │◀╌ 202 pending ╌╌╌│                   │                 │                │
    │                  │                   │◀─ claim job ────│                │
    │                  │                   │                 │── authorize ──▶│
    │                  │                   │                 │   key=order id │
    │                  │                   │                 │◀╌ result ╌╌╌╌╌╌│
    │                  │                   │◀─ save state ───│                │
    │── GET order ────▶│── read primary ──▶│                 │                │
    │◀╌ CONFIRMED ╌╌╌╌╌│                   │                 │                │
```

Order states:

```text
 PAYMENT_PENDING ── authorized ──────────────▶ CONFIRMED ── capture on shipping ──▶ CAPTURED
 PAYMENT_PENDING ── bank asks for a check ───▶ NEEDS_CUSTOMER
 PAYMENT_PENDING ── declined ────────────────▶ CANCELLED, stock returned
 NEEDS_CUSTOMER  ── customer passes check ───▶ PAYMENT_PENDING
 NEEDS_CUSTOMER  ── abandoned (E3) ──────────▶ CANCELLED, stock returned
```

The bank check (3-D Secure) is common in Europe, so NEEDS_CUSTOMER is a normal path there. After the 202, show "Order received, confirming payment", not "Payment successful".

## 6. DECISIONS

```text
D1  Which constraint relaxes first
    Context   : N3, N4, N6 and one operator cannot all hold (section 2, conflict 3)
    Options   : (a) keep 99.999%, fund a 24x7 team and more regions
                (b) keep the one-person budget, commit to 99.9%
                (c) keep 99.999%, let regions accept conflicting writes
    Chosen    : (b)
    Because   : 99.999% allows 26 s a month and A5 gives about 99.94% per region; (a) needs at
                least 4.2 people; (c) breaks F1 and F2, so it trades downtime for wrong orders
    Gave up   : up to about 43 min of checkout downtime per region per month
    Revisit if: yearly revenue lost to downtime exceeds the yearly cost of (a) -> fund (a)

D2  Where data lives
    Context   : N1 and N2 conflict across an ocean
    Options   : (a) one global database, commits wait for both continents
                (b) each order has one home region  (c) both regions write, merge later
    Chosen    : (b)
    Because   : (a) costs at least 56 ms per commit; (c) allows double orders (F1); (b) keeps
                every order strict and at least 98% of requests local (A4)
    Gave up   : fast access to an order from the other continent
    Revisit if: cross-region requests exceed 4% in either region -> re-home those customers

D3  Stock shared by two continents
    Context   : F2 must hold without a cross-ocean check
    Options   : (a) one global stock row  (b) split stock into regional shares, move it async
    Chosen    : (b)
    Because   : (a) adds at least 56 ms for one continent; in (b) each unit is in one place, so
                two regions can never sell the same unit
    Gave up   : a region can show "sold out" while the other still has units
    Revisit if: over 1% of sold-out replies occur while the other region has stock -> make the
                transfer synchronous for low-stock items and accept slow replies

D4  Payment timing
    Context   : F3 depends on an external provider; N2 allows 50 ms
    Options   : (a) authorize inside the request  (b) accept, then authorize via an outbox table
    Chosen    : (b)
    Because   : provider time is outside our control and cannot fit the 28 ms of slack; an outbox
                table in PostgreSQL adds no service (N5)
    Gave up   : some accepted orders are later declined and cancelled
    Revisit if: post-acceptance declines exceed 5% of orders -> authorize first, exclude from N2

D5  Losing a whole region
    Context   : N3 and N4 when a region is down
    Options   : (a) promote an async copy elsewhere  (b) wait for the region to recover
                (c) wait, but let an operator send new checkouts to the other region
    Chosen    : (c)
    Because   : (a) can lose the last seconds of orders (N4); new checkouts have no earlier state,
                so moving them is safe for F1
    Gave up   : existing orders in the failed region are unreachable until it returns
    Revisit if: one region outage uses more than 43 min -> price a second region per continent
```

## 7. FAILURE MODES

Single point of failure pass:

```text
Component         Copies   Zones  Failover          Tested           SPOF?  Fix or accepted risk
DNS               managed  global provider          n/a              no
Load balancer     managed  2+     provider          n/a              no
Checkout app      2+       2+     health checks     kill test        no
PostgreSQL        1+1      2      sync promotion    failover drill   no     short write pause
Payment provider  1        -      outbox holds work outage test      yes    orders wait as pending
Region            1        -      D5 manual switch  switch drill     yes    accepted under N3
Operator          1        -      none              -                yes    accepted; runbooks
```

```text
 # Failure                         Effect                       Response
 1 Reply lost after commit         customer retries             same id returns the same order
 2 Provider times out              unknown whether it charged   retry with the same key, then
                                                                query; never assume failure
 3 Bank approves after cancelling  money held, no order         void the authorization, alert
 4 Primary database fails          writes pause                 promote sync copy; clients retry
 5 Sync copy is lost               either writes stop or N4 is  find out which your vendor does;
                                   silently broken              alert at once, rebuild the copy
 6 Region down, order unconfirmed  customer may order twice     never send that id elsewhere; say
                                                                "checking your order", reconcile
 7 Atlantic link down              stock transfers stop         sell local share; resume later
 8 Bad deploy                      both regions could break     one region at a time, auto rollback
```

Edge cases:
- E1: two orders with the same items in a different sequence can deadlock, so lock items in SKU order.
- E2: a stock transfer delivered twice must add stock once. The transfer id is unique at the receiver.
- E3: cancel an unpaid order only after the provider confirms there is no live authorization.

## 8. SECURITY AND ABUSE

```text
 Threat                        Control
 Card data exposure            provider's hosted fields and tokens; never store card numbers
 Reading someone else's order  check order ownership on every request, in the home region
 Price tampering               recompute prices and totals on the server
 Forged payment webhooks       verify signature; unique provider event reference
 Stock hoarding, card testing  limits per account and IP; expire unpaid holds
 Operator error                separate admin role, audit log, backups the operator cannot delete
```

European customer data may be stored in the US during a D5 switch. Get legal approval before enabling it.

## 9. DEPLOYMENT AND CLOUD MAPPING

Keep your current hosting model. Run the same modular monolith in one US and one European region.

```text
 Role            AWS                  Azure                       Google Cloud
 Load balancer   ALB                  Application Gateway         Cloud Load Balancing
 Checkout app    ECS Fargate          Container Apps              Cloud Run
 PostgreSQL      RDS Multi-AZ         Database for PostgreSQL,    Cloud SQL, high availability
                                      zone-redundant
```

These are equivalents, not additions; use what you already run. Verify against vendor docs: the SLA per service, whether commits wait for the second zone, and what happens when that copy is missing.

```text
Data class     Store        Protection                        RPO                     Tested
Orders, stock  PostgreSQL   sync copy in a second zone        0 for server/zone loss  failover drill
Same           PostgreSQL   point-in-time backup, and a copy  backup lag, not 0       restore drill
                            in a separate account
Payments       provider     nightly reconciliation            provider's record       mismatch test
```

The sync copy also replicates a mistaken DELETE at once; only the backups protect against that.

Cost drivers: if Europe is a new region, a second database pair, app instances, a load balancer, and cross-region traffic. It adds no service, but it is not free.

## 10. OPERATIONS

```text
 SLIs   : confirm success rate and latency at each load balancer, reported per region
 SLOs   : 99.9% success per month (N3); p95 < 50 ms (N2)
 Page   : fast error-budget burn; sync copy missing; payment jobs older than 5 min
 Daily  : stock sold + held + available + in transit equals stock received; provider reconciliation
 Deploy : one region, watch, then the other; automatic rollback; expand-then-contract migrations
 Runbook: database failover, provider outage, region switch, stock mismatch
```

What to do, in order:

1. **Get D1 signed off.** Whoever owns the targets approves the "commits to" column in section 1.
2. **Measure today's numbers:** p95 per region, downtime over the last year, and cross-region share.
3. **Fix correctness in the current region:** checkout ids, conditional stock updates, outbox payments. This is worth doing whichever option you choose. Rollback: feature flag to the old path.
4. **Prove durability:** kill the primary under load and check that every acknowledged order survives.
5. **Open the second region** with a small stock share and a small percentage of its customers. Rollback: route new checkouts back; existing orders stay in their home region.
6. **Raise traffic** only while both SLOs hold and the daily stock check balances.

## 11. CODE SKELETON

Python, framework-neutral; adapt it to your stack.

```python
def confirm(checkout_id, cart, db):                     # runs in the home region (D2)
    if home_of(checkout_id) != REGION:
        return forward_home(checkout_id, cart)          # slow path, never handled locally
    with db.transaction() as tx:                        # SoldOut rolls everything back -> 409
        created = tx.execute(
            """INSERT INTO orders (id, request_hash, customer_id, total_minor, currency, state)
               VALUES (%s, %s, %s, %s, %s, 'PAYMENT_PENDING')
               ON CONFLICT (id) DO NOTHING""",
            (checkout_id, cart.hash, cart.customer_id,
             cart.total_minor, cart.currency)).rowcount
        if not created:                                 # a retry (F1); 422 if the hash differs
            return existing_order(tx, checkout_id, cart.hash)
        for line in sorted(cart.lines, key=lambda x: x.sku):    # fixed lock order (E1)
            taken = tx.execute(
                """UPDATE stock SET available = available - %s
                   WHERE sku = %s AND available >= %s""",
                (line.qty, line.sku, line.qty)).rowcount
            if not taken:
                raise SoldOut(line.sku)                 # never below zero (F2, D3)
            insert_line(tx, checkout_id, line)
        enqueue(tx, "authorize", checkout_id)           # outbox, same transaction (D4)
    return accepted(checkout_id)                        # only after a two-zone commit (N4)


def authorize(job, db, provider):                       # worker; may run more than once
    # Called outside any transaction, so a slow provider never holds a database lock.
    result = provider.authorize(job.order_id, idempotency_key=job.order_id)
    if result.unknown:
        return retry_later(job)                         # then query the provider
    with db.transaction() as tx:
        moved = move_state(tx, job.order_id, "PAYMENT_PENDING", result.next_state)
        if moved and result.declined:
            return_stock(tx, job.order_id)
        if not moved and result.approved and is_cancelled(tx, job.order_id):
            enqueue(tx, "void", job.order_id)           # late approval
        finish(tx, job)
```

## 12. EVOLUTION

- **At 10x load** (about 120 orders/s) this shape still fits. Watch lock waits on popular items first.
- **To pursue the original targets later**, fund three sites per continent close enough to commit within the 28 ms slack, a 24x7 team, and automated failover that is drilled often. That could cover region loss and approach 99.999% for accepting orders. It would still not put a shared cross-ocean record, or the payment call, under 50 ms.

Open questions, with the default used:
1. **Which platform and database do you run today, and in which regions?** Default: PostgreSQL (A2, A3).
2. **Does the budget limit cover infrastructure spend, or only staffing?** Default: only staffing. If it covers both and you have one region, step 5 is off the table and Europe cannot get 50 ms.
3. **Who set 99.999%, and is it in a contract?** Default: an internal goal that can change.

Checks: the skill's calculator and lint scripts needed approval and did not run, so I did the arithmetic by hand. Nothing here has been load tested.
