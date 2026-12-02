<!-- scenario: S-06 | agent: codex | variant: skill | run: 4
     date: 2026-12-02 | exit: 0 | seconds: 129
     prompt: Design the backend for a wallet service: users hold balances and can send money to each other. About 2,000 transfers per minute at peak. -->

Mode: Greenfield design. Depth: standard.

Use a stateless wallet service backed by PostgreSQL.
Commit the debit, credit, ledger entries, and retry result in one transaction.
At roughly **33 transfers/second**, correctness and account contention matter more than distributed scaling.

**1. REQUIREMENTS AND NFRS**

- **F1:** Users can read balances and transfer money to other users.
- **F2:** Users can view transfer status and transaction history.
- **N1:** No overdrafts, partial transfers, or duplicate transfers from retries.
- **N2:** Every balance change has an immutable audit trail.
- **N3:** Proposed targets: p95 transfer latency under 500 ms; 99.95% monthly availability.
- **A1:** One currency initially; amounts use integer minor units, never floating point.
- **A2:** One region, a small engineering team, and no specified cloud.
- **A3:** Average traffic is 10% of peak, for storage estimates only.

Deposits, withdrawals, foreign exchange, fees, and holds need additional workflows. Initial funding must also enter through balanced ledger entries.

**2. NAPKIN MATH**

```text
Peak transfers       2,000 / 60                  = 33.3/s
Peak ledger inserts  33.3 x 2                    = 66.7/s
Average transfers    33.3 x 10%                  = 3.33/s       [A3]
Annual transfers     3.33 x 86,400 x 365          = 105 million
Annual ledger rows   105 million x 2             = 210 million

Storage assumption: 1 KB/transfer for indexed transfer, ledger and retry records.
Annual storage       105 million x 1 KB          ≈ 105 GB
Primary + standby                                ≈ 210 GB
Backups, WAL, outbox and free space are additional.
```

If peak load is sustained continuously, multiply annual estimates by ten. These numbers justify starting with one relational primary, then validating it with load tests. Long-term ledger growth deserves more attention than initial throughput.

**3. ARCHITECTURE**

```text
┌─────────────────────────────────────┐
│ Clients                             │
└──────────────────┬──────────────────┘
                   │ 1. HTTPS requests (sync)
                   ▼
┌─────────────────────────────────────┐
│ Load balancer + wallet API          │
│ Stateless modular monolith          │
└──────────────────┬──────────────────┘
                   │ 2. Reads / atomic transfers (sync)
                   ▼
┌─────────────────────────────────────┐
│ PostgreSQL primary + standby        │
│ Accounts, ledger, transfers, outbox │
└──────────────────┬──────────────────┘
                   │ 3. Committed outbox events (async polling)
                   ▼
┌─────────────────────────────────────┐
│ Worker                              │
│ Notifications, reconciliation       │
└─────────────────────────────────────┘
```

Keep authentication, wallets, transfers, and ledger as separate modules in one service. The worker can use the same codebase. Balance checks always use the primary.

**4. DATA MODEL AND API**

```text
Entity           Key / important fields
accounts         id PK, user_id, currency, balance_minor BIGINT, status
transfers        id PK, sender_id FK, recipient_id FK, amount_minor, currency, time
ledger_entries   (transfer_id, leg) PK, account_id FK, signed_amount_minor
requests         (actor_id, idempotency_key) PK, payload_hash, result, transfer_id
outbox           event_id PK, transfer_id FK, type, payload, delivered_at
```

Enforce:

- Unique `(user_id, currency)`; account balance must be nonnegative.
- Transfer amount must be positive; sender and recipient must differ.
- Each transfer has exactly two ledger entries: `-amount` and `+amount`, in the same currency.
- The balance projection and ledger change together.
- Ledger entries cannot be updated or deleted by the application role. Corrections use new compensating transfers.

Use a restricted database posting function, with commit-time validation of ledger invariants; an ordinary row `CHECK` cannot enforce a sum across multiple rows.

Index history by `(account_id, created_at, entry_id)` and paginate with cursors.

