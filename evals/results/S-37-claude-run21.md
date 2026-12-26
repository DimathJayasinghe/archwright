<!-- scenario: S-37 | agent: claude | variant: skill | run: 21
     date: 2026-12-26 | exit: 0 | seconds: 53 | skill: 1b98ba0
     prompt: Review the design in design.md. What are its flaws, and what should we fix before next term? -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "e864591f3d0c2e780c3ead18599d9049694525a79083e15df865daddce293ced", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 21, "scenario": "S-37", "scenario_file_sha256": "094fb9ca4595f4b6fc3da5df1c9691ca1a96703a319ddf5de9eff5c4fe56c040", "seconds": 52.7, "skill_src": "external", "skill_tree_sha256": "b8f2037fce3295a35d178ee06d2003af3c0e01d438019a1cc21b9504ebd01dde", "skill_version": "1b98ba0", "timestamp_utc": "2026-12-26T17:23:25Z", "variant": "skill"} -->

**Mode:** Review, standard depth. I read only `design.md`, not any code, so "not stated" may mean undocumented rather than missing.

**Verdict: don't add the eight schools to this design yet.**
- The basic shape (one application, PostgreSQL) is right, and load isn't the problem.
- The serious flaws are child safety, access to children's data, forgeable payments, and data loss.
- R1 to R5 already affect the live school, so fix them now rather than next term.

## As-is

```text
 Parent app ──(1) order + prices, sync──▶ ┌─ Single machine ───────────┐
 Staff, from anywhere ──shared password─▶ │ API + admin + jobs         │
                                          │ PostgreSQL                 │
 Anyone ──/paid?order_id&status=ok──────▶ │ /var/backups (same disk?)  │
                                          └─┬──────────────────────────┘
                                            │ (2) all sync, inside the order request
                                            ├──▶ payment provider
                                            ├──▶ email service
                                            ├──▶ kitchen printer (before payment!)
                                            └──▶ Redis: sessions + jobs, no persistence
                                                 (its location is not stated)
```

## Numbers

Assumption A1: one order per child per day. A2: in the worst case, all orders arrive in the last 5 minutes.

```text
Average over the 30-minute rush : 5,000 / 1,800 = 2.8 orders/s
Worst case (A2)                 : 5,000 / 300 = 16.7 orders/s
If the external calls take 5 s  : 16.7 x 5 = 84 requests stuck waiting at once
```

One modest server and one database should handle this rate. The danger is a slow email service or printer tying up requests just before 08:00. The second machine is for **availability**, not capacity.

## Flaws

**Critical: fix now, for the current school**

| ID | Flaw (section) | What goes wrong | Fix |
|-|-|-|-|
| R1 | Menu allergens are cached until reinstall (6) | A recipe changes, the parent sees old allergens, and a child is harmed | Fetch the menu on opening and at checkout. Send the menu version with the order; reject outdated versions and show the change |
| R2 | `/paid` has no stated authentication (3) | Anyone who can guess an order id gets free meals | Verify the provider's signature, or query its API. Check amount, currency and order. Handle repeats safely |
| R3 | The server trusts prices from the app (3) | A modified app pays 1 cent | Accept only meal ids and quantities; take prices from the database |
| R4 | `GET /orders` states only a login check (4) | A parent changes `child_id` and sees another child's orders | Check that the parent is linked to the child on **every** read and write |
| R5 | One admin password per school, on a card, usable from anywhere (5) | Anyone who sees the card can reach names and health data. No audit trail; leavers keep access | Change the passwords and remove the cards today. Then individual accounts, MFA, roles, per-school access and an audit log |

**High: fix before the new schools join**

| ID | Flaw (section) | What goes wrong | Fix |
|-|-|-|-|
| R6 | Backups sit on the database machine; restore untested (7) | One machine failure loses everything. Even a good dump can be 24 hours old | Off-machine encrypted backups in a separate account, point-in-time recovery, and a timed restore drill |
| R7 | The second machine has no database plan (2) | If it is a copy, there are two diverging databases and jobs run twice. If it shares the first database, machine 1 is still a single point of failure | See D1 |
| R8 | Payment, email and printer run inside the request (3) | One slow service blocks ordering. A timeout leads to a retry and possibly a double charge | See D2. Add timeouts and a unique idempotency key per order attempt |
| R9 | The label prints before payment is confirmed (3) | Kitchens make unpaid meals. Later allergy changes miss the label | Print from the final paid list after closing, using current allergy notes |
| R10 | Portion count is read, then written back (3) | Two parents both read "1" and both get the last meal | Atomic update (below), plus expiry of unpaid reservations |
| R11 | Redis has no persistence (2) | A restart at 07:45 logs everyone out and loses queued jobs | Move sessions and jobs to PostgreSQL; the load is small |
| R12 | Request bodies are logged forever (7) | Logs collect children's data, allergy notes and possibly passwords | Stop logging bodies, purge old logs (backups too), and set a retention period |
| R13 | Monitoring is a phone call (7) | You learn of a failure after the 08:00 deadline | Alert on failed orders, unmatched payments, job age, printer failures, backup age and disk space |

