# Reference design: social feed

When to read this: the task involves a timeline or feed of posts from followed accounts, activity streams,
or any system where one write fans out to many readers.

## Requirements and assumptions

```text
F1  Publish a post; followers see it in their feed
F2  Read the feed, newest first, with pagination
F3  Follow and unfollow
N1  Feed read p95 under 200 ms
N2  New post visible to followers within 5 seconds, p95
N3  Deleted or blocked content disappears from feeds immediately
A1  10 million users, 2 million daily active, 5 feed reads and 0.5 posts per active user per day
A2  Median 200 followers; 0.1% of accounts have more than 1 million followers
```

## Numbers

```text
Feed reads    2,000,000 x 5 / 86,400 = 116/s average; peak about 600/s
Posts         2,000,000 x 0.5 / 86,400 = 12/s average
Fan-out       12 posts/s x 200 followers = 2,400 feed inserts/s average
Celebrity     1 post x 1,000,000 followers = 1,000,000 inserts: too many to write at publish
Feed storage  2,000,000 active users x 500 entries x 16 B = 16 GB   -> fits in memory-backed lists
```

## Design

```text
Publish -> post store (source of truth) -> fan-out queue -> workers insert post ids into followers'
feed lists (bounded, newest first)
Read    -> feed list (ids) -> hydrate from post store or cache -> filter deleted or blocked -> page
Large accounts: skip fan-out; at read time merge their recent posts into the reader's feed
```

## Decisions

```text
D1  Hybrid fan-out
    Context   : median 200 followers but a long tail of huge accounts (A2)
    Options   : (a) fan-out on write  (b) fan-out on read  (c) hybrid by follower count
    Chosen    : (c)
    Because   : A2: 1,000,000 inserts for one celebrity post; on-write is cheap at the median 200
    Gave up   : one simple code path; extra merge work on reads for followers of large accounts
    Revisit if: the large-account list grows past 1% of followed accounts -> raise the threshold

D2  Feed stores ids only
    Context   : feeds must reflect deletes at once (N3)
    Options   : (a) copy post content into each feed  (b) store ids, hydrate on read
    Chosen    : (b)
    Because   : N3 needs deletes to take effect at once; copies would need a fan-out delete
    Gave up   : one extra lookup per page (served from cache)
    Revisit if: hydration p95 pushes feed reads over 200 ms (N1) -> denormalize hot fields

D3  Feed is a rebuildable cache
    Context   : feeds are derived from posts and follows (N2)
    Options   : (a) feed as source of truth  (b) derived from posts and follows
    Chosen    : (b)
    Because   : loss of feed lists must not lose data; N2 is a freshness target, not durability
    Gave up   : rebuild cost after a cache loss
    Revisit if: rebuild time exceeds the availability target -> persist feeds
```

## Failure modes

| Failure | Effect | Detect | Mitigate |
| - | - | - | - |
| Fan-out queue backlog | Posts appear late (N2) | queue age | scale workers, prioritize small accounts |
| Feed store loss | Empty feeds | miss rate | rebuild lazily from posts and follows |
| Hot post (viral) | Hydration cache stampede | cache load | coalesce loads, local cache |
| Unfollow or block race | Stale items shown | audit checks | filter at read time (N3) |
| Slow merge for large accounts | Read latency | feed p95 | cap merged accounts, cache merged results |

## Evolution

Add ranking as a separate stage that scores candidate ids; keep chronological as the fallback. At 10x shard
feed lists by user id and run fan-out per region.
