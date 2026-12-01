# Reference design: wallet and payments ledger

When to read this: the task involves balances, transfers, payments, credits, points, inventory counts that
must never go wrong, or any system where money or scarce quantities move between accounts.

## Requirements and assumptions

```text
F1  Hold a balance per user; send money between users
F2  Deposit and withdraw through an external payment provider
F3  History and statements; support and audit queries
N1  A transfer happens exactly once from the user's view, even with retries and crashes
N2  Balances never go negative (overdraft is not allowed)
N3  Every balance change is explainable from immutable records
N4  Transfer p95 under 500 ms
A1  2,000 transfers per minute at peak
A2  One currency to start; exchange is out of scope
```

## Numbers

```text
Transfers     2,000 / 60 = 33/s peak     -> one relational primary is enough with proper indexing
Ledger rows   2 entries per transfer      -> 66 rows/s peak; about 2.1 billion/year at constant peak
              (real average is lower; plan partitioning by month for the entries table)
```

## Design

```text
Client -> API (idempotency key header) -> wallet service -> database (one transaction)
transaction: lock both accounts in a fixed order, check balance, insert transfer row,
             insert two ledger entries (debit, credit), update both balances, insert outbox event
outbox relay -> notifications, analytics, accounting export
provider webhooks -> deposit and withdrawal states -> reconciliation against provider reports
```

The ledger is append-only double entry: every transfer writes entries that sum to zero. Balances are
a cached projection of the ledger; a nightly job recomputes them from entries and alerts on any difference.

## Decisions

```text
D1  One database, one transaction per transfer
    Context   : N1, N2 need atomic debit and credit; A1 is 33 transfers/s
    Options   : (a) one relational database, ACID transaction  (b) services per account with a saga
    Chosen    : (a)
    Because   : 33/s (A1) is inside one primary; a transaction gives N1 and N2 with no compensation
    Gave up   : independent scaling of accounts; a single write point
    Revisit if: writes pass 3,000/s or p95 exceeds 500 ms (N4) -> partition accounts by id range;
                cross-partition transfers become sagas

D2  Idempotency key stored with result
    Context   : N1; clients retry after timeouts
    Options   : (a) trust the client not to retry  (b) unique key per transfer, same transaction
    Chosen    : (b)
    Because   : N1: a timeout leaves the outcome unknown; the key makes a retry return the result
    Gave up   : one extra row and unique index per transfer
    Revisit if: key table outgrows its budget -> expire keys older than the longest retry window

D3  Append-only double-entry ledger
    Context   : N3 needs explainable balances
    Options   : (a) update balance columns only  (b) immutable entries plus a balance projection
    Chosen    : (b)
    Because   : N3 needs explainable balances; corrections become entries that sum to the balance
    Gave up   : simpler schema and fewer writes
    Revisit if: entry volume strains storage -> archive old entries by month, keep monthly balances

D4  Pessimistic row locks in fixed order
    Context   : two transfers between the same accounts in opposite directions can deadlock
    Options   : (a) lock in request order  (b) lock lower account id first
    Chosen    : (b)
    Because   : with 33 transfers/s (A1) pairs collide; a global lock order removes deadlock cycles
    Gave up   : a little concurrency on hot accounts
    Revisit if: lock wait p95 on hot accounts exceeds 100 ms -> queue transfers per hot account
```

## Failure modes

| Failure | Effect | Detect | Mitigate |
| - | - | - | - |
| Timeout during transfer | Unknown outcome for the client | client retry with same key | stored result by idempotency key |
| Provider timeout on deposit | Money state unknown | pending-state age alert | reconcile against provider records before retry |
| Crash between steps | Partial update | none needed; one transaction | atomicity rolls everything back |
| Balance drift (bug) | Wrong balance | nightly recompute differs | alert, freeze account, fix by correcting entries |
| Duplicate webhook | Double credit | event id seen before | unique constraint on provider event id |
| Fraud or account takeover | Money loss | velocity rules, anomaly alerts | limits, step-up authentication, delays on new payees |

## Security and compliance

Strong authentication and step-up for sensitive actions; limits and velocity checks; audit log of every
change and every admin action; segregation of duties for manual adjustments; never store card numbers
(use the provider's tokens and hosted fields); ask which financial regulations apply before claiming any
compliance.

## Evolution

Add currencies with explicit exchange entries; hold (authorization) entries before settlement; partition
the ledger by account range; export to the accounting system through the outbox; add a dispute workflow.
