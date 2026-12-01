# Reference design: notification service

When to read this: the task is to design email, push, SMS, or in-app notifications, a webhook sender, or
any fan-out of events to users with preferences, retries, and deduplication.

## Requirements and assumptions

```text
F1  Producers publish an event; users receive it on their chosen channels
F2  Per-user preferences, quiet hours, and channel fallback
F3  Templates with localization
F4  Delivery status and history
N1  95% of high-priority notifications sent within 10 seconds of the event
N2  No duplicate sends on retries; at most one send per event, user, and channel
N3  Provider outage never loses notifications
A1  5 million users, 3 notifications per user per day, 20% pushed in a 10-minute burst
```

## Numbers

```text
Per day       5,000,000 x 3 = 15,000,000 notifications   -> 174/s average
Burst         20% x 15M / 600 s = 5,000/s                -> queue absorbs, workers scale on age
Provider      each channel provider has its own rate limit (verify against provider docs)
```

## Design

```text
Producer -> intake API (validate, auth, idempotency key) -> priority queues
  -> router (preferences, quiet hours, dedupe key) -> per-channel queue
  -> channel worker (template render, provider call, retry) -> status store
  -> provider callbacks -> status store
```

Separate queues by priority so a marketing burst cannot delay a security alert. The router resolves
preferences and builds a deduplication key (event id + user + channel) stored with a retention longer than
the longest retry. Channel workers respect each provider's rate limit with a token bucket and back off with
jitter on throttling.

## Decisions

```text
D1  Priority-separated queues
    Context   : alerts and bulk messages share infrastructure (A1, N1)
    Options   : (a) one queue  (b) queue per priority and channel
    Chosen    : (b)
    Because   : N1 needs alerts within 10 s while A1 bursts reach 5,000/s of low-priority traffic
    Gave up   : fewer queues to operate
    Revisit if: priority tiers exceed 4 or ordering across tiers matters -> reconsider

D2  Deduplicate on event, user, channel
    Context   : retries and provider timeouts cause repeats (N2)
    Options   : (a) rely on at-least-once and accept duplicates  (b) dedupe key in a store
    Chosen    : (b)
    Because   : N2; retries and provider timeouts make duplicates certain without a key
    Gave up   : one lookup per send
    Revisit if: the store becomes a hot path -> shard by user id

D3  Provider abstraction with fallback
    Context   : providers fail and throttle (N3)
    Options   : (a) single provider per channel  (b) two providers with failover
    Chosen    : (a) first, interface ready for (b)
    Because   : A1 volume does not yet justify a second contract; N3 is met by queues and retries
    Gave up   : automatic failover during a long provider outage
    Revisit if: provider outage exceeds the N1 budget twice in a quarter -> add a second provider
```

## Failure modes

| Failure | Effect | Detect | Mitigate |
| - | - | - | - |
| Provider down or throttling | Backlog grows | queue age, 429 from provider | retries with backoff, hold queue, alert |
| Unknown outcome (timeout) | Possible duplicate | callback gap | dedupe key; reconcile via callbacks |
| Bad template | Wrong content to many users | canary sends, error rate | staged rollout, kill switch |
| Preference lookup slow | Router stalls | router latency | cache preferences with short TTL |
| Poison event | Worker loops | retry count | dead-letter queue with alert |

## Security and abuse

Authenticate producers; rate limit per producer; never let user-supplied content choose the destination;
sign outgoing webhooks; honor unsubscribe instantly and legally required opt-outs; keep personal data out of
logs.

## Evolution

At 10x add partitioning by user id, regional workers, and a second provider per channel. Add digest
batching to cut volume and user annoyance.
