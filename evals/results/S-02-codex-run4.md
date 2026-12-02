<!-- scenario: S-02 | agent: codex | variant: skill | run: 4
     date: 2026-12-02 | exit: 0 | seconds: 135
     prompt: Design the backend for a team chat app with channels, direct messages, read receipts, and file sharing. About 50,000 daily users. -->

Mode: **Greenfield design · Standard depth**

Use a modular backend with PostgreSQL, WebSocket gateways, Redis pub/sub, and private object storage.
Commit messages before acknowledging them; recover missed live events from conversation history.
At 50,000 daily users, the main design pressures are channel fan-out, reconnects, and file traffic.

**1. REQUIREMENTS AND NFRS**

- **F1:** Team workspaces, public/private channels, and direct messages.
- **F2:** Durable messages, ordered within each conversation, with paginated history.
- **F3:** Read receipts synchronized across a user’s devices.
- **F4:** Private file sharing with membership-based access.
- **N1:** Proposed targets: 99.9% monthly availability; p95 send acknowledgment under 300 ms and online delivery under 500 ms within the home region.
- **N2:** No acknowledged-message loss during a single-zone failure.

Assumptions:

- **A1:** 50,000 DAU, 40 messages/user/day, peak traffic 10× average.
- **A2:** 10,000 concurrent connections; average 10 online recipients/message; largest channel 5,000 members.
- **A3:** Messages average 1 KB; retain history for one year.
- **A4:** 5% of messages attach a 2 MB file; each file downloaded twice on average.
- **A5:** One engineering team, one region, managed infrastructure, no existing stack preference.

Search, calls, federation, and end-to-end encryption are outside the initial scope.

**2. NAPKIN MATH**

```text
Quantity          Calculation                            Design implication
Messages          50,000 × 40 = 2M/day                    23/s average; 232/s peak
Live deliveries   232 × 10 = 2,320/s peak                 Scale gateways by fan-out
Large-room burst  1 message × 5,000 online recipients     Bound socket send buffers
Connections       50,000 × 20% = 10,000                   Test reconnect storms
Message storage   2M × 1 KB × 365 = 730 GB/year           Retention matters early
With overhead     730 GB × assumed 2 × 2 DB copies       ~2.9 TB, excluding backups
File ingestion    2M × 5% × 2 MB = 200 GB/day            Direct object-store uploads
File retention    200 GB × 365 = 73 TB/year              Files dominate storage
File downloads    200 GB × 2 = 400 GB/day                ~37 Mbps average egress
History reads     Assume 20 pages/user/day = 1M/day       ~116 requests/s at 10× peak
```

These are planning estimates, not measured capacity. Benchmark mixed sends, history reads, and receipt updates before selecting instance sizes.

**3. ARCHITECTURE**

The core entities are workspaces, conversations, memberships, messages, read positions, and attachments. Main access patterns are append-to-conversation, fetch-by-sequence, and advance-read-position.

```text
┌──────────────────────────────────────┐
│ Clients                              │
└───────────────────┬──────────────────┘
                    │ 1. HTTPS / WebSocket (sync setup)
                    ▼
┌──────────────────────────────────────┐
│ Load balancer                        │
└───────────────────┬──────────────────┘
                    │ 2. Requests (sync); events (async)
                    ▼
┌──────────────────────────────────────┐
│ Chat backend: API, gateways, workers │
└───────────────────┬──────────────────┘
                    │ 3. Message + sequence + outbox (sync)
                    ▼
┌──────────────────────────────────────┐
│ PostgreSQL + synchronous standby     │
└──────────────────────────────────────┘

Worker ──4. committed events (async)──▶ Redis pub/sub
Redis  ──5. subscribed events (async)─▶ Gateways ──6. push (async)──▶ Clients

Client ──7. signed upload/download (sync HTTP)──▶ Private object storage
Worker ──8. quarantine scan (async job)────────▶ Attachment status in PostgreSQL
```

