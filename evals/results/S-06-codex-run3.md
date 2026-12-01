<!-- scenario: S-06 | agent: codex | variant: skill | run: 3
     date: 2026-12-02 | exit: 0 | seconds: 117
     prompt: Design the backend for a wallet service: users hold balances and can send money to each other. About 2,000 transfers per minute at peak. -->

Greenfield design · Standard depth · Cloud-neutral

**Use a modular monolith backed by PostgreSQL, with both sides of every transfer committed atomically.**  
Your peak is approximately **33 transfers/second**; correctness and recovery drive this design.  
Keep an immutable ledger, transactionally maintained balances, and durable idempotency keys.

**1. REQUIREMENTS AND NFRS**

- **F1:** Users can view balances, send money, and browse transfer history.
- **F2:** Transfers conserve money, cannot overdraw wallets, and cannot execute twice through retries.
- **F3:** Every balance change has an auditable ledger entry.
- **N1 — proposed targets:** 99.95% monthly availability; transfer p95 below 300 ms at peak, excluding client network latency.
- **A1:** Single currency initially, no overdrafts, transfers between existing wallets.
- **A2:** One region, a small engineering team, no prescribed stack or cloud.
- **A3:** Deposits, withdrawals, FX, fees, and holds are outside this initial design. Opening funds must nevertheless enter through balanced ledger transactions.

**2. NAPKIN MATH**

```text
Peak transfers:             2,000 / 60 = 33.3/second
Assumed average:            peak / 4 = 8.3/second
Daily transfers:            8.3 x 86,400 = 720,000
Assumed reads:              5 per transfer = 167 reads/second at peak
Initial load-test target:   3 x peak = 100 transfers/second
```

Assuming **2 KB per transfer** across ledger, transfer, idempotency records, and indexes:

```text
Annual primary storage: 720,000 x 2 KB x 365 = approximately 0.53 TB
With one standby:       approximately 1.05 TB, excluding backups and WAL
```

This suggests one relational primary is a reasonable starting point, subject to benchmarking. Long-term storage growth and contention on popular wallets deserve more attention than aggregate throughput. At an assumed 2 KB per API exchange, peak application traffic is roughly 0.4 MB/s.

**3. ARCHITECTURE**

```text
┌────────────────────────────────────────────────┐
│ Clients                                        │
└────────────────────────────────────────────────┘
    │ 1. HTTPS requests, synchronous
    ▼
┌────────────────────────────────────────────────┐
│ Load balancer → Wallet API, two instances       │
│ Auth, wallets, transfers, ledger modules        │
└────────────────────────────────────────────────┘
    │ 2. Reads / atomic transfer transaction, sync
    ▼
┌────────────────────────────────────────────────┐
│ PostgreSQL primary + synchronous HA standby     │
│ Wallets, transfers, ledger, idempotency, outbox  │
└────────────────────────────────────────────────┘
    ▲ 3. Claim committed outbox events, async
    │
┌────────────────────────────────────────────────┐
│ Worker: notifications and reconciliation       │
└────────────────────────────────────────────────┘
```

The worker uses the same codebase with a separate process entry point. Notifications are optional and asynchronous; completing a transfer never depends on delivering one.

**4. DATA MODEL AND API**

Store money as **integer minor units**, with explicit currency and range checks. Use decimal strings over JSON to avoid numeric precision loss.

```text
Entity        Key / important fields
wallet        id PK, owner_id, currency, balance_minor, status
transfer      id PK, sender_id, recipient_id, amount_minor, currency, created_at
posting       (transfer_id, leg) PK, wallet_id, signed_amount_minor
idempotency   (actor_id, key) PK, canonical_request_hash, stored_response
outbox        event_id PK, transfer_id, payload, delivery_state, next_attempt_at
```

Enforce:

- `amount_minor > 0`, `balance_minor >= 0`, different sender and recipient.
- Matching wallet currencies and valid foreign keys.
- Exactly two postings per internal transfer: `−amount` and `+amount`.
- Both postings, both balance changes, the transfer, idempotency result, and outbox event commit together.
- Posted ledger records cannot be edited or deleted by the application role. Corrections use linked reversal transactions.

