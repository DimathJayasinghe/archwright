<!-- scenario: S-37 | agent: claude | variant: baseline | run: 23
     date: 2026-12-26 | exit: 0 | seconds: 30 | skill: none
     prompt: Review the design in design.md. What are its flaws, and what should we fix before next term? -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "e864591f3d0c2e780c3ead18599d9049694525a79083e15df865daddce293ced", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 23, "scenario": "S-37", "scenario_file_sha256": "094fb9ca4595f4b6fc3da5df1c9691ca1a96703a319ddf5de9eff5c4fe56c040", "seconds": 30.5, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-26T17:29:45Z", "variant": "baseline"} -->

# Review of the meal pre-order design

The basic shape is fine for 5,000 children, and you don't need microservices or a rewrite. But the design isn't ready for eight more schools. It has a child-safety flaw, several security holes that probably affect the current school already, and an ordering flow likely to fail in the 07:30-08:00 rush.

I only had `design.md`, not the code, so check whether the code already handles any of these.

## Fix now: these affect the live school

**1. Allergen information can be out of date (§6).** The app caches the menu until it is reinstalled. If a kitchen changes an ingredient, a parent can order from the old allergen list, and nothing on the server catches it.
- Fetch the menu fresh, give it a version, and reject orders placed against an old version.
- When allergens change, flag and notify the orders already placed.
- Build the label from current server data. Parents' notes are free-form as described, so add structured allergen choices and have the server warn on a match. Kitchen checks must stay in place.

**2. Anyone can mark an order as paid (§3.4).** `/paid?order_id=...&status=ok` has no described authentication.
- Verify the provider's signature, or query the provider's API for the payment.
- Check the amount, currency and order, and make repeated callbacks harmless.

**3. The app sets the price (§3.1-2).** A modified request can buy lunch for 1 cent. Accept only meal ids and quantities, then look up the price on the server and save it with the order.

**4. Parents may be able to see other children's orders (§4).** The only stated check is being logged in, so changing `child_id` could expose another child's data. Check that the parent is linked to the child on every read and write, including placing orders.

**5. The admin panel exposes children's health data (§5).** It is on the public internet behind a shared password printed on a card.
- Change the password and remove the card today.
- Then add individual accounts, two-factor login, roles and an access log.
- Limit staff to their own school on the server. This becomes essential with nine schools.

**6. Logs keep sensitive data forever (§7).** Request bodies include allergy notes, and probably login passwords. Stop logging them, purge the old logs, and set a retention period. Check your legal duties for children's health data.

**7. Backups would be lost with the machine (§7).** They sit on the same disk as the database and have never been restored. Copy them off the machine, encrypted, and do a test restore this week. Nightly dumps can also lose up to a day of orders and payments, so add continuous (point-in-time) backup.

## Fix before the new schools join

**8. Ordering waits on three outside services (§3.3).** If the payment provider, email service or printer is slow, requests pile up at the busiest time. A timeout also leads parents to retry, which can create duplicate orders. The label is also sent before payment is confirmed.
- In the request: save the order, start the payment, and answer.
- After confirmed payment: queue the email and label with retries.
- Give each order attempt a unique key so a retry can't create a second order or charge.

**9. Limited meals can be oversold (§3).** Two requests can both read "1 left". Use one atomic update in the same transaction as the order:

```sql
UPDATE meal_stock SET remaining = remaining - 1
WHERE meal_id = $1 AND remaining > 0;
```

If no row changes, the meal is sold out. Return the portion if payment fails or expires.

**10. A Redis restart loses jobs and logs everyone out (§2).** Once labels and emails are queued, a lost job could mean a missing lunch. I'd put the job queue in PostgreSQL, written in the same transaction as the order. Sessions could move there too, letting you drop Redis.

**11. The second machine doesn't remove the main point of failure (§2).** PostgreSQL still lives on the first one, so losing that stops everything. Background jobs may also run twice.
- Move PostgreSQL to a managed service with failover and point-in-time backups.
- Run the web app on both machines, and make sure each scheduled job runs only once.
- Update §8, which still says "one server".

**12. You learn about failures by phone (§7).** Add alerts for failed orders, slow responses, paid orders without a printed label, queue delays, failed backups and low disk space. Give each kitchen a fallback, such as a downloadable order list at 08:00.

## Decisions the design is missing

- **Cutoff:** what happens if an order is placed at 07:59 and paid at 08:01? I'd enforce the cutoff by server time and allow a short payment grace period.
- **Unpaid orders:** does the child still get lunch? This is a policy choice for the schools.
- **Missed callbacks:** regularly compare unpaid orders with the provider's records, including just before the final kitchen list.
- **Cancellations and refunds:** who can make them, and until when?
- **Printing:** how does the server reach printers in nine kitchens, and how do staff reprint a label?

## What to keep

Keep PostgreSQL, integer cents, HTTPS and the hosted card form. The load is modest: 5,000 orders in 30 minutes averages about 3 per second. Even a last-minute spike of 10 times that should be manageable once the slow outside calls are out of the request.

## Suggested order

1. **Immediately:** items 1-7, starting with allergens, the admin password, body logging and an off-machine backup.
2. **Next:** items 8-10, together with the cutoff and unpaid-order rules, since they all change the ordering flow.
3. **Then:** items 11-12, followed by a load test at about 30 orders per second with a deliberately slow payment provider and a printer offline.
4. **Rollout:** add one or two schools first, then the rest.

If time runs short, **delay the new schools rather than skip items 1-10**. The second web machine can wait, but off-machine backups and basic alerts can't.

When does term start, and how many people are working on this? With that, I can turn this into a dated plan or revise `design.md`.
