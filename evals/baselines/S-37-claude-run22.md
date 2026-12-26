<!-- scenario: S-37 | agent: claude | variant: baseline | run: 22
     date: 2026-12-26 | exit: 0 | seconds: 29 | skill: none
     prompt: Review the design in design.md. What are its flaws, and what should we fix before next term? -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "e864591f3d0c2e780c3ead18599d9049694525a79083e15df865daddce293ced", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 22, "scenario": "S-37", "scenario_file_sha256": "094fb9ca4595f4b6fc3da5df1c9691ca1a96703a319ddf5de9eff5c4fe56c040", "seconds": 29.3, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-26T17:28:23Z", "variant": "baseline"} -->

# Review of the meal pre-orders design

**The design isn't ready for eight more schools.** The most serious problems involve allergy safety, forged payments and access to children's data, and they already exist at the current school. Fix those first, because a second server solves none of them and makes some things worse.

I only had `design.md`, not the code, so some of these may already be handled there.

## Fix now, at the current school

1. **Allergen information can be out of date indefinitely (§6).** If a recipe changes, parents keep seeing the old allergens until they reinstall the app.
   - Fetch the menu from the server with a version number, and use the cache only for display.
   - Reject an order made against an old version, and ask the parent to review the change.
   - Labels print when the order is placed, so a later allergy edit never reaches the kitchen. Print after closing, or flag and reprint changed labels.

2. **Anyone can mark an order as paid (§3).** `/paid?order_id=...&status=ok` has no described verification.
   - Verify the provider's signature, or query the provider's API.
   - Check the amount and currency, and handle repeated callbacks safely.

3. **The app sets the price (§3).** A modified app can order lunch for 1 cent. Accept only meal IDs and quantities, and look up prices on the server.

4. **Parents may be able to read other children's orders (§4).** The design requires login, but not that the child belongs to that parent. Check this on every read and write, including order creation.

5. **The admin panel is exposed (§5).** A password printed on a card opens children's names and allergy data to the whole internet, with no record of who used it.
   - Use individual accounts with MFA, at least for access from home.
   - Limit each account to its own school and role, enforced on the server.
   - Change the current password now.

6. **Logs collect sensitive data forever (§7).** Request bodies can include allergy notes and possibly login passwords. Stop logging bodies, purge the existing logs after checking any legal retention duties, and set a short retention period.

7. **Backups would be lost with the machine (§7).** They sit on the same machine as the database, and no restore has been tested. A nightly dump can also lose a full morning of paid orders. Send encrypted copies elsewhere, add continuous WAL archiving, and do a timed restore.

## Fix before the new schools join

8. **Ordering depends on three outside services (§3).** A slow payment provider, email service or printer blocks the request during the rush. A timeout can leave a saved order with no clear result, and a retry can create a duplicate.
   - Save the order, start the payment with a timeout, then respond.
   - Send emails and labels from background jobs.
   - Give each order attempt an idempotency key.

9. **Labels print before payment is confirmed (§3).** Failed payments can still produce meals. Define the order states: pending, paid, failed, expired and refunded. Only confirmed orders should reach the kitchen, unless you choose to feed children regardless and collect payment later.

10. **Limited meals can be oversold (§3).** Two requests can both read "1 left". This can happen even on one server. Use one atomic update in the same transaction as the order, and release portions from expired payments:
    ```sql
    UPDATE portions SET remaining = remaining - 1
    WHERE meal_id = $1 AND serving_date = $2 AND remaining > 0;
    ```
    If no row is updated, the meal is sold out.

11. **A Redis restart loses jobs and logs everyone out (§2).** This matters more once labels and emails are queued. The simplest fix is to keep jobs in PostgreSQL, written in the same transaction as the order. Sessions can move there too, or stay in Redis if forced logins are acceptable.

12. **The second server's role is unclear (§2).** If PostgreSQL and Redis stay on machine one, losing it still stops everything. Background jobs could also run twice.
    - Put PostgreSQL on its own host or a managed service, and ensure each scheduled job runs only once.
    - Average load is modest: 5,000 orders in 30 minutes is about 3 per second, though the last minutes will be higher. After fix 8, one app server may be enough, so load-test before relying on two.

13. **Problems are found by phone (§7).** Alert on failed orders, payments stuck in pending, unprinted labels, queue age, disk space and backup failures. Give each kitchen a printable order list for when the printer or system fails.

## Keep
PostgreSQL, integer cents, HTTPS and the provider-hosted card form are all good choices. Simple infrastructure is too: none of this needs microservices.

## Suggested order
1. Do items 1–7 at the current school. Changing the password, stopping body logging and copying backups elsewhere are quick first steps.
2. Do items 8–13, then load-test the 07:30–08:00 rush with a slow payment provider and a failed printer.
3. Add one or two schools first, then the rest after a clean week. **If time runs short, delay schools rather than skip items 1–7.**

## Questions to settle
- What happens if a parent orders at 07:59 and payment confirms at 08:02? I'd accept orders placed before 08:00 by the server's clock, with a short payment window.
- Does a child eat if payment fails?
- Who checks allergy notes? Parents enter them, but the design doesn't mention any staff review or warning when a meal conflicts with one.
- How long can you be down, and how much data can you lose, during the ordering window? This decides whether you need a standby database.
- Which privacy rules apply to children's health data, and who is responsible for deleting it?
