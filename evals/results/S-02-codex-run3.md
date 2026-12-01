<!-- scenario: S-02 | agent: codex | variant: skill | run: 3
     date: 2026-12-02 | exit: 0 | seconds: 162
     prompt: Design the backend for a team chat app with channels, direct messages, read receipts, and file sharing. About 50,000 daily users. -->

**Mode: Greenfield design · Standard depth · 50,000 daily users**

Use a modular backend with PostgreSQL, WebSockets, Redis pub/sub, and private object storage.  
Persist messages before acknowledging them; recover missed live events from message history.  
The main scaling risks are large-channel fan-out, reconnect storms, and file bandwidth.

**1. REQUIREMENTS AND NFRS**

Proposed requirements and defaults:

- **F1:** Workspaces with public/private channels, membership roles, and one-to-one DMs.
- **F2:** Durable messages, ordered within each conversation, with paginated history.
- **F3:** Read receipts synchronized across devices.
- **F4:** Private file sharing with authorization and malware scanning.
- **N1:** Target 99.9% monthly availability; p95 message acknowledgement below 300 ms and online delivery below 1 second within the deployment region.
- **N2:** Acknowledged messages survive application or single-zone failure. Regional disaster targets: RPO ≤5 minutes, RTO ≤1 hour, validated through restore drills.

Assumptions:

- **A1:** 50 messages/user/day; peak traffic is 10× daily average.
- **A2:** 10,000 simultaneous connections; average 20 online recipients/message.
- **A3:** 100 history requests/user/day; 1 KB/message including basic metadata.
- **A4:** 10,000 files/day averaging 5 MB; each downloaded three times.
- **A5:** One-year retention, one primary region, small engineering team, no required cloud.
- **A6:** Read receipts may lag by five seconds. New members can access channel history.

Voice/video, full-text search, cross-workspace DMs, and end-to-end encryption are outside this initial design. End-to-end encryption would materially change file scanning and content processing.

**2. NAPKIN MATH**

These are workload estimates, not measured infrastructure capacities.

```text
Item                  Calculation                           Design consequence
Messages              50,000 × 50 = 2.5M/day                 Durable indexed history
Message writes        2.5M / 86,400 = 29/s; peak 290/s       Start with one DB writer
History requests      50,000 × 100 / 86,400 × 10 = 579/s     Index and paginate
Live deliveries       290 × 20 = 5,800/s                    Scale connection processes
Message bandwidth     5,800 × 1 KB = 5.8 MB/s peak           Excludes protocol overhead
Receipt upper bound   10,000 / 5 seconds = 2,000 updates/s  Coalesce; update only on change
Raw message storage   2.5M × 1 KB × 365 = 913 GB/year       Plan retention early
DB planning allowance 913 GB × 2 for indexes/headroom       About 1.8 TB per DB copy
Primary + standby     1.8 TB × 2                            About 3.6 TB, before backups
File uploads          10,000 × 5 MB = 50 GB/day             Direct object-store uploads
File retention        50 GB × 365 = 18.3 TB/year            Lifecycle rules and quotas
File downloads        50 GB × 3 = 150 GB/day               About 4.5 TB/month egress
```

A day of raw messages is approximately 2.5 GB; with a 2× planning allowance, approximately 5 GB of recent rows/indexes may be hot. Total database memory needs depend on membership, receipts, indexes, and actual access patterns.

The database must be tested against **messages plus receipts plus history**, not just 290 message writes/second. A single 10,000-member channel also invalidates the average fan-out assumption.

**3. ARCHITECTURE**

Core entities are workspaces, conversations, memberships, messages, read cursors, and attachments. The dominant accesses are appending a message, retrieving a conversation range, checking membership, and advancing a user’s read cursor.

Use one codebase with independently scalable API, connection, and worker processes:

```text
┌──────────────────────────────────────┐
│ Web and mobile clients               │
└──────────────────────────────────────┘
  │ 1. HTTPS requests / WebSocket setup [sync]
  ▼
┌──────────────────────────────────────┐
│ Load balancer                        │
└──────────────────────────────────────┘
  │ 2. Route API and socket traffic [sync]
  ▼
┌──────────────────────────────────────┐
│ Backend: API + connection processes   │
└──────────────────────────────────────┘
  │ 3. Authorize, transact, read [sync]
  ▼
┌──────────────────────────────────────┐
│ PostgreSQL + transactional outbox     │
└──────────────────────────────────────┘
  │ 4. Claim committed events/jobs [async]
  ▼
┌──────────────────────────────────────┐
│ Workers: dispatch and file scanning   │
└──────────────────────────────────────┘

5. Workers → Redis pub/sub → connection processes [async events]
6. Connection processes → clients [async WebSocket events]
7. Clients ↔ private object storage [sync signed uploads/downloads]
8. Scan workers ↔ object storage [async job; synchronous object I/O]
```

