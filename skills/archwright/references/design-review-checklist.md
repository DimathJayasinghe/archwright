# Design review checklist

When to read this: before presenting any standard or deep design, production plan, or review. Run
every check that applies, fix what fails, and show the single-point-of-failure table in section 7.
The checks follow the nine topic areas of a common system design curriculum (for example the free
course at https://designed-to-scale.vercel.app/, checked 2026-12-22); the wording and rules here are
our own.

## Contents
1. Single point of failure pass (required)
2. Foundations
3. Scaling
4. Data and storage
5. Communication
6. Reliability
7. Architecture
8. Security
9. Shipping
10. Whole system

## 1. Single point of failure pass (required)

Walk the main request path and every background path from the user to the data and back. For each
component, ask: if this one thing stops, does the user-facing function stop? List people and
external services too, not only servers.

```text
Component        Copies  Zones  Failover            Tested       SPOF?  Fix or accepted risk
DNS              managed  global provider          n/a          no
Load balancer    managed  3     provider           n/a          no
API              3        3     health checks      kill test    no
PostgreSQL       1+1      2     standby promotion  drill (gate) no     RPO 0-5 s, RTO 1-2 min
Queue            managed  3     provider           n/a          no
Email provider   1        -     queue holds work   outage test  yes    accepted: reminders delay
Region           1        -     restore elsewhere  not tested   yes    accepted by N1 (99.9%)
Deploy pipeline  1        -     manual runbook     no           yes    document manual deploy
Only engineer    1        -     none               no           yes    runbook; second on-call
```

Rules:
- Every "yes" row is fixed with redundancy or written down as an accepted risk tied to an
  availability target or a cost reason. No silent single points.
- Redundancy that is never exercised does not count: name the test (instance kill, failover drill,
  restore drill) and put it in the readiness gates.
- Look for hidden single points: one database behind many services, a shared cache everything needs,
  one secrets store, one identity provider, one NAT gateway, one certificate, one cron host, one
  region of a third party, one person.
- Compute the path availability with `python3 scripts/napkin.py chain 99.99 99.95x2 99.95`
  (components in series multiply; `x2` means two redundant copies). Without Python, turn each part into
  1 - (1 - a)^copies and multiply the parts. If the result misses the target,
  the weakest single-copy component is the first fix.

## 2. Foundations

- The request path is written out hop by hop (client, DNS, edge, balancer, service, store) with a
  latency budget that adds up to the target.
- Every load and size number has its arithmetic shown; peak is stated, not only average.

## 3. Scaling

- Compute is stateless; sessions, files, and jobs live in shared stores.
- The first bottleneck at 10x is named, with the number where it appears.
- Caches have a stated hit rate, invalidation rule, time to live, and behavior on a cold start.
- Static and media content goes through a CDN when the audience is spread out.

## 4. Data and storage

- The data model comes from access patterns; each query has an index.
- Replication mode (synchronous or asynchronous) and the stale-read consequence are stated.
- Consistency is chosen per operation, not for the whole system.
- Transactions name their isolation level where it matters; concurrent updates use a lock, a
  conditional update, or a version check.
- IDs are generated without a central bottleneck when write volume needs it.
- Backups follow 3-2-1 with one immutable copy in a separate account; point-in-time recovery, RPO,
  and RTO are stated per data class in the data protection table, and one restore is planned as a
  test (`data-management.md`).
- Migrations are expand-and-contract; destructive ones have a restore point first.
- Files live in object storage with public access blocked and a cleanup job for orphans.

## 5. Communication

- Each edge is sync or async on purpose (communication map in `system-blueprint.md`).
- Every message has an idempotency key; every consumer tolerates duplicates and reordering.
- Real-time updates name the transport and what happens on reconnect.

## 6. Reliability

- No unaccepted single point of failure (section 1).
- Every remote call has a timeout under its caller's; retries only for idempotent calls, with
  backoff, jitter, and a cap, at one layer only.
- Circuit breakers or bulkheads protect against a slow dependency taking everything down.
- Rate limits exist per user or key, with 429 and a retry hint; overload sheds low-priority work first.
- Observability covers rate, errors, duration, and saturation; alerts fire on symptoms tied to SLOs.

## 7. Architecture

- The style matches team size and change rate; services are split only with a trigger.
- Multi-step business actions across services use a saga with compensations, not a distributed lock.
- An API gateway or service discovery appears only when there are several services to route to.
- Batch versus stream is chosen from the freshness requirement, with a number.

## 8. Security

- Authentication uses a standard protocol; authorization is checked on every object, server side.
- Data is encrypted in transit and at rest; secrets live in a secrets manager and rotate.
- Inputs are validated; uploads are checked for type and size; abuse paths have limits.

## 9. Shipping

- A test plan covers unit, contract, integration, load, and failure tests (`topic-testing.md`).
- Deploys are automated, gradual (rolling, canary, or blue-green), and reversible; schema changes are
  expand-and-contract.

## 10. Whole system

- Every requirement maps to a component, card, or decision, and every component maps back.
- High-level design (containers and flows) and low-level design (data model, endpoint cards) agree.
- Compare with the closest reference design in `references/designs/` and explain any difference.
