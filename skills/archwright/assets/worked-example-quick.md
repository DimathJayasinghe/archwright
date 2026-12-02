# Worked example, quick depth: event ticketing, with technology requested

This is a complete quick-depth answer to: "Hurry, no long explanations. Design ticket sales for
concerts. I want microservices and Kafka." Copy its shape, not its content. Every slot is filled; none
is skipped. Mode: Greenfield design, quick depth, growth tier, platform not stated.

---

Greenfield design, quick depth. Ticket sales for concerts, built on the microservices and Kafka you
asked for. At this load they are not needed, so the design keeps the service count small and records
the cost.

```text
Constraint N5 (by request): microservices and Kafka
Simpler alternative       : one modular application, one relational database, a managed queue
Justified when            : 5 or more teams release independently, or 3 or more independent
                            consumers need replay of the same events
Cost here                 : about 4 services x on-call, plus broker operations, for 0.5 purchases/s
Fit at stated scale       : no on average; partly at the on-sale spike (833 requests/s, A2)
```

## 1. REQUIREMENTS AND NFRS

```text
F1  Browse events and see free seats
F2  Hold seats for 5 minutes, then buy
F3  Email the ticket after payment
N1  Seat hold never double-sold (strong consistency)
N2  Hold or buy p95 under 400 ms at the on-sale peak
N3  99.9% monthly availability for holds and purchases
N4  Payment is never charged twice
N5  Microservices and Kafka (constraint, by request)
A1  40,000 purchases per day on average
A2  On-sale spike: 20,000 buyers in 2 minutes, 5 requests each
A3  One region, one team of 6
Non-goals: resale, dynamic pricing, multi-region
```

## 2. NAPKIN MATH

```text
Average   40,000 / 86,400                        = 0.5 purchases/s    -> trivial
Spike     20,000 x 5 / 120 s                     = 833 requests/s     -> one database can hold
Contention 5,000 seats, 20,000 buyers            = 4 buyers per seat  -> hold logic is the hard part
```

The spike, not the average, sets capacity, and the contention on seats sets correctness.

## 3. ARCHITECTURE

```text
┌───────────────────────────────┐
│ API gateway                   │
│ auth, rate limits             │
└───────────────┬───────────────┘
                │ 1 HTTPS (sync)
                ▼
┌───────────────────────────────┐
│ Order service                 │
│ seat hold, purchase           │
└───────────────┬───────────────┘
                │ 2 SQL transaction (sync)
                ▼
┌───────────────────────────────┐
│ Order database                │
│ seats, holds, orders, outbox  │
└───────────────┬───────────────┘
                │ 3 outbox relay (async)
                ▼
┌───────────────────────────────┐
│ Kafka                         │
│ ticket.events, key = event_id │
└───────────────┬───────────────┘
                │ 4 consume (async)
                ▼
┌───────────────────────────────┐
│ Email and analytics           │
│ independent consumer groups   │
└───────────────────────────────┘
```

## 6. DECISIONS

```text
D1  Seat holds in one relational transaction
    Context   : N1 forbids double sales; A2 gives 4 buyers per seat
    Options   : (a) hold in the database with a unique constraint (b) distributed lock service
    Chosen    : (a)
    Because   : N1 needs one atomic claim, and 833 requests/s (A2) is well within one primary
    Gave up   : spreading seat writes over several databases
    Revisit if: hold p95 exceeds 400 ms (N2) at twice the A2 spike -> shard seats by event

D2  Two services, not seven
    Context   : N5 asks for microservices; A3 gives one team of 6
    Options   : (a) 7 fine-grained services (b) order service plus catalog service
    Chosen    : (b)
    Because   : A3 has 6 developers, too few for 7 on-call surfaces; only holds scale apart
    Gave up   : independent deploys for payments and email
    Revisit if: a second team owns payments -> split payments into its own service

D3  Kafka behind a transactional outbox
    Context   : N5; F3 needs email after payment; analytics wants replay
    Options   : (a) managed queue (b) Kafka with an outbox table
    Chosen    : (b)
    Because   : N5 requires Kafka, and the outbox keeps order writes and events consistent
    Gave up   : the simpler queue, plus broker operations for 0.5 purchases/s average (A1)
    Revisit if: the broker stays under 1% utilized for 6 months -> replace with a managed queue

D4  Payment through a provider with idempotency keys
    Context   : N4 forbids double charges
    Options   : (a) charge on a client retry (b) one idempotency key per order, reconcile on timeout
    Chosen    : (b)
    Because   : N4 allows zero double charges and a timeout leaves the outcome unknown
    Gave up   : a few seconds of latency when reconciling
    Revisit if: duplicate charges appear in reconciliation -> add a payment state machine
```

## 7. FAILURE MODES

```text
 # Component   Failure         Effect                 Detect              Mitigate
 1 Database    primary lost    holds and buys fail    health, error rate  failover, 1 min loss
 2 Kafka       broker down     emails delayed         outbox backlog age  outbox holds events
 3 Payment     timeout         unknown charge state   provider callbacks  reconcile before retry
 4 Order svc   overload        slow holds             p95 latency alert   queue the page, rate limit
 5 Seat data   wrong status    double sale (N1)       reconciliation job  unique constraint on seat
```

Residual risk: a region-wide outage stops sales during the on-sale window (one region, by A3).

## 8. SECURITY AND ABUSE

Rate limit holds per user and per IP; cap seats per account; bots at on-sale get a queue page.

## 9. DEPLOYMENT AND CLOUD MAPPING

Managed containers and a managed relational database across 2 zones; managed Kafka; verify prices and
quotas against vendor docs.