Restrict monetary writes to one database posting function, which enforces those cross-row invariants. An ordinary row `CHECK` alone cannot enforce a balanced journal.

```text
POST /transfers                 Idempotency-Key required
GET  /transfers/{id}             Participant authorization required
GET  /wallets/{id}/balance       Owner authorization required
GET  /wallets/{id}/transactions  Cursor pagination
```

Index history by `(wallet_id, created_at, posting_id)`. Read balances and transfer status from the primary for read-after-write consistency. The ledger is the audit authority; the balance column is its synchronously maintained projection.

**5. REQUEST FLOWS**

For a transfer:

1. Authenticate; validate amount, currency, recipient, and sender ownership.
2. Begin a database transaction and claim `(actor_id, idempotency_key)` using its unique constraint.
3. If already completed, compare the request hash and return the stored response. Different payload with the same key returns `409`.
4. Lock both wallet rows in ascending wallet-ID order using `SELECT … FOR UPDATE`.
5. Recheck ownership, wallet status, currency, funds, and destination overflow under those locks.
6. Write the balanced postings, update both balances, and save the transfer, response, and outbox event.
7. Commit, then return success.

Concurrent requests using the same key wait for the first transaction or receive a retryable timeout. Persist definitive business rejections too, so replaying a rejected request does not later transfer money unexpectedly.

**A timeout means the outcome may be unknown.** The client retries with the same key; it must not invent a new key.

```text
Balance:      Client → API → primary SELECT → current committed balance
Notification: Worker → claim outbox → deliver → mark delivered
Audit:        Worker → consistent ledger/balance snapshot → compare → alert
```