Keep one codebase with modules for identity, conversations, messages, receipts, and files. Run API, gateway, and worker roles separately so their capacity can change independently.

**4. DATA MODEL AND API**

```text
Entity                 Key / important fields
workspace              id
workspace_member       (workspace_id, user_id), role
conversation           (workspace_id, id), kind, last_seq, canonical_dm_pair
conversation_member    (workspace_id, conversation_id, user_id), role, joined_seq
message                (workspace_id, conversation_id, seq), sender_id,
                       client_message_id, body, created_at
read_position          (workspace_id, conversation_id, user_id), last_read_seq
attachment             (workspace_id, id), conversation_id, object_key,
                       uploader_id, size, checksum, scan_status
message_attachment     (workspace_id, conversation_id, message_seq, attachment_id)
outbox                 event_id, conversation_id, event_type, payload, lease, sent_at
```

Use composite foreign keys to prevent cross-workspace references. Enforce a unique canonical user pair per workspace for one-to-one DMs.

Index messages by `(workspace_id, conversation_id, seq)`. Enforce uniqueness on `(workspace_id, conversation_id, sender_id, client_message_id)` for retry deduplication.

```text
POST /conversations                         Create channel or DM
POST /conversations/{id}/messages            Send with client_message_id
GET  /conversations/{id}/messages?before=    Older history
GET  /conversations/{id}/messages?after=     Catch up after reconnect
PUT  /conversations/{id}/read-position       Advance read cursor
GET  /conversations/{id}/read-positions      Paginated receipt state
POST /conversations/{id}/uploads            Issue restricted upload URL
POST /uploads/{id}/complete                 Verify object; enqueue scan
GET  /attachments/{id}/download             Authorize; issue short-lived URL
WS   /events                               Subscribe, message and receipt events
```

**Consistency:** message insertion, sequence allocation, and outbox insertion are one transaction. History reads use the primary initially. Read cursors advance monotonically with `GREATEST(existing, incoming)`; other devices observe updates eventually.

A message is “read” when its sequence is at or below the recipient’s cursor. Clients advance that cursor only after displaying the relevant messages, not merely receiving them. Validate submitted positions against accessible history. Exact per-message read timestamps are not retained.

**5. REQUEST FLOWS**

```text
Send
Client ──sync──▶ API: message + client_message_id
API    ──sync──▶ DB: lock conversation; authorize; check duplicate
API    ──sync──▶ DB: increment sequence; insert message + outbox; commit
API    ──sync──▶ Client: acknowledged message ID + sequence
Worker ─async─▶ Redis ─async─▶ Gateways ─async─▶ Recipients
```