PostgreSQL is authoritative. Redis accelerates live delivery; it does not hold the only copy of a message. Redis pub/sub has at-most-once delivery, so recovery must come from durable storage. [Redis documentation](https://redis.io/docs/latest/develop/pubsub/)

**4. DATA MODEL AND API**

```text
Entity                 Key / important fields
workspace              id, name
workspace_member       (workspace_id, user_id), role, status
conversation           (workspace_id, id), kind, visibility, last_seq
conversation_member    (workspace_id, conversation_id, user_id), role, joined_at
message                (workspace_id, conversation_id, seq), id, sender_id, body
                       client_message_id, payload_hash, created_at, deleted_at
read_cursor            (workspace_id, conversation_id, user_id), last_read_seq
attachment             (workspace_id, id), conversation_id, uploader_id,
                       object_key, object_version, size, checksum, status
message_attachment     (workspace_id, conversation_id, seq, attachment_id)
outbox                 event_id, conversation_id, type, payload, attempts,
                       available_at, lease_until, completed_at
```

Use composite foreign keys to prevent cross-workspace references. Add:

- Unique `(workspace_id, conversation_id, sender_id, client_message_id)` for retries.
- Unique canonical participant pair per workspace for one-to-one DMs.
- Membership index beginning with `(workspace_id, user_id)` for the conversation list.
- Message primary index for keyset pagination by conversation and sequence.

**Ordering:** increment `conversation.last_seq` inside the message transaction. This serializes sends within one conversation without requiring global ordering. PostgreSQL row locks provide the underlying serialization mechanism. [PostgreSQL locking documentation](https://www.postgresql.org/docs/current/explicit-locking.html)

**Read receipts:** store one cursor per user/conversation:

```text
last_read_seq = max(existing_last_read_seq, submitted_last_read_seq)
```

Validate that the submitted position exists and is visible to that user. Clients advance it only after rendering the relevant messages. Socket delivery alone never means “read.”

For message sequence `s`, a member has read it when their cursor is at least `s`. This avoids a receipt row for every message-recipient pair. Compute channel receipt details on demand; broadcast coalesced changes only to active viewers.

```text
POST /v1/workspaces/{w}/channels
POST /v1/workspaces/{w}/dms
PUT  /v1/conversations/{c}/members/{u}
POST /v1/conversations/{c}/messages       client_message_id, body, attachment_ids
GET  /v1/conversations/{c}/messages       before_seq or after_seq; limit ≤100
PUT  /v1/conversations/{c}/read           last_read_seq
POST /v1/conversations/{c}/uploads        filename, size, content_type
POST /v1/attachments/{id}/complete
GET  /v1/attachments/{id}/download
GET  /v1/conversations                   paginated summaries and latest sequence
WS   /v1/events
```

Writes, authorization, and read-your-writes use the primary. Socket events and receipt displays are eventually consistent. Return `409` for reused idempotency keys with different payloads, `429` for throttling, and retryable `503` for temporary unavailability.

**5. REQUEST FLOWS**

```text
Send:
Client → API [sync]: message + stable client_message_id
API → DB [sync transaction]:
  lock conversation; check current membership
  return existing message if this request already committed
  allocate sequence; insert message + attachment links + outbox event
DB → API → Client [sync]: committed message ID and sequence
Worker → Redis → Gateways → Recipients [async]: message event
```

Keep the transaction short. Membership changes use the same conversation lock so removal and sending have a defined order. Clients deduplicate by message ID and render by sequence, since workers may publish duplicates or out of order.

```text
History / reconnect:
Client → Gateway [sync]: authenticate and subscribe
Gateway → Client [sync]: subscription established; begin buffering live events
Client → API → DB [sync]: fetch messages after last locally stored sequence
Client [local]: merge history with buffered events; deduplicate
```

On reconnect, refresh the authorized conversation list and compare latest sequences. Also reconcile periodically while connected: otherwise a missed final pub/sub event might remain unnoticed until another message arrives. Bound buffering and disconnect slow consumers so they can resume from history.

```text
File sharing:
Client → API [sync]: authorize upload; create pending attachment
API → Client [sync]: restricted upload URL for a unique quarantine key
Client → Object store [sync]: upload bytes directly
Client → API [sync]: complete; enqueue scan transactionally
Worker → Object store [async job]: inspect exact object version and scan
Worker → DB [sync]: mark immutable scanned object ready or rejected
Client → API [sync]: send message referencing ready attachment
Recipient → API [sync]: authorize access; obtain short-lived download URL
```

Signed URLs can be reused until expiration, and uploading to an existing key can replace an object. Bind scanning and delivery to an immutable object version or copy the scanned bytes into a protected final key. [S3 signed URL documentation](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html)

**6. DECISIONS**

```text
D1  Application structure
    Context   : A5 assumes a small team; A1 gives 290 peak message writes/s.
    Options   : (a) modular monolith  (b) independently owned microservices
    Chosen    : (a), with separate API, gateway, and worker process pools
    Because   : F1-F4 share authorization and transactions at this load.
    Gave up   : independent service ownership and fully isolated releases
    Revisit if: measured deployment coupling blocks multiple teams -> extract boundaries

D2  Durable storage and ordering
    Context   : F2 needs durable ordered history; F1 needs consistent membership.
    Options   : (a) PostgreSQL transactions  (b) distributed wide-column storage
    Chosen    : (a), with a sequence counter per conversation
    Because   : 290 peak sends/s does not yet justify distributed data ownership.
    Gave up   : unlimited horizontal writes; hot conversations serialize
    Revisit if: p95 sequence-lock wait exceeds 50 ms -> investigate hot-key ownership

D3  Live delivery and recovery
    Context   : N1 needs fast delivery; N2 needs durable acknowledgement.
    Options   : (a) outbox + Redis pub/sub + history recovery  (b) durable event broker
    Chosen    : (a)
    Because   : A2 estimates 5,800 deliveries/s; F2 already supplies durable replay.
    Gave up   : broker-managed replay; clients must reconcile missed notifications
    Revisit if: recovery misses N1 or independent consumers multiply -> durable broker

D4  Read receipts
    Context   : F3 and A6 allow coalesced, monotonic progress.
    Options   : (a) receipt per message/user  (b) cursor per conversation/user
    Chosen    : (b)
    Because   : A1 × A2 could otherwise create 50M receipt relationships/day.
    Gave up   : exact historical read timestamps for every individual message
    Revisit if: audited per-message read timestamps become required -> receipt event log

D5  Files
    Context   : F4 and A4 imply 18.3 TB of retained files/year.
    Options   : (a) proxy bytes through backend  (b) direct private object storage
    Chosen    : (b), with quarantine and asynchronous scanning
    Because   : 150 GB/day of downloads should not consume API worker capacity.
    Gave up   : immediate availability before scanning; URLs remain usable until expiry
    Revisit if: immediate revocation is required -> authorize each download at a gateway
```

**7. FAILURE MODES**

```text
ID Component    Failure         Effect              Detect           Mitigation / residual risk
R1 Database     Down/failover   Sends unavailable   Errors, probes   HA standby; retry same key;
                                                                     brief outage remains
R2 Database     Slow/hot row    Send latency rises  Lock/pool waits  Short transactions, quotas;
                                                                     hot channel still serial
R3 Redis        Down/lost push Live events missed  Synthetic chat   History reconciliation;
                                                                     delivery target may slip
R4 Worker       Crash/replay   Lag or duplicates   Outbox age       Leases, retry, deduplication;
                                                                     eventual delivery
R5 Gateway/LB   Restart/slow   Socket disconnects  Reconnect rate   Drain, jitter, bounded queues;
                                                                     resync adds DB load
R6 File store   Unavailable    Upload/download fail Error rate      Retry, preserve pending state;
                                                                     sharing temporarily blocked
R7 Scanner      Slow/wrong     Backlog/unsafe file  Queue age, tests Quarantine, patched sandbox;
                                                                     false negatives remain
R8 Authorization Stale/wrong   Unauthorized access Denial/audit tests DB checks, tenant keys;
                                                                     issued URLs expire later
R9 Identity     Provider down New login blocked   Login probes     Cached valid signing keys;
                                                                     no new sessions
R10 Region      Total loss    Service unavailable DR exercises     Backup restore/failover;
                                                                     up to N2 data loss
```

**8. SECURITY AND ABUSE**

Authenticate with OIDC and short-lived sessions. Authorize every history request, send, receipt update, subscription, and download against workspace and conversation membership.

Gateways must revalidate membership before releasing message content; batch checks for fan-out. Membership invalidation accelerates disconnects but is not the sole security control. Fail closed when authorization cannot be established.

Use private buckets, TLS, encryption at rest, workload identities, and managed secrets. Set upload size limits, per-workspace storage quotas, per-user send limits, and connection limits. Scan files in isolated workers with resource and execution limits; serve attachments from a separate origin.

Do not log message bodies, credentials, or signed URLs. Audit membership and administrative changes. Apply retention to messages, objects, and backups, documenting the backup deletion delay.

**9. DEPLOYMENT AND CLOUD MAPPING**

Start with managed containers in one region across multiple zones, a managed PostgreSQL primary with synchronous HA standby, and managed Redis. Keep application, database, and worker traffic private behind the public load balancer.

Candidate service mapping; verify regional availability, HA behavior, WebSocket settings, quotas, and prices before provisioning:

```text
Role                  AWS                    Azure                     Google Cloud
Containers            ECS/Fargate            Container Apps            GKE Autopilot
Ingress               ALB                    Managed ingress           Cloud Load Balancing
PostgreSQL            RDS PostgreSQL         PostgreSQL Flexible       Cloud SQL PostgreSQL
Pub/sub               ElastiCache            Azure Managed Redis       Memorystore
Files                 S3                     Blob Storage              Cloud Storage
Secrets               Secrets Manager        Key Vault                 Secret Manager
```

Use infrastructure as code and separate production/staging identities and networks. Determine replica counts by load testing, including capacity after losing one zone.

Expect major cost drivers to be database storage/HA, file retention, file egress, and always-on connection capacity. Add a CDN only after file access patterns justify it.

**10. OPERATIONS**

Measure committed-send success and latency, commit-to-client delivery latency, history latency, receipt freshness, oldest outbox age, scanner backlog, DB lock waits, and reconnect rates.

Alert on user-visible SLO burn and sustained delivery backlog. Maintain runbooks for database failover, Redis outage, reconnect storms, blocked scans, and restoring backups.

Before launch, test:

- The combined estimated workload and a large hot channel.
- Lost acknowledgements, duplicate requests, and out-of-order events.
- Gateway restarts and reconnects from all 10,000 clients.
- Membership removal during sends and downloads.
- Database failover and regional restore against N2.

Use rolling deployments with connection draining, additive schema migrations, and rollback on SLO regression. Purge completed outbox records and expired content in bounded batches.

**11. CODE SKELETON**

Assuming TypeScript; this is an interface sketch, not a complete implementation.

```text
src/
  identity/        session verification
  conversations/  channels, DMs, membership
  messages/       send and history
  receipts/       monotonic read cursors
  attachments/    upload lifecycle and download authorization
  realtime/       subscriptions, fan-out, backpressure
  workers/        outbox dispatch and scanning
  storage/        transactional repositories
```

```typescript
type SendInput = {
  clientMessageId: string;
  body: string;
  attachmentIds: string[];
};

interface Transaction {
  lockConversation(workspace: string, conversation: string): Promise<void>;
  requireMember(workspace: string, conversation: string, user: string): Promise<void>;
  findExisting(user: string, key: string): Promise<Message | null>;
  requireReadyAttachments(ids: string[], user: string): Promise<void>;
  nextSequence(): Promise<bigint>;
  insertMessage(input: SendInput, user: string, seq: bigint): Promise<Message>;
  insertOutbox(event: { type: string; messageId: string }): Promise<void>;
}

interface Repository {
  transaction<T>(
    scope: { workspace: string; conversation: string },
    options: { timeoutMs: number },
    action: (tx: Transaction) => Promise<T>
  ): Promise<T>;
}

async function sendMessage(
  repo: Repository, workspace: string, conversation: string,
  user: string, input: SendInput
): Promise<Message> {
  // Boundary validates body size, session, rate limits, and canonical payload hash.
  return repo.transaction(
    { workspace, conversation },
    { timeoutMs: 2000 },
    async tx => {
      await tx.lockConversation(workspace, conversation); // D2
      await tx.requireMember(workspace, conversation, user);

      const existing = await tx.findExisting(user, input.clientMessageId);
      if (existing) return requireMatchingPayload(existing, input);

      await tx.requireReadyAttachments(input.attachmentIds, user);
      const seq = await tx.nextSequence();
      const message = await tx.insertMessage(input, user, seq);
      await tx.insertOutbox({ type: "message.created", messageId: message.id }); // D3
      return message;
    }
  ); // Respond only after commit.
}
```

The repository enforces the composite keys and unique retry constraint described above. Outbox workers claim leased batches, publish, then mark completion. Retry transient failures with bounded exponential backoff and jitter; quarantine poison events and alert. A crash after publishing can cause duplicates, so consumers deduplicate.

**12. EVOLUTION**

At 10× these assumptions, expect approximately **2,900 message writes/s, 58,000 live deliveries/s, 100,000 sockets, and 183 TB of retained files**.

Scale gateways and scan workers first. Tune indexes, connection pools, receipt batching, and retention before sharding. Introduce message partitioning when table maintenance requires it; add read replicas for history only with explicit handling of replication lag. Shard by workspace or conversation when a tuned database demonstrably cannot meet the targets.

Three details would most change this design:

1. Which cloud should host it? Default: cloud-neutral managed services.
2. What is the largest channel and expected burst rate? Default: 20 online recipients on average, with large-channel testing.
3. Are there residency, retention, or end-to-end encryption requirements? Default: one region, one-year retention, server-readable content.