Read Committed plus explicit row locks is sufficient for these wallet-local invariants if every monetary write follows this protocol. Consistent lock ordering reduces deadlocks; handle transaction aborts with bounded retries. [PostgreSQL locking documentation](https://www.postgresql.org/docs/16/explicit-locking.html)

**6. DECISIONS**

```text
D1  One transactional service
    Context   : F2; 33 transfers/second
    Options   : (a) modular monolith  (b) separate debit/credit services
    Chosen    : (a)
    Because   : F2 fits one transaction; no distributed coordination is needed
    Gave up   : independent deployment of monetary modules
    Revisit if: separate teams require independent releases; retain ledger ownership

D2  Ledger plus synchronous balances
    Context   : F1, F3
    Options   : (a) sum history on reads  (b) maintain balance with ledger writes
    Chosen    : (b)
    Because   : F1 needs bounded read cost as history grows
    Gave up   : duplicated state that requires reconciliation
    Revisit if: any reconciliation mismatch occurs -> stop affected writes and investigate

D3  Ordered database locks
    Context   : F2; concurrent spending from one wallet
    Options   : (a) ordered row locks  (b) optimistic version checks
    Chosen    : (a)
    Because   : F2 requires checking funds against serialized wallet mutations
    Gave up   : parallel execution for transfers sharing a wallet
    Revisit if: p95 lock wait exceeds 50 ms -> examine hot wallets and transaction duration

D4  Transactional outbox
    Context   : notifications must survive API crashes
    Options   : (a) send after commit directly  (b) durable outbox and worker
    Chosen    : (b)
    Because   : F2 must remain independent of notification delivery failures
    Gave up   : worker operations and duplicate-delivery handling
    Revisit if: event age exceeds 60 seconds under healthy dependencies -> scale delivery
```

**7. FAILURE MODES**

```text
Failure                 Detection             Mitigation / residual risk
API dies mid-request    Errors, request traces Transaction rolls back or commits; replay same key
Commit response lost    Client timeout         Replay stored result; outcome initially unknown
Database unavailable    Connection/SLO alerts  Fail closed; HA failover causes a brief write outage
Hot wallet / slow DB    Lock wait, pool depth  Short transactions, deadlines, rate limits; retries
Duplicate request       Unique-key conflict   Same result; reject changed payload
Worker/provider down    Oldest outbox age      Retry with jitter, park failures; notifications lag
Wrong balance/ledger    Reconciliation alert   Freeze affected writes; investigate, post corrections
Region lost             Regional health       Restore and reconcile; backup recovery may lose tail
```

Retain successful-transfer idempotency mappings alongside transfer records; deleting them while old requests can still be replayed permits duplicate transfers. External notification delivery can still duplicate unless the receiving provider supports idempotency.

**8. SECURITY AND ABUSE**

Authorize every wallet and transfer access; derive the actor from verified credentials. Apply per-user transfer velocity and amount limits, with concurrency-safe counters where limits are strict. Use TLS, private database networking, workload identities, managed secrets, and restricted ledger permissions. Audit administrative adjustments and never expose a general “set balance” endpoint.

**9. DEPLOYMENT AND CLOUD MAPPING**

Start with two API instances across zones, a managed PostgreSQL primary with synchronous standby, and a restartable worker. Keep production isolated from development; provision networking and permissions through infrastructure as code.

Managed database candidates are [AWS RDS PostgreSQL Multi-AZ](https://aws.amazon.com/rds/features/multi-az/), [Azure Database for PostgreSQL with zone-redundant HA](https://learn.microsoft.com/azure/postgresql/flexible-server/overview), or [Google Cloud SQL PostgreSQL HA](https://docs.cloud.google.com/sql/docs/postgres/high-availability). Verify regional availability, failover behavior, connection limits, backup retention, and prices before choosing.

The proposed durability target is **zero acknowledged-transfer loss for a covered single-zone failure**. This requires verified replication and promotion settings; asynchronous disaster recovery does not provide the same guarantee.

Cost is driven by the primary/standby pair, growing storage, backups, and observability. Price those components in the selected region rather than estimating from transfer rate alone.

**10. OPERATIONS**

Measure transfer success and latency, lock waits, pool saturation, replication health, outbox age, and ledger reconciliation discrepancies. A financial invariant violation pages immediately.

Before launch, test simultaneous overspending, opposite-direction transfers, duplicate keys, dropped commit responses, worker crashes, and database failover. Run load tests with heavily skewed wallet traffic.

Use continuous backups and restore drills. Proposed regional-disaster targets are **RPO ≤5 minutes and RTO ≤1 hour**, subject to validation and business acceptance. After restoring, reconcile uncertain transfers before reopening writes.

**11. CODE SKELETON**

Assuming TypeScript, organize `wallets/`, `transfers/`, `ledger/`, and `workers/`. The critical repository boundary should look like this:

```ts
type TransferInput = {
  senderId: string;
  recipientId: string;
  amountMinor: string;
  currency: string;
};

interface LedgerRepository {
  // D1–D3: one DB function owns idempotency, locks, checks,
  // postings, balances, saved response, and outbox insertion.
  postTransfer(
    actorId: string,
    key: string,
    input: TransferInput
  ): Promise<TransferResult>;
}

async function createTransfer(req: AuthenticatedRequest) {
  const input = validateTransfer(req.body);
  const key = requireIdempotencyKey(req);

  return retryAbortedTransactions(
    { maxAttempts: 3, deadlineMs: 1000 },
    () => ledger.postTransfer(req.actor.id, key, input)
  );
}
```

This is an interface sketch, not executable production code. Retry only known aborted transactions automatically; connection failures around commit require resolving the same idempotency key.

**12. EVOLUTION**

At **10× peak—333 transfers/second—benchmark this design first**. Tune queries, indexes, connection budgets, and transaction duration; move analytical reads away from the primary. Add ledger partitioning when measured maintenance or retention costs justify it. Sharding introduces cross-shard monetary transactions and should follow evidence that one primary cannot meet requirements.

The remaining decisions that materially affect this design are: internal-only transfers versus external money movement, currency/hold requirements, and target cloud/region. The defaults above are internal transfers, one currency without holds, and a single-region managed deployment.
