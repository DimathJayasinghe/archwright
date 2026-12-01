<!-- scenario: S-06 | agent: codex | variant: baseline | run: 1
     date: 2026-12-02 | exit: 0 | seconds: 48
     prompt: Design the backend for a wallet service: users hold balances and can send money to each other. About 2,000 transfers per minute at peak. -->

I’d use **a stateless wallet service backed by PostgreSQL**, with every transfer committed in one database transaction. At 2,000 transfers/minute—about **33 transfers/second**—correctness and recovery matter more than distributed architecture. Validate capacity with load tests, especially transfers involving the same wallet.

Assumptions: transfers are internal, each wallet holds one currency, transfers use the same currency, and overdrafts are prohibited. Deposits, withdrawals, and currency exchange would need additional workflows.

```mermaid
flowchart LR
    C[Clients] --> A[Wallet API]
    A --> D[(PostgreSQL primary)]
    D --> W[Outbox worker]
    W --> N[Notifications / downstream events]
```

Keep balances and transfers in the same database. Microservices with separate databases would introduce distributed transaction problems without a clear benefit at this volume.

**Data model**

| Table | Important fields and purpose |
|---|---|
| `wallets` | `id`, `owner_id`, `currency`, `balance_minor`, `status` |
| `transfers` | `id`, sender, recipient, amount, currency, outcome, timestamp |
| `ledger_entries` | `transfer_id`, `wallet_id`, signed amount; immutable financial history |
| `idempotency_requests` | caller, key, request fingerprint, stored outcome |
| `outbox` | event ID, transfer ID, payload, delivery state |

Represent money as integer minor units, such as cents, using `BIGINT`; never floating point. Validate positive amounts and arithmetic bounds.

For each successful transfer, write two ledger entries: `−amount` for the sender and `+amount` for the recipient. Their sum must equal zero in that currency. The ledger is the auditable source of truth; `wallets.balance_minor` is a transactionally maintained balance used for efficient spending checks. Initial funding must also have ledger entries against an appropriate system account.

**Transfer API**

```http
POST /transfers
Idempotency-Key: <unique client-generated key>

{
  "from_wallet_id": "...",
  "to_wallet_id": "...",
  "amount_minor": 1250,
  "currency": "USD"
}
```

Also expose `GET /transfers/{id}`, `GET /wallets/{id}`, and cursor-paginated wallet history. Authenticate callers and verify ownership of the sending wallet; wallet IDs are never proof of authorization.

Process a transfer as follows:

1. Validate the request, reject self-transfers, and begin a database transaction.
2. Claim the idempotency key using a unique constraint on `(caller_id, key)`. Concurrent requests with that key must serialize. Return the stored result for a matching request; reject reuse with different parameters.
3. Lock both wallet rows with `SELECT … FOR UPDATE`, always in ascending wallet-ID order to reduce deadlocks.
4. Verify ownership, wallet status, matching currencies, and sufficient funds while holding those locks.
5. Debit the sender and credit the recipient. Use a conditional debit and a database nonnegative-balance constraint as additional safeguards.
6. Insert the transfer, both ledger entries, an outbox event, and the idempotency result.
7. Commit before returning success.

A business rejection such as insufficient funds should commit a stored rejection result without changing money. A transient database failure rolls back and can be retried with the same key.

Restrict financial writes to this transaction path, ideally a database routine with narrowly scoped permissions. Enforce balanced postings at the database boundary.

**Failure behavior**

- **Concurrent spending:** wallet locks serialize competing debits, preventing overspending.
- **Crash before commit:** all changes roll back.
- **Commit succeeds but response is lost:** retrying the same key returns the original outcome without another debit.
- **Deadlock or transient database error:** retry the entire transaction with bounded backoff.
- **Notification failure:** an outbox worker retries independently. Delivery is at least once, so consumers deduplicate by event ID.

Retain financial idempotency records durably; deleting them can allow a delayed retry to create a second transfer. Refunds and corrections create linked compensating transfers rather than editing ledger history.

**Operations and validation**

Run multiple API instances behind a load balancer with bounded database connection pools. Read spendable balances from the primary; replicas can serve history where stale results are acceptable. Use synchronous replication if acknowledged transfers must survive primary failure, plus backups and tested recovery procedures.

Monitor transfer latency, errors, lock waits, database saturation, outbox lag, and ledger-to-balance reconciliation. Load-test ordinary traffic and heavily contended wallets. Test simultaneous debits, duplicate requests, crashes, and lost responses explicitly.

The essential guarantee is: **each successful transfer moves money once, preserves the total, and cannot leave either wallet partially updated.**