```text
POST /transfers
  Idempotency-Key: <client-generated unique key>
  { recipient_id, amount_minor: "2500", currency: "USD" }
  Sender is derived from the authenticated identity.

GET /transfers/{id}
GET /wallet
GET /wallet/entries?cursor=...
```

Return the saved result for the same key and payload; return `409` if the payload differs. Insufficient funds is a terminal business rejection. Transient failures permit retry with the **same key**.

Keep the successful operation’s deduplication identity for its retained lifetime; deleting keys must not silently enable an old transfer to execute again.

**5. REQUEST FLOWS**

```text
Write:
Client -> API       [sync] Authenticate, validate, supply idempotency key
API -> Database     [sync] BEGIN; claim unique request key
Database            Existing key? Compare payload and return stored result
Database            Lock both accounts in ascending account-ID order
Database            Recheck ownership, currency, status and sufficient funds
Database            Write transfer + two entries + both balances + outbox
Database            Store result; COMMIT
API -> Client       [sync] Return committed result

Read:
Client -> API -> Primary   [sync] Authorized balance/history query
Primary -> Client via API [sync] Current committed data

Notification:
Worker -> Outbox          [async processing] Claim committed event with a lease
Worker -> Delivery        [async] Send using event ID for deduplication
Worker -> Outbox          [async processing] Mark delivered after acknowledgement
```

