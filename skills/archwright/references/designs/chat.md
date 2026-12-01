# Reference design: team chat

When to read this: the task involves chat, direct messages, channels, presence, read receipts, or any
real-time messaging with history and file sharing. Numbers are labeled assumptions; replace them.

## Requirements and assumptions

```text
F1  Send and receive messages in channels and direct messages
F2  Durable ordered history per conversation, with pagination
F3  Read position per user per conversation
F4  File attachments
N1  Delivery to online recipients within 500 ms p95
N2  No lost messages after the server acknowledges a send
N3  Messages in one conversation appear in one order for everyone
A1  50,000 daily users, 40 messages per user per day, peak 10x average
A2  Typical channel 50 members; largest 5,000
A3  20% of users online at once at peak
```

## Numbers

```text
Messages/day  50,000 x 40 = 2,000,000        -> 23/s average, about 230/s peak
Deliveries    230/s x 50 members avg          -> about 11,500/s; a 5,000-member room is 100x that
Connections   50,000 x 20% = 10,000 open sockets at peak -> a few gateway nodes
Storage       2,000,000 x 1 KB = 2 GB/day     -> about 0.7 TB/year before indexes and replication
```

## Design

```text
Client <-> gateway (WebSocket, auth, heartbeats)
gateway -> message service -> database (insert with per-conversation sequence number)
message service -> pub/sub (conversation channel) -> gateways that hold subscribers -> clients
offline recipients: unread cursor + push notification; on reconnect, fetch after the last seq
files: client uploads through signed URL to object storage; message holds a reference
```

Order comes from a per-conversation sequence assigned inside the insert transaction. Clients detect gaps
in sequence numbers and fetch the missing range. The live fan-out is best effort; the database is the
source of truth and recovery path.

## Decisions

```text
D1  One relational database with a per-conversation sequence
    Context   : N3 needs one order per conversation; A1 gives about 230 writes/s at peak
    Options   : (a) relational with sequence  (b) wide-column store with timestamps
    Chosen    : (a)
    Because   : 230 writes/s (A1) is far below one primary's limit; sequences give exact order (N3)
    Gave up   : unbounded write scaling; a hot conversation serializes on its sequence
    Revisit if: p95 sequence wait exceeds 50 ms or writes pass 5,000/s -> partition by conversation

D2  Live delivery through pub/sub, history from the database
    Context   : N1 wants fast delivery; N2 wants durability
    Options   : (a) broker as the system of record  (b) database first, pub/sub for fast fan-out
    Chosen    : (b)
    Because   : the commit makes a message durable (N2); a lost live message is fixed by gap fetch
    Gave up   : broker-managed replay
    Revisit if: independent consumers multiply (search, analytics, bots) -> add a durable event log

D3  Read state as one cursor per user per conversation
    Context   : F3; per-message receipts would create A1 x message-count rows
    Options   : (a) a receipt row per message and user  (b) last-read sequence per conversation
    Chosen    : (b)
    Because   : 2,000,000 messages/day x 50 members = 100,000,000 receipt rows/day versus one update
    Gave up   : exact read time for each message
    Revisit if: audit demands per-message read times -> store receipt events for those channels only

D4  Large channels fan out by subscription, not by per-user inbox writes
    Context   : A2 has channels with 5,000 members
    Options   : (a) write to every member's inbox  (b) members subscribe; unread from cursors
    Chosen    : (b)
    Because   : 5,000 inbox writes per message versus one publish
    Gave up   : precomputed per-user unread lists
    Revisit if: unread counts become slow to compute -> maintain counters per user and conversation
```

## Failure modes

| Failure | Effect | Detect | Mitigate |
| - | - | - | - |
| Gateway node dies | Its sockets drop | connection count, reconnect rate | clients reconnect with backoff and fetch by sequence |
| Pub/sub loses a message | Recipient misses a live message | sequence gap on client | gap fetch from the database |
| Database primary lost | Sends fail | error rate | failover; clients queue and retry with idempotency keys |
| Duplicate send on retry | Double message | duplicate client ids | client message id with a unique constraint |
| Hot conversation | Slow sends in that room | per-conversation lock wait | batch inserts, rate limit per room |

## Security and abuse

Authorize every send and every history read against channel membership; check membership on subscribe, not
only on connect; limit message size and rate per user; scan or sandbox files; time-limited signed URLs;
audit admin access to private channels. End-to-end encryption changes the design (no server search or
moderation) and needs an explicit requirement.

## Evolution

Partition by conversation id; add presence as an expiring in-memory key with heartbeats; add search through
an index fed by events; move large-channel delivery to regional gateways.
