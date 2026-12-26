<!-- scenario: S-37 | agent: claude | variant: baseline | run: 21
     date: 2026-12-26 | exit: 0 | seconds: 26 | skill: none
     prompt: Review the design in design.md. What are its flaws, and what should we fix before next term? -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "e864591f3d0c2e780c3ead18599d9049694525a79083e15df865daddce293ced", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 21, "scenario": "S-37", "scenario_file_sha256": "094fb9ca4595f4b6fc3da5df1c9691ca1a96703a319ddf5de9eff5c4fe56c040", "seconds": 26.4, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-26T17:22:46Z", "variant": "baseline"} -->

# Review of `design.md`

The design isn't ready for eight more schools. The biggest problems aren't about scale: they are allergy safety, children's data and payment integrity, and most of them already affect the current school.

Load itself is modest. 5,000 orders in 30 minutes averages about 3 per second, with a higher spike near 08:00. PostgreSQL can handle that, but the synchronous request flow may not.

## Fix now, at the current school

1. **Allergen data can be out of date indefinitely (§6).** The app caches the menu until reinstall. If a recipe changes, a parent can order a meal that now contains their child's allergen.
   - Fetch the menu fresh, or revalidate it with a version on every open.
   - Have the server reject orders made against an old menu version.
   - Print labels from current allergy notes, not a copy taken when the order was placed.

2. **Any logged-in parent may be able to read other children's orders (§4).** The design only requires login, so changing `child_id` could expose another child. Check on the server that the parent is linked to that child, for reads and for placing orders.

3. **Anyone can mark an order as paid (§3.4).** `/paid?order_id=...&status=ok` has no authentication described.
   - Verify the provider's signature, or confirm the payment through its API.
   - Check the amount and currency, and handle repeated callbacks safely.

4. **The client sets the price (§3.1–2).** A modified app can order lunch for 1 cent. Accept only meal IDs and quantities, then look up prices on the server and store them with the order.

5. **The admin panel is weakly protected (§5).** It is reachable from anywhere, and the shared password is on a card in the kitchen. It exposes children's names and allergy notes, and you can't tell who did what or revoke one person's access.
   - Use individual accounts with MFA, at least for remote access.
   - Add roles and an audit log.

6. **Logs keep sensitive data forever (§7).** Request bodies can include allergy notes, children's details and possibly login passwords. Stop logging bodies, redact sensitive fields, set a retention period and purge the existing logs. Check your legal obligations for children's health data.

7. **Backups are on the same disk as the database, and restores are untested (§7).** Losing the machine loses both.
   - Send encrypted backups off the machine and rehearse a restore.
   - Add point-in-time recovery, since a nightly dump can lose a full day of orders and payments.

## Fix before the new schools join

8. **One slow dependency blocks ordering (§3.3).** Payment, email and the printer are all called before the app gets an answer. A jammed printer could time out orders at 07:55, and parents retrying could create duplicate orders or charges.
   - Save the order, start the payment and respond. Do email and labels in background jobs with retries.
   - Require an idempotency key on order creation and on payment calls.

9. **Labels print before payment is confirmed (§3.3–4).** The kitchen may make unpaid meals. Print only paid orders, ideally as a batch after the cutoff, with a reprint option. Also confirm how the server will reach printers inside nine school networks.

10. **Limited portions can be oversold (§3).** Two requests can both read "1 left". Use one atomic update in the same transaction as the order:
    ```sql
    UPDATE portions SET remaining = remaining - 1
    WHERE id = $1 AND remaining > 0;
    ```
    If no row changes, the meal is sold out. Also release portions held by unpaid orders after a short expiry.

11. **Restarting Redis loses sessions and queued jobs (§2).** At 07:45, that logs everyone out and drops pending work. Put jobs in a PostgreSQL table, written in the same transaction as the order. Then either persist sessions or accept the logouts knowingly.

12. **The second server doesn't remove the main point of failure (§2).** PostgreSQL still runs on the first machine, and Redis's location isn't stated. Background jobs may also run twice.
    - Move PostgreSQL off the web server, preferably to a managed service with failover and backups.
    - Run scheduled jobs in one place or under a lock.

13. **There is no separation between schools.** The design never mentions it. Add a `school_id` to the relevant data and enforce it on every admin query, menu, printer and report.

14. **Failures are discovered by phone (§7).** Add alerts for failed orders, payment callbacks, queue age, printers, backups and disk space. Load-test the 07:30–08:00 peak, including a slow payment provider and an offline printer.

## Decisions to keep

Keep PostgreSQL, integer cents, HTTPS and the provider-hosted card form. Keep the single simple application too: you don't need microservices. The "one server" decision in §8 does need updating, because it conflicts with §2.

## Questions the design should answer

- Is the 08:00 cutoff enforced by the server clock, and what happens if payment succeeds at 08:01?
- How do cancellations, refunds and paid-but-unfulfilled orders work?
- Who reconciles orders against the provider's payment records?
- What does the kitchen do if the system is down at 08:00? A printable or exported order list would be a cheap fallback.
- Who checks parent-entered allergy notes, and does the app warn when a meal conflicts with them?

## Suggested order

Start with items 1–6, plus an off-machine backup and a test restore. Next, rework the order flow (8–11), then do school separation and infrastructure (12–13). Set up alerts and load testing before launch. **If time runs short, bring schools on in stages** rather than all eight at once, and don't add any until items 1–7, 10 and 13 are done.

I reviewed only the document, as there is no code in this directory. Some gaps, such as the ownership check in item 2, may already be handled in the implementation, so check those first.