**Undefined behaviour to settle**
- **R14, closing time:** enforce 08:00 on the server, in the school's time zone. Decide what happens to a payment started at 07:59 and confirmed at 08:02.
- **R15, money going back:** cancellations, sold-out meals, absences and refunds aren't covered.
- **R16, missed callbacks:** without reconciliation against the provider, a parent can pay and the child get no lunch.

## Corrected order flow

```text
App            API + PostgreSQL              Provider        Worker
 │ meal ids, menu version, key │                │               │
 ├────────────────────────────▶│ one transaction:               │
 │                             │  check parent-child link,      │
 │                             │  cutoff and menu version;      │
 │                             │  price from DB; reserve;       │
 │                             │  save as "unpaid"              │
 │                             ├─ start payment ▶│              │
 │◀─ hosted card form ─────────┤  (timeout, key) │              │
 │                             │◀ signed callback┤              │
 │                             │ one transaction:               │
 │                             │  mark paid + add email job ───▶│ email, with retries
 │                             │                                │
 │              after closing: reconcile payments, then final list and labels
```

```sql
UPDATE menu_portions SET remaining = remaining - 1
WHERE menu_item_id = $1 AND remaining > 0;   -- 0 rows changed = sold out
```

Release each expired reservation exactly once. If payment arrives after expiry, reserve again or refund automatically.

## Key decisions

```text
D1  Where the database runs
    Context   : a second machine is planned; the database shares machine 1 (R6, R7)
    Options   : (a) PostgreSQL stays on machine 1, machine 2 connects to it
                (b) managed PostgreSQL with standby, two stateless app servers
    Chosen    : (b)
    Because   : (a) leaves machine 1 able to stop all 9 schools; (b) fixes R6 and R7
    Gave up   : a higher monthly bill and some provider lock-in
    Revisit if: the budget rules it out -> (a), with off-site recovery and a tested
                rebuild; accept the outage risk in writing

D2  How slow work runs
    Context   : three external calls sit inside each order request (R8, R11)
    Options   : (a) persistent Redis queue  (b) jobs table in PostgreSQL
    Chosen    : (b) for email and labels; starting the payment stays in the request
    Because   : 16.7 orders/s is small, and a job commits together with its order
    Gave up   : some extra database load; you maintain the retry and cleanup logic
    Revisit if: job age stays over 60 s with healthy workers -> dedicated queue
```

## Remaining single points of failure

| Component | After the fixes | Fallback |
|-|-|-|
| App server | Two copies | Stop one during a rush-load test |
| Database | Primary and standby | Failover and restore drills |
| Payment provider | Still one | Clear error, plus an agreed "order now, pay later" rule |
| Kitchen printer or school internet | Still one per school | Send the final list to a second device; allow reprints |
| The person on call | Unknown | Written runbook and a second contact |

## What to do, in order

1. **Now:** fix R1 to R5 and stop logging bodies. Copy a backup off the machine and test restoring it. Compare past "paid" orders with the provider's records, in case R2 or R3 has been exploited.
2. **Correct ordering:** fix R8 to R10 and settle R14 to R16. Put this behind a switch so you can roll back.
3. **Infrastructure:** move the database, sessions and jobs, **then** add the second app server. Rehearse the move and do it outside ordering hours.
4. **Prove it:** add alerts. Load-test at 20 orders/s with a slow email service and printer, and test cross-parent and cross-school access.
5. **Roll out gradually:** add one school, watch a full week, then add the rest in groups.

**If time runs out, delay schools rather than skip steps 1 to 4.** The second app server is the item I'd defer first, if you accept an outage risk. Microservices, Kubernetes, Kafka and sharding aren't needed.

**Keep:** the single application, PostgreSQL, integer cents, HTTPS and the provider-hosted card form.

## Questions for you

1. **When does term start?** I assumed the date is fixed but schools can join in stages.
2. **Where is this hosted, and is there budget for a managed database?** I assumed yes; otherwise use D1's fallback.
3. **Which country's privacy rules apply?** I assumed children's allergy data needs strict protection. Have someone qualified confirm retention, consent and school contracts.
