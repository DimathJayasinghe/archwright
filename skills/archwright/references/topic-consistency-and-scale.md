# Consistency, distribution, and scaling patterns

When to read this: a design involves several replicas or regions, leader election, locks, unique ID
generation, feed fan-out, hot keys, real-time counters, or a choice between strong and eventual consistency.

## Contents
1. Consistency is chosen per operation
2. Consistency models in plain terms
3. CAP and PACELC without slogans
4. Consensus, leaders, and locks
5. Time, ordering, and IDs
6. Fan-out and feeds
7. Counters, ranking, and aggregates
8. Search and geo
9. Scaling checklist

## 1. Consistency is chosen per operation

Do not label a whole system "eventually consistent". For each operation state the needed guarantee:
money, inventory, seat holds, uniqueness, and permissions need strong guarantees; feeds, counts, search
results, and recommendations usually tolerate staleness. State the staleness bound as a number ("a new post
appears in followers' feeds within 5 seconds, p95"). Put the strong operations in a store that can provide
them and let the rest be relaxed.

## 2. Consistency models in plain terms

| Model | What a client can rely on |
| - | - |
| Linearizable | Each operation appears to take effect at one instant; reads see the latest write |
| Serializable | Transactions behave as if run one at a time (not necessarily in real-time order) |
| Snapshot isolation | Each transaction reads a consistent snapshot; write skew is possible |
| Read your writes | After you write, your later reads see it |
| Monotonic reads | You never see data go backward in time |
| Causal | If B was caused by A, everyone sees A before B |
| Eventual | If writes stop, replicas converge; no promise before that |

Reference map of models: https://jepsen.io/consistency/models. Name the guarantee you need and verify the
store you choose actually provides it under failure and under its default configuration.

## 3. CAP and PACELC without slogans

During a network partition a system must choose between consistency and availability for the affected
operations; that is all CAP says. The more common daily trade-off (PACELC) is latency versus consistency
even without partitions: waiting for more replicas costs time. Use it as a prompt: for each operation, what
happens during a partition, and what latency do we pay for the guarantee in normal operation?

## 4. Consensus, leaders, and locks

- Do not write a consensus protocol. Use a store or coordination service built on Raft or Paxos-family
  protocols for leader election, configuration, and small critical state (https://raft.github.io/).
  Majority quorums tolerate a minority of failures: 3 nodes tolerate 1, 5 tolerate 2.
- Quorum reads and writes: with N replicas, W write acks, R read acks, R + W > N makes read and write sets
  overlap; it is not a full guarantee of linearizability by itself.
- Distributed locks are hard: a lock holder can pause and lose its lease while still acting. Use fencing
  tokens (a monotonic number checked by the resource) or avoid locks with unique constraints, compare and
  set, and idempotent operations. Prefer "one writer per key" through partitioning.
- Leader election needs a lease with expiry and a way for the old leader to learn it lost.

## 5. Time, ordering, and IDs

Clocks drift and disagree; do not use wall-clock timestamps to order events across machines for
correctness. Use a single writer, a sequence from the database, version numbers, or logical clocks.

ID generation options:

| Option | Gives | Costs |
| - | - | - |
| Database auto-increment | Dense, ordered, simple | Single point; guessable; hard to shard |
| Random 128-bit (UUID v4) | No coordination, unguessable | Poor index locality; large |
| Time-ordered IDs (ULID, UUID v7, Snowflake-style) | Roughly sortable, no central call | Needs sane clocks; embeds time |
| Pre-allocated ranges per node | Short IDs, few central calls | Gaps; allocator is a dependency |
| Short random codes (for example base62) | Compact public IDs | Collisions grow with count: check with a unique constraint and retry |

Size the collision risk with the birthday bound: expect a collision after about the square root of the ID
space of random draws. Always enforce uniqueness in the database, whatever the generator.

## 6. Fan-out and feeds

Timeline systems choose between fan-out on write (precompute each follower's feed when someone posts;
fast reads, costly for accounts with huge audiences) and fan-out on read (merge sources at read time;
cheap writes, slow reads). A hybrid is common: precompute for normal accounts, merge in the few very large
accounts at read time. Store feed entries as ids, hydrate from the post store, keep a bounded list per
user, and treat the feed as a rebuildable cache. Deletions and blocks are checked at read time.

## 7. Counters, ranking, and aggregates

Exact counts at high rates contend on one row. Options: sharded counters summed on read, batched or
buffered increments, approximate structures (HyperLogLog for distinct counts, count-min sketch for
heavy hitters) when error is acceptable, or stream aggregation into a separate store. Leaderboards fit
sorted sets in memory with a durable event log behind them. Say the accepted error in the requirements.

## 8. Search and geo

Text search: an inverted index maintained from the source of truth through change events; expect seconds
of lag and rebuild tooling. Location queries: use a geospatial index or a cell-based scheme (geohash, S2,
H3-style cells) and query neighboring cells; moving objects write at high rates, so keep the latest
position in memory with expiry and persist samples asynchronously.

## 9. Scaling checklist

1. Which resource saturates first at 10x: CPU, memory, disk, network, connections, a single key, a lock?
2. Is the tier stateless? If not, what holds state, and how does it move?
3. Which operations need strong consistency, and where do they run?
4. What is the data growth per year, and what is the archival or deletion path?
5. What breaks first under a hot key or a thundering herd?
6. Which numbers would make us change the design (the revisit triggers in the decision blocks)?
