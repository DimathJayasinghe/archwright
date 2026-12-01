# Reference design: API rate limiter

When to read this: the task is to design or add a rate limiter, quota system, or abuse throttle for an API
or service, or you want a compact model of how to reason from numbers to a decision. Numbers below are
labeled assumptions; replace them with the user's.

## Requirements and assumptions

```text
F1  Limit requests per key (user, API key, or IP) per route group
F2  Return 429 with a retry hint when a limit is exceeded
F3  Limits configurable per plan without a deploy
N1  Added latency p99 under 5 ms
N2  Limiter outage must not take the API down (fail-open) except on abuse-critical routes
N3  Limits accurate within about 10% across instances
A1  Gateway tier of 20 instances, 100,000 requests/s at peak
A2  2 million active keys per day
```

## Numbers

```text
Checks per second        100,000 (one per request)
State per key per limit  about 50 bytes (counter or bucket + timestamp) x 2 limits
Memory                   2,000,000 keys x 100 B = 200 MB   -> fits one in-memory store node
Store operations         100,000/s, each an atomic update   -> one node is near its comfort limit;
                                                              plan 3 shards by key hash
```

## Design

```text
Client -> gateway instance -> local pre-check (token bucket in process, small)
                           -> shared counter store (atomic update, shard by key)
                           -> allow or 429 + retry hint
```

Two layers: a small per-instance bucket absorbs bursts without a network call; the shared store enforces
the global limit with an atomic operation (increment with expiry, or a bucket stored as value plus
timestamp updated by a short script). Configuration is read from a cached config service with a short
refresh interval.

## Decisions

```text
D1  Token bucket per key
    Context   : F1, F3 need per-key limits with bursts; A2 gives 2M keys
    Options   : (a) fixed window  (b) sliding window log  (c) token bucket
    Chosen    : (c)
    Because   : allows short bursts, needs about 50 B per key (A2), no window-edge double burst
    Gave up   : exact per-second precision
    Revisit if: a customer contract requires exact windows -> sliding window counter

D2  Fail-open on limiter errors
    Context   : the limiter sits on every request path (N1, N2)
    Options   : (a) fail-open  (b) fail-closed
    Chosen    : (a) except login and payment routes
    Because   : N2: availability of the API outranks accuracy of limits for most routes
    Gave up   : protection during limiter outages
    Revisit if: abuse during an outage costs more than the outage would -> fail-closed per route

D3  Shared store sharded by key hash
    Context   : A1 gives 100,000 checks/s against one shared state
    Options   : (a) one node  (b) 3 shards  (c) per-instance limits only
    Chosen    : (b)
    Because   : 100,000 ops/s (A1) is too close to one node's limit; per-instance limits drift (N3)
    Gave up   : simple operations; cross-shard queries (not needed)
    Revisit if: p99 limiter latency exceeds 5 ms (N1) -> add shards or widen local buckets
```

## Failure modes

| Failure | Effect | Detect | Mitigate |
| - | - | - | - |
| Store shard down | Limits unenforced for its keys | store health, error rate | fail-open, local limits as backstop, replica |
| Store slow | Added latency on every request | limiter p99 | 5 ms deadline, then fail-open |
| Hot key (one client floods) | One shard saturated | per-shard ops/s | local pre-check, block at the edge |
| Clock skew between instances | Wrong refill | drift metric | use store time, not instance time |
| Config error (limit 0) | All traffic rejected | 429 rate alert | staged rollout, validation, instant rollback |

## Evolution

At 10x traffic add shards and widen local buckets. For multi-region, enforce per-region limits with a
periodic global reconciliation; exact global limits cost a cross-region round trip per request.
For distributed abuse (many IPs), add reputation scoring and challenges before the limiter, not inside it.
