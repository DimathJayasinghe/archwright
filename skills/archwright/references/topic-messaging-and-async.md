# Messaging and asynchronous work

When to read this: a design has slow work, fan-out, background jobs, integration between services, event
streams, workflows across steps, or needs delivery guarantees, ordering, retries, or idempotency.

## Contents
1. When to go asynchronous
2. Queue, pub/sub, and log
3. Delivery guarantees
4. Idempotency
5. Ordering and partitioning
6. Failure handling
7. Outbox and sagas
8. Backpressure and overload

## 1. When to go asynchronous

Move work off the request path when it is slow, can fail independently, serves many consumers, or arrives
in bursts. Keep it synchronous when the user needs the result now and the call is fast. Asynchronous
designs trade immediacy and simplicity for decoupling and resilience; they add states the user can see
("pending"), duplicate handling, and monitoring.

## 2. Queue, pub/sub, and log

| Pattern | Semantics | Use for |
| - | - | - |
| Work queue | Each message goes to one worker; deleted when done | Background jobs, task distribution |
| Pub/sub topic | Each subscriber gets a copy | Notifications, fan-out of one event to many services |
| Log or stream | Ordered, retained, replayable per partition; consumers track offsets | Event streams, audit trails, rebuilding read models, high throughput |

Choose the simplest that fits: a managed queue is enough for most background work. A log (Kafka-style
systems) is licensed by replay, many independent consumers, ordered per-key processing, or very high
throughput. Document: Apache Kafka (https://kafka.apache.org/documentation/).

## 3. Delivery guarantees

- At most once: may lose messages. Rarely acceptable for business events.
- At least once: may duplicate. The practical default; requires idempotent consumers.
- Exactly once: only achievable within a bounded system (for example a stream processor with its own
  transactional sink). End to end across services, build "at least once plus idempotency".

## 4. Idempotency

An operation is idempotent if repeating it has the same effect as doing it once. Techniques: a client
supplied idempotency key stored with the result in the same transaction as the effect (replay returns the
stored result; the same key with a different payload is an error); natural keys with unique constraints;
upserts; version checks; deduplication tables with a retention window longer than the longest retry.
Reference: Stripe idempotency write-up (https://stripe.com/blog/idempotency).

## 5. Ordering and partitioning

Global ordering does not scale; require order only per key (per order, per user, per account). Partition by
that key so one consumer handles it in sequence. Parallel consumers on one key break order; retries reorder
messages, so include a version or sequence number and ignore stale ones. Hot partitions (one key with huge
volume) cap throughput; split the key or change the partitioning.

## 6. Failure handling

- Retries with exponential backoff and jitter; a retry limit; then a dead-letter queue with an alert and
  a replay tool.
- Poison messages (always fail) must not block a partition: park them after N attempts.
- Visibility timeouts must exceed processing time; extend or heartbeat long jobs.
- Consumers must tolerate schema evolution: add fields compatibly; version event types; keep old readers
  working during rollout.
- Monitor queue depth, oldest message age, consumer lag, dead-letter count, and processing time. Alert on
  age, not only depth.

## 7. Outbox and sagas

Dual writes (database then broker) can lose or duplicate events. Use the transactional outbox: write the
event row in the same transaction as the data change, and a relay publishes rows and marks them sent
(at least once). Pattern: https://microservices.io/patterns/data/transactional-outbox.html.

For a business action across services, use a saga: a sequence of local transactions, each with a
compensating action, driven by orchestration (a coordinator holds the state machine) or choreography
(services react to events). Orchestration is easier to reason about and monitor; choreography reduces the
central component but spreads logic. Every step and every compensation must be idempotent, and uncertain
outcomes (a timeout from a payment provider) need reconciliation against the provider's source of truth.
If one database transaction can do the job, keep it in one service instead.

## 8. Backpressure and overload

A queue turns a spike into delay, which is only good if delay is acceptable. Bound queues, set maximum
age, and drop or reject work you can no longer finish usefully. Scale consumers on lag or age. Rate limit
producers. Protect downstream systems with concurrency limits. See `topic-reliability.md` for load
shedding and retry budgets.
