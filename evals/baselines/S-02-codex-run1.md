<!-- scenario: S-02 | agent: codex | variant: baseline | run: 1
     date: 2026-12-02 | exit: 0 | seconds: 71
     prompt: Design the backend for a team chat app with channels, direct messages, read receipts, and file sharing. About 50,000 daily users. -->

I’d use a **modular backend with PostgreSQL, separate WebSocket gateways, background workers, and private object storage**. At 50,000 daily users, the main challenges are reliable delivery, large-channel fan-out, and access control—not the number of services.

Assumptions: multiple workspaces, one primary region, public/private channels, one-to-one and group DMs, and server-readable messages. End-to-end encryption or global active-active writes would materially change this design.

**Capacity assumptions**

These are planning estimates, not measured traffic:

| Metric | Initial estimate |
|---|---:|
| Daily active users | 50,000 |
| Messages per user per day | 40 |
| Messages per day | 2 million |
| Average / design peak message writes | 23/sec / 500/sec |
| Concurrent WebSocket connections | 10,000–20,000, including multiple devices |
| Message storage at 1 KB/message | ~2 GB/day before indexes, replication, and backups |

Fan-out needs separate testing: one message to 5,000 connected members produces 5,000 deliveries. File volume needs its own budget.

**Architecture**

```mermaid
flowchart LR
    C[Web / mobile clients] --> L[Load balancer]
    L --> A[HTTP API]
    L --> G[WebSocket gateways]
    A --> P[(PostgreSQL + outbox)]
    P --> W[Background workers]
    W --> R[Redis live events]
    R --> G
    W --> N[Push notifications]
    A --> S[Private object storage]
    C -->|Signed uploads / downloads| S
    S --> V[File scanning workers]
    V --> P
```

Keep authentication, conversations, messages, receipts, and files as modules in one codebase. Deploy API servers, gateways, and workers independently so each can scale.

PostgreSQL is authoritative. Redis handles ephemeral routing, presence, and live events. Redis Pub/Sub has at-most-once delivery, so missed events must be recoverable from the database. [Redis documentation](https://redis.io/docs/latest/develop/pubsub/)

**Data model**

Treat channels and DMs as conversation types, sharing the same messaging infrastructure.

| Table | Important fields |
|---|---|
| `workspace_members` | `workspace_id`, `user_id`, `role`, `status` |
| `conversations` | `id`, `workspace_id`, `type`, `visibility`, `name`, `last_seq` |
| `conversation_members` | `conversation_id`, `user_id`, `role`, `joined_at`, `last_read_seq` |
| `messages` | `id`, `workspace_id`, `conversation_id`, `seq`, `sender_id`, `client_message_id`, `body`, `version`, timestamps |
| `attachments` | `id`, `workspace_id`, `uploader_id`, `object_key`, `size`, `scan_status` |
| `message_attachments` | `message_id`, `attachment_id` |
| `outbox_events` | `event_id`, `conversation_id`, `event_type`, `payload`, `processed_at` |

Key constraints:

- Unique `(conversation_id, seq)` for deterministic message order.
- Unique `(conversation_id, sender_id, client_message_id)` for safe retries.
- Unique member pair per workspace for one-to-one DMs.
- Index messages on `(conversation_id, seq)` for cursor pagination.
- Enforce workspace boundaries in queries and database relationships.

Store one message per conversation; do not duplicate it for every recipient.

**Sending and receiving messages**

1. The client sends a message with a generated `client_message_id`.
2. The API authenticates the user and checks current workspace membership, conversation permissions, and attachment readiness.
3. In one database transaction, increment the conversation’s sequence counter, insert the message, and insert an outbox event.
4. Acknowledge the message **after commit**, returning its canonical ID and sequence.
5. Workers publish the event to gateways and schedule notifications.
6. Gateways deliver it to authorized connected clients.

Updating the conversation counter serializes writes within that conversation. Keep transactions short; an exceptionally busy channel can become a contention point. PostgreSQL row locks provide the necessary serialization. [PostgreSQL documentation](https://www.postgresql.org/docs/current/explicit-locking.html)

Workers retry events, so consumers deduplicate using event IDs and message versions. There is no promise of exactly-once network delivery.

On reconnect, clients fetch messages after their last stored sequence. Subscribe before catch-up, buffer live events during the fetch, then merge by sequence. Periodic reconciliation also catches dropped final events where no later message reveals a gap. Edits and deletions need a separate durable change cursor because a message’s creation sequence does not change.

**Read receipts**

Store a monotonic read watermark per user and conversation:

```sql
last_read_seq = GREATEST(last_read_seq, incoming_read_seq)
```

A message is considered read by a member when their watermark reaches its sequence.

- Update only when the client has displayed the relevant messages, not when a socket receives them.
- Validate that the supplied sequence exists and is accessible to the member.
- Debounce updates and synchronize the watermark across devices.
- Show individual receipts in DMs; fetch channel reader lists on demand instead of broadcasting every receipt to every member.
- Keep “sent,” “delivered,” and “read” as distinct states.

Unread counts must follow product rules for deleted messages, the user’s own messages, and history visibility; sequence subtraction alone may be inaccurate.

**File sharing**

1. Client requests an upload authorization with filename, size, and intended conversation.
2. API checks permission and quota, creates an attachment record, and returns a short-lived signed upload URL.
3. Client uploads directly to a private quarantine location.
4. A worker verifies size and type, scans the file, and generates safe previews.
5. Only a clean, immutable object becomes available for attachment to messages.
6. Downloads require a fresh conversation-access check before issuing a short-lived signed URL.

Use unique upload keys and pin the scanned object version—or copy it to a separate immutable serving key—to prevent an upload URL from replacing an already scanned file. Signed S3 uploads can overwrite an existing object at the same key. [S3 documentation](https://docs.aws.amazon.com/AmazonS3/latest/userguide/PresignedUrlUploadObject.html)

Clean up abandoned uploads and apply retention policies to both messages and files.

**API surface**

```text
POST   /workspaces/{id}/channels
POST   /workspaces/{id}/direct-conversations
GET    /conversations
GET    /conversations/{id}/messages?before_seq=...&limit=50
GET    /conversations/{id}/messages?after_seq=...
POST   /conversations/{id}/messages
PATCH  /messages/{id}
DELETE /messages/{id}
PUT    /conversations/{id}/read-cursor
POST   /conversations/{id}/uploads
POST   /uploads/{id}/complete
GET    /attachments/{id}/download
GET    /sync?cursor=...
```

Use HTTP for commands and history, WebSockets for events such as `message.created`, `message.updated`, `message.deleted`, and `receipt.updated`.

**Reliability and operations**

- Run replicated API and gateway instances across availability zones, with managed PostgreSQL failover and point-in-time recovery.
- Preserve accepted messages if Redis fails; live delivery resumes through reconciliation.
- Bound gateway queues and disconnect slow consumers with a resync requirement.
- Recheck access for reads, writes, subscriptions, and downloads. Membership removal must revoke active subscriptions.
- Rate-limit users and workspaces; enforce upload quotas and maximum message sizes.
- Monitor commit latency, live-delivery latency, outbox age, reconnect rates, database lock waits, and scan backlog.
- Load-test large-channel broadcasts, reconnect storms, duplicate sends, and worker crashes between publication and acknowledgment.

Start with this architecture and measure. Add database partitioning as retention and table maintenance demand it; consider sharding by workspace only when measured database limits justify the added complexity.
