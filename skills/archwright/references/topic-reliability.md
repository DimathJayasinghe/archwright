# Reliability and resilience

When to read this: setting availability targets, designing for failure, writing the failure-mode table, or
choosing timeouts, retries, circuit breakers, rate limits, load shedding, failover, and disaster recovery.

## Contents
1. Targets first
2. Failure thinking
3. Timeouts and retries
4. Isolation patterns
5. Rate limiting
6. Overload and graceful degradation
7. Redundancy and failover
8. Disaster recovery
9. Verification

## 1. Targets first

Reliability is a business choice, not a maximum. Express targets as SLOs on user-visible indicators
(successful requests, latency under a threshold, data freshness) and derive the error budget. Use
`python3 scripts/napkin.py avail <target>` for the downtime allowed (without Python: (100 - target)%
of 43,200 minutes in a 30-day month). Each added nine costs
disproportionately more; say what the extra nine costs and whether the business needs it. Serial
dependencies multiply availability: three components at 99.9% give about 99.7% together. References:
SRE book chapters on risk and service level objectives (https://sre.google/sre-book/embracing-risk/,
https://sre.google/sre-book/service-level-objectives/).

## 2. Failure thinking

For every component and every external dependency ask four questions and write the answers in the failure
table: What if it is down? Slow? Wrong (corrupt or stale data)? Overloaded? Slow and wrong are the
dangerous ones: they do not trip simple health checks. Include human failures (bad deploy, bad config,
expired certificate, deleted data) and capacity failures (quota, disk full, connection pool exhausted).

## 3. Timeouts and retries

- Every network call has a timeout, shorter than the caller's own deadline. Pass the remaining deadline
  downstream.
- Retry only idempotent operations, only on transient errors, with exponential backoff and jitter, a small
  attempt limit, and a retry budget (for example at most 10% extra traffic). Retrying at every layer
  multiplies load: retry at one layer.
- Without these rules, retries turn a brownout into an outage (cascading failure). References:
  Amazon Builders' Library on timeouts, retries, and jitter
  (https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/); SRE book on
  cascading failures (https://sre.google/sre-book/addressing-cascading-failures/).
- Tail latency: parallel fan-out is as slow as its slowest part. Use deadlines, hedged requests for
  idempotent reads, and fewer sequential calls (https://research.google/pubs/the-tail-at-scale/).

## 4. Isolation patterns

- Circuit breaker: stop calling a failing dependency for a cool-down, then probe. Pair with a fallback
  (cached value, default, queued work, clear error). Pattern: https://www.martinfowler.com/bliki/CircuitBreaker.html.
- Bulkhead: separate pools (threads, connections, queues, even instances) per dependency or tenant so one
  failure cannot exhaust everything.
- Queue-based load leveling: absorb bursts in a queue and process at a steady rate.
- Cell-based isolation: independent full stacks per slice of users to cap blast radius.
- Feature flags and kill switches: disable a risky feature without a deploy.

## 5. Rate limiting

Purposes: protect the service, share capacity fairly, limit abuse and cost. Choose the key (user, API key,
IP, tenant, route), the algorithm, and where it runs.

| Algorithm | Behavior | Note |
| - | - | - |
| Token bucket | Allows bursts up to bucket size, steady refill rate | Common default |
| Leaky bucket | Smooths output to a constant rate | Good for protecting a downstream |
| Fixed window counter | Simple count per window | Allows double bursts at window edges |
| Sliding window | Smoother than fixed | More state or approximation |

Distributed limits need shared state (an in-memory store with atomic operations) or per-node limits that
sum to the total; accept approximate enforcement. Return a clear 429 with a retry hint. Decide fail-open or
fail-closed when the limiter store is down (fail-open for availability, fail-closed for abuse-critical
endpoints). Apply limits at the edge and again per tenant inside.

## 6. Overload and graceful degradation

Under overload, serve fewer users well instead of everyone badly. Shed low-priority work first, reject early
and cheaply (before expensive work), cap concurrency and queue length, and prefer a degraded response
(stale cache, reduced features, read-only mode) to errors. Autoscaling is slow and bounded by quotas: it
does not replace shedding. Reference: SRE book on handling overload
(https://sre.google/sre-book/handling-overload/).

## 7. Redundancy and failover

- Stateless tiers: at least two instances in at least two zones; health checks; connection draining.
- Stateful tiers: replicas across zones; know whether failover is automatic, how long it takes, and what
  data can be lost (replication lag).
- Avoid single points of failure in the control path: DNS, the load balancer, the identity provider, the
  deployment pipeline, a single configuration store.
- Static stability: the system keeps serving with its last known good configuration if the control plane is
  unavailable; recovery does not depend on creating new resources during an outage.
- Failover that was never tested does not work. Practice it.

## 8. Disaster recovery

| Strategy | RPO and RTO | Cost |
| - | - | - |
| Backup and restore | Hours or more | Lowest |
| Pilot light (minimal copy running) | Tens of minutes to hours | Low |
| Warm standby (scaled-down full copy) | Minutes | Medium |
| Active-active multi-region | Near zero | Highest; needs conflict handling and data partition design |

Pick from the stated RPO and RTO, not from instinct. Multi-zone covers most availability needs;
multi-region needs a requirement (regulatory, regional-failure tolerance, global latency).

## 9. Verification

Load test to twice the assumed peak, and to the point of failure once, to learn the first bottleneck. Run
failure drills (kill an instance, a zone, a dependency; restore from backup). Chaos experiments follow a
hypothesis about steady state (https://principlesofchaos.org/). Record each drill result and fix the gaps.