Allocate the sequence by updating the conversation row inside the transaction. Membership changes use compatible locking so revocation and sends have a defined order. PostgreSQL row locks provide the serialization mechanism. [PostgreSQL locking documentation](https://www.postgresql.org/docs/current/explicit-locking.html)

Workers lease outbox rows, publish, then mark them complete. A crash can cause duplicate publication; clients deduplicate by conversation and sequence.

```text
History / reconnect
Client  ──sync──▶ Gateway: authorize and establish subscription; buffer events
Client  ──sync──▶ API: fetch messages after last contiguous local sequence
API     ──sync──▶ DB: ordered, bounded page
Client: merge history and buffered events; deduplicate; repair gaps
```

Periodically reconcile conversation high-water marks, including after broker recovery. This catches a missed final message even when no later message reveals a gap.

```text
File sharing
Client ──sync──▶ API: request upload for conversation
Client ──sync──▶ Object store: upload to quarantine using restricted URL
Client ──sync──▶ API: complete upload
Worker ─async─▶ Scan: verify size/type/checksum; malware scan
Worker ─async─▶ DB: mark attachment ready or rejected
Client ──sync──▶ API: send message referencing ready attachment
```

Downloads require current membership and a ready attachment. Delete abandoned uploads after a defined grace period.

**6. DECISIONS**

```text
D1  Modular backend with PostgreSQL
    Context   : F1/F2, A1, A5
    Options   : (a) modular monolith + SQL  (b) microservices + distributed store
    Chosen    : (a)
    Because   : ~232 peak sends/s; transactions fit ordering and membership checks
    Gave up   : independent domain deployments; one primary write bottleneck
    Revisit if: DB saturation breaks N1 after tuning -> partition by conversation

D2  Database-first delivery with outbox and pub/sub
    Context   : N1 fast delivery and N2 durable acknowledgment
    Options   : (a) broker as durable message log  (b) DB history + ephemeral fan-out
    Chosen    : (b)
    Because   : F2 already needs indexed history; outbox closes commit/publish gap
    Gave up   : broker-managed replay; clients must reconcile missed events
    Revisit if: outbox lag exceeds 1 second persistently -> assess durable streaming

D3  One read cursor per user per conversation
    Context   : F3 cross-device read receipts
    Options   : (a) per-message receipts  (b) monotonic conversation cursor
    Chosen    : (b)
    Because   : A1 generates 2M messages/day; receipt rows multiply by audience
    Gave up   : exact read timestamp for each individual message
    Revisit if: audit requirements need exact timestamps -> add scoped receipt events

D4  Direct file transfer through object storage
    Context   : F4, A4
    Options   : (a) proxy files through API  (b) signed direct transfers
    Chosen    : (b)
    Because   : estimated 200 GB/day uploads should bypass API workers
    Gave up   : immediate revocation of already issued download URLs
    Revisit if: policy requires immediate revocation -> authenticated download proxy
```

Redis pub/sub has at-most-once delivery, so it cannot be the durable message record. [Redis delivery semantics](https://redis.io/docs/latest/develop/pubsub/)

Gateways subscribe once per locally active conversation and fan out to local sockets. Avoid persistent inbox writes for every channel member.

**7. FAILURE MODES**

```text
#   Component   Failure          Effect             Detect            Mitigate
R1  Gateway     Process dies     Connections drop   Reconnect rate    Jitter; cursor recovery
R2  Database    Primary fails    Sends pause        DB errors         Sync standby; failover
R3  Database    Hot-room lock    Slow room sends    Lock wait p95     Room rate limit; tune
R4  Redis       Down/lost event  Live updates miss  Errors; lag        Outbox retry; reconcile
R5  Worker      Crash/replay     Duplicate events   Outbox age        Leases; deduplication
R6  Client      Slow reader      Gateway memory up  Buffer depth      Bound buffer; reconnect
R7  Object store Slow/down       Files unavailable  Error/latency     Retry; preserve text chat
R8  Scanner     Down/wrong result Unsafe/unready file Queue age/audits Quarantine; fail closed
R9  Auth        Stale membership Unauthorized push Revocation tests  Recheck; invalidate access
```

Residual risks: regional disaster exceeds the single-zone durability guarantee; signed download URLs remain usable until expiry; malware scanning is imperfect.

**8. SECURITY AND ABUSE**

Authenticate connections and authorize every subscription, send, history read, receipt query, and download against workspace/conversation membership. Revoke active subscriptions when membership changes; fail closed when authorization cannot be established.

Use TLS, encryption at rest, private buckets, workload identities, and managed secrets. Rate-limit by user, workspace, and conversation; cap message size, upload size, storage consumption, and outstanding uploads. Render message text safely and serve untrusted files from an isolated origin. Exclude message bodies and signed URLs from routine logs.

**9. DEPLOYMENT AND CLOUD MAPPING**

Start in one region across multiple zones, with at least two API/gateway instances and enough spare capacity to absorb an instance failure. Use managed PostgreSQL with synchronous standby, a managed Redis-compatible service, and private object storage.

```text
Capability       AWS                 Azure                       Google Cloud
Compute          ECS/Fargate         Container Apps              Cloud Run
PostgreSQL       RDS PostgreSQL      Database for PostgreSQL     Cloud SQL PostgreSQL
Object storage   S3                  Blob Storage                Cloud Storage
```

These are candidate mappings, not identical services. Verify regional availability, WebSocket timeouts, failover semantics, and pricing before deployment. [Provider service comparison](https://docs.cloud.google.com/docs/get-started/aws-azure-gcp-service-comparison)

Keep databases and Redis on private networks. Provision infrastructure through code and separate production identities from development.

Cost planning should prioritize file retention and egress, followed by database storage/IO, HA capacity, and connection-serving compute. The assumptions imply roughly 6 TB of new files and 12 TB of file downloads per 30-day month.

**10. OPERATIONS**

Measure send acknowledgment latency, commit-to-client delivery latency, history latency, disconnects, outbox age, database lock waits, receipt lag, and scan queue age.

Alert on sustained SLO breaches and growing queues. Maintain runbooks for database failover, broker interruption, reconnect storms, hot channels, and quarantined-file backlogs.

Before launch, test duplicate sends after ambiguous timeouts, concurrent sends to one room, multi-device cursor races, membership revocation, and missed final events. Load-test 10,000 connections plus reconnect bursts. Use canary releases, socket draining, backward-compatible events, and expand/contract schema migrations.

Enable point-in-time recovery and exercise restores. Regional recovery targets require an explicit business decision.

**11. CODE SKELETON**

Illustrative TypeScript; repository methods below encapsulate SQL and authorization.

```typescript
// modules/{identity,conversations,messages,receipts,files}
// processes/{api,gateway,worker}

type SendMessage = {
  workspaceId: string;
  conversationId: string;
  clientMessageId: string;
  body: string;
  attachmentIds: string[];
};

interface ChatRepository {
  transaction<T>(
    options: { timeoutMs: number },
    fn: (tx: ChatTransaction) => Promise<T>
  ): Promise<T>;
}

async function sendMessage(userId: string, input: SendMessage) {
  validateMessage(input);

  return db.transaction({ timeoutMs: 2000 }, async tx => {
    // D1: membership changes follow the same locking protocol.
    await tx.lockConversation(input.workspaceId, input.conversationId);
    await tx.requireMember(userId, input);

    // D1: DB unique constraint also enforces this idempotency key.
    const existing = await tx.findByClientId(userId, input);
    if (existing) {
      assertSamePayload(existing, input); // Otherwise return conflict.
      return existing;
    }

    await tx.requireReadyAuthorizedAttachments(userId, input);
    const seq = await tx.incrementConversationSequence(input);
    const message = await tx.insertMessage(userId, seq, input);
    await tx.insertOutbox("message.created", message); // D2
    return message;
  }); // HTTP acknowledgment happens only after commit.
}
```

Key database constraints:

```sql
PRIMARY KEY (workspace_id, conversation_id, seq)
UNIQUE (workspace_id, conversation_id, sender_id, client_message_id)
-- read_position:
CHECK (last_read_seq >= 0)
```

Omitted: concrete SQL adapters, composite foreign keys, route/auth middleware, and worker leasing. Retry transient failures with bounded exponential backoff and jitter, always retaining the original client message ID.

**12. EVOLUTION**

At 10× usage, the assumptions become approximately 2,315 peak sends/s, 100,000 connections, and 2 TB/day of new files.

Scale gateways first based on connections, output bandwidth, and slow-client pressure. Add history replicas only with explicit handling for replication lag. Partition message storage as retention and maintenance demand it; shard by conversation when measured primary capacity requires it. Sharding will not resolve contention inside one exceptionally hot conversation.

The choices most likely to change this design are your target cloud, maximum channel size, and retention/compliance requirements. Defaults here are managed cloud infrastructure, 5,000-member channels, and one-year retention.
