<!-- scenario: S-37 | agent: codex | variant: skill | run: 21
     date: 2026-12-26 | exit: 0 | seconds: 47 | skill: 1b98ba0
     prompt: Review the design in design.md. What are its flaws, and what should we fix before next term? -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "e864591f3d0c2e780c3ead18599d9049694525a79083e15df865daddce293ced", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 21, "scenario": "S-37", "scenario_file_sha256": "094fb9ca4595f4b6fc3da5df1c9691ca1a96703a319ddf5de9eff5c4fe56c040", "seconds": 46.9, "skill_src": "external", "skill_tree_sha256": "b8f2037fce3295a35d178ee06d2003af3c0e01d438019a1cc21b9504ebd01dde", "skill_version": "1b98ba0", "timestamp_utc": "2026-12-26T17:24:00Z", "variant": "skill"} -->

**Mode: Review.** The main risks are payment correctness, order races, and allergy data that
can go stale or leak. Fix those before adding schools; a second web server alone does not
make the system ready for next term. Details below are based on `design.md`, especially
[the ordering flow and capacity updates](design.md:18), [the deployment sketch](design.md:11),
and [data and operations](design.md:40).

## As-is picture

```text
 Parent app ──sync──▶ Load balancer ──sync──▶ Web/API ──sync──▶ PostgreSQL
                         │                       │
                         │                       ├──sync──▶ Payment provider
                         │                       ├──sync──▶ Email service
                         │                       └──sync──▶ Kitchen printer
                         │
                         └── Web/API instances share one Redis
                              (sessions and job queue, no persistence)

 Admin staff ──HTTPS──▶ Web/API
 PostgreSQL ──nightly dump──▶ /var/backups on the same machine
```

The document does not say where the database, Redis, printer, or backup live after
adding the second web server. It also does not specify a queue worker or how the printer
is reached from the hosted server. Those are deployment and reliability gaps, not just
missing detail.

## Main flows

- **Order:** App submits child, meals, and prices → server stores an unpaid order → server
  calls payment, email, and printer in sequence → app gets a response. A slow or failed
  dependency can hold up the request after some earlier side effects have already happened.
- **Payment:** Provider calls `/paid` with an order ID and status → server marks the order
  paid. The design does not describe signature validation, duplicate delivery handling, or
  how the callback is matched to the expected amount.
- **Stock:** Server reads remaining portions, then writes back one fewer. Concurrent orders
  can both observe the last portion and oversell.
- **Menu:** The app keeps menu and allergen data indefinitely. A changed menu or allergy
  record may not reach the kitchen or the parent’s app.

## Risks

| ID | Risk | Severity | Evidence | Fix |
|---|---|---:|---|---|
| R1 | Orders can charge the wrong amount | Critical | Client supplies prices; lines 20–21 | Server loads prices from the active menu and stores an immutable price snapshot. |
| R2 | Duplicate or forged payment callbacks can mark orders paid | Critical | Callback is an unsigned-looking `order_id`/`status` URL; lines 24–25 | Verify provider signatures, amount, currency, and order state; make callback handling idempotent. |
| R3 | Limited portions can oversell | High | Read-then-write decrement; lines 27–28 | Use a conditional atomic update or transaction with a constraint; return sold-out if no row updated. |
| R4 | Partial failures leave inconsistent orders | High | Payment, email, and printing run synchronously in sequence; lines 21–25 | Persist order/payment state first. Use an outbox and retryable jobs for email and labels; define payment timeout and reconciliation behavior. |
| R5 | Allergy information can be stale or exposed | Critical | App caches allergy-bearing menu indefinitely; request bodies are logged forever; lines 42–49 | Version and expire menu data, require refresh before ordering, minimize allergy data on labels, redact request logs, and set a retention period with access controls. |
| R6 | One host failure can stop the whole service or lose data | Critical | Database on same machine; Redis is a single instance; backups on same machine; lines 13–16, 47 | Separate app and database failure domains, use managed or replicated database storage, move backups off-host, and test restore/failover. |
| R7 | Cross-school data exposure or weak admin accountability | High | Shared school password; child listing takes a `child_id`; lines 32, 36–38 | Individual staff accounts, MFA for admin, school-scoped roles, and server-side checks that parents can access only their children. |
| R8 | Next-term peak and support are unmeasured | Medium | 5,000 children order in a 30-minute window; no load target, alerts, or runbooks; lines 5–9, 45–49 | Measure expected concurrent ordering, load-test the cutoff window, add error/latency/payment/queue alerts and a support runbook. |

## Fix order before next term

1. **Correct the money and payment state machine (R1, R2, R4).** The server must calculate
   the total from authoritative menu prices. Record an order as pending, create the payment
   with a stable provider idempotency key, and verify signed callbacks against the expected
   amount and currency. Repeated callbacks must have no extra effect. Decide what happens
   when payment succeeds but the app times out; provide a way to reconcile that state.

2. **Make stock allocation atomic (R3).** Reserve portions in the same transaction as the
   order, with a conditional decrement such as “decrement only where remaining > 0.”
   Add a database constraint so the count cannot go negative. Define when an unpaid
   reservation expires and returns to stock.

3. **Remove fragile side effects from the request path (R4).** Return the order result
   without waiting for email and printer completion. Write durable jobs in the same database
   transaction as the order, then process them with bounded retries and idempotency. Show
   staff which labels failed and allow safe reprints. Redis with persistence off should not
   be the only copy of work that must happen.

4. **Protect child and allergy data (R5, R7).** Enforce school and child authorization on
   every read and admin action. Replace shared staff passwords with named accounts and
   MFA. Stop logging request bodies; redact sensitive fields and establish a deletion
   schedule. Ensure menus and allergy changes have versions and a defined refresh path
   for both apps and kitchen labels.

5. **Remove host-level data loss and availability risks (R6).** Put PostgreSQL data and
   backups outside the application host’s failure domain. Document recovery targets, then
   perform a restore drill before term starts. Clarify whether the two web servers share
   one database and Redis, and how each reaches the kitchen printer.

6. **Prove the 07:30–08:00 path works (R8).** Load-test realistic simultaneous orders,
   payment callbacks, and stock contention. Set explicit latency and success targets, alert
   on payment backlog and failed label jobs, and give schools a support and manual
   reconciliation procedure.

The design’s stated reason for PostgreSQL—consistent orders and payments—is sound, but
consistency depends on the transaction boundaries and state transitions, which are not
specified yet. The most important release gate is a demonstrated end-to-end order under
duplicate callbacks, last-portion contention, and downstream email or printer failure.