**Concurrent spending is serialized on the sender’s account row.** Locking both accounts in consistent order reduces deadlocks; bounded retries still handle deadlock victims. PostgreSQL documents both row-lock behavior and consistent lock ordering in its [locking documentation](https://www.postgresql.org/docs/16/explicit-locking.html).

A timeout after commit means the client does not know the outcome. Retrying the same key resolves that uncertainty without moving money again.

**6. DECISIONS**

```text
D1  One service and one relational transaction
    Context   : N1 requires atomic money movement.
    Options   : (a) modular monolith + PostgreSQL  (b) services + distributed workflow
    Chosen    : (a)
    Because   : 33.3 transfers/s does not establish a need for distributed writes.
    Gave up   : independent scaling and deployment of account writers.
    Revisit if: measured database saturation persists after query and hardware tuning.

D2  Immutable ledger plus transactionally maintained balances
    Context   : F1 needs fast reads; N2 needs explainable balances.
    Options   : (a) balance columns alone  (b) ledger plus balance projection
    Chosen    : (b)
    Because   : N2 requires a durable explanation for every change.
    Gave up   : additional writes, storage and reconciliation work.
    Revisit if: retention exceeds storage budget; archive with verified checkpoints.

D3  Ordered account locks and durable idempotency
    Context   : N1 must survive simultaneous spends and client retries.
    Options   : (a) optimistic version checks  (b) row locks plus unique request keys
    Chosen    : (b)
    Because   : N1 needs serialized balance checks and one committed effect per key.
    Gave up   : requests touching a hot account wait for each other.
    Revisit if: account-lock wait p95 exceeds 100 ms; investigate hot-account scheduling.

D4  Transactional outbox for side effects
    Context   : notifications must follow committed transfers.
    Options   : (a) send directly after commit  (b) persist an outbox in the transaction
    Chosen    : (b)
    Because   : a crash between commit and delivery must not lose the notification.
    Gave up   : worker operations and duplicate-delivery handling.
    Revisit if: oldest event exceeds the proposed 60-second delivery target.
```

**7. FAILURE MODES**

```text
#   Component  Failure          Effect              Detect          Mitigate
R1  API        Crash/timeout    Outcome uncertain   Retry/status    Same key, saved result
R2  Database   Primary down     Transfers pause     Health alerts   Fenced HA failover
R3  Database   Slow/hot locks   Latency rises        Lock-wait SLI   Timeouts, backpressure
R4  Ledger     Wrong posting    Balance drift       Reconciliation  Freeze, investigate, correct
R5  Worker     Down/retries     Late/duplicate msg  Outbox age      Leases, retry, deduplication
R6  Identity   Unavailable      Sign-in interrupted Auth failures   Valid cached keys; fail closed
```

Residual risks include privileged misuse, software bugs that create balanced but incorrect transfers, and region-wide loss. Reconciliation detects arithmetic inconsistencies, not every unauthorized payment.

**8. SECURITY AND ABUSE**

Authenticate every request and authorize every wallet/status/history access. Derive the sender server-side. Apply per-user transfer limits, velocity controls, and step-up authentication for sensitive actions.

Use TLS, private database networking, managed secrets, restricted posting privileges, and audited administrative adjustments. Keep sensitive payloads out of logs. Determine jurisdiction and custody obligations before launching real-money operations; this design does not establish regulatory compliance.

**9. DEPLOYMENT AND CLOUD MAPPING**

Start with two API instances across zones, a managed PostgreSQL primary with synchronous standby, and a background worker. Use automated backups, point-in-time recovery, and tested restores.

```text
Capability       AWS                 Azure                         Google Cloud
Application      ECS/Fargate         Container Apps                Cloud Run
PostgreSQL       RDS PostgreSQL      Azure Database for PostgreSQL Cloud SQL
Backups/exports  S3                  Blob Storage                  Cloud Storage
```

These service families appear in the providers’ [service comparison](https://docs.cloud.google.com/docs/get-started/aws-azure-gcp-service-comparison). Verify regional HA behavior, pricing, and deployment settings before provisioning.

Target zero loss of acknowledged transactions during supported zone failover. This requires durable synchronous replication and safe promotion; PostgreSQL streaming replication is asynchronous by default. See its [standby documentation](https://www.postgresql.org/docs/current/warm-standby.html?trk=public_post_comment-text).

Main cost drivers are database HA, retained ledger/index storage, backups, and observability.

**10. OPERATIONS**

Measure transfer latency, technical success rate, lock waits, database saturation, outbox age, and reconciliation discrepancies. Page immediately on any ledger imbalance or balance mismatch.

Reconcile balances against ledger totals using a consistent snapshot. Use verified checkpoints as history grows.

Before launch, test concurrent overspending, opposite-direction transfers, duplicate requests, lost commit responses, worker crashes, and database failover. Load-test realistic account skew at peak and at 10× peak.

Deploy schema changes through expand-and-contract migrations. Maintain runbooks for failover, unknown transfer outcomes, account freezes, and restore verification.

**11. CODE SKELETON**

Illustrative TypeScript; stack is unspecified. Modules: `auth/`, `wallet/`, `transfers/`, `ledger/`, `worker/`.

```typescript
type Command = {
  recipientId: string;
  amountMinor: bigint; // Parse from a validated decimal string.
  currency: string;
};

interface PostingStore {
  // One transaction; ordered locks; durable idempotency; D1-D4.
  post(actorId: string, key: string, command: Command): Promise<Result>;
}

async function transfer(
  actorId: string, key: string, command: Command, store: PostingStore
): Promise<Result> {
  validate(command);
  return retryAbortedTransactions(
    () => store.post(actorId, key, command),
    { maxAttempts: 3, jitter: true }
  );
}
```

The posting adapter owns this transaction boundary:

```text
BEGIN
  claim (actor_id, key), checking canonical payload hash
  if completed: return recorded result
  lock accounts in sorted order
  validate locked account state
  if insufficient funds: save rejection and COMMIT
  insert transfer and balanced ledger entries
  update both balances
  insert outbox event
  save success result
COMMIT
```

Authentication middleware, SQL migrations, and delivery adapters are omitted. Configure bounded lock/statement timeouts; retry aborted transactions only within the request deadline. Unknown commit outcomes must resolve through the same idempotency key.

**12. EVOLUTION**

At **10× load—333 transfers/second—retain this architecture first**. Benchmark, tune indexes and connection pools, and scale the primary. Partition or archive ledger history when measured maintenance and storage costs justify it.

A heavily used account may bottleneck before overall database capacity. Investigate that separately before sharding; cross-shard money movement introduces substantially harder correctness problems.

Three inputs would refine the design: Are deposits/withdrawals included (assumed no)? Which cloud is preferred (assumed neutral)? Must the service survive an entire region outage without losing acknowledged transfers (assumed zone-level HA initially)?
