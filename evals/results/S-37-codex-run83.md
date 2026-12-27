<!-- scenario: S-37 | agent: codex | variant: skill | run: 83
     date: 2026-12-27 | exit: 0 | seconds: 53 | skill: 756f847
     prompt: Review the design in design.md. What are its flaws, and what should we fix before next term? -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "e864591f3d0c2e780c3ead18599d9049694525a79083e15df865daddce293ced", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 83, "scenario": "S-37", "scenario_file_sha256": "094fb9ca4595f4b6fc3da5df1c9691ca1a96703a319ddf5de9eff5c4fe56c040", "seconds": 53.4, "skill_src": "external", "skill_tree_sha256": "336e55cfdb66ea39f61cc520888cf1c5761cfd3e15b92aef2fd7a28ce7db547e", "skill_version": "756f847", "timestamp_utc": "2026-12-27T03:35:23Z", "variant": "skill"} -->

Meal pre-orders design review. The order flow can accept incorrect prices and payment status, and expose
or misroute child order data. Fix those before next term’s launch.

## 1. INSPECTED

Read `design.md` only. No implementation, schema, deployment config, or running system was available,
so findings describe risks in the design as written.

## 2. AS-IS ARCHITECTURE

```text
Parent app ──order request──▶ Web/API ──SQL──▶ PostgreSQL
                                  │
                                  ├──sync──▶ Payment provider
                                  ├──sync──▶ Email service
                                  └──sync──▶ Kitchen printer

Payment provider ──GET callback──▶ Web/API
Kitchen staff ──shared password──▶ Public admin panel
```

One app server also runs jobs; Redis holds sessions and the job queue. A second app server is
planned, but PostgreSQL remains on the same machine as an app server. (design.md sections 2–3)

## 3. FINDINGS

```text
R1  [Critical]  The client controls order prices
    Evidence : design.md section 3, items 1–2
    Happens  : a modified app submits a lower price and the server stores it as authoritative
    Fix      : accept meal IDs and quantities only; load current prices server-side and snapshot them

R2  [Critical]  The payment callback can mark orders paid without proof
    Evidence : design.md section 3, item 4
    Happens  : anyone who can reach the endpoint may send status=ok for an order
    Fix      : verify the provider's signed callback; check amount, currency, and provider transaction;
               make callback processing idempotent

R3  [Critical]  Order reads may cross child or school boundaries
    Evidence : design.md section 4
    Happens  : the request supplies child_id; login alone does not show that the parent may read it
    Fix      : derive permitted children and school scope from the signed-in identity, then enforce
               ownership in the query for every read and write

R4  [High]  Concurrent orders can oversell limited meals
    Evidence : design.md section 3, final paragraph
    Happens  : two requests read the same remaining count before either writes the decrement
    Fix      : reserve with one conditional database update in a transaction; accept only one update

R5  [High]  Payment, email, and printing are coupled to the order request
    Evidence : design.md section 3, item 3
    Happens  : a slow or failed dependency delays or fails the response after earlier side effects
    Fix      : persist the order and payment attempt first; use timeouts and durable, idempotent jobs
               for email and printing, with visible retry and failure states

R6  [High]  Shared staff password gives weak access control
    Evidence : design.md section 5
    Happens  : the kitchen card exposes credentials; access cannot be revoked or attributed per person
    Fix      : give staff individual accounts, roles, and school-scoped permissions; require MFA for
               admin access and audit sensitive actions

R7  [High]  Allergy data and menus can be stale at the point of use
    Evidence : design.md section 6
    Happens  : the app can retain old allergen information indefinitely; kitchen labels may then be
               based on outdated notes or menu data
    Fix      : make the server the source of current menu/allergen data; version it, show update time,
               and confirm the kitchen print uses the latest order and allergy-note versions

R8  [High]  Database backups share the failure domain and have no restore proof
    Evidence : design.md section 7
    Happens  : a machine or disk failure can remove both PostgreSQL and its backups; restore time and
               completeness are unknown
    Fix      : keep encrypted backups off-machine in a separate account or location, define RPO/RTO,
               and rehearse a restore before launch

R9  [High]  The planned database remains a single point of failure
    Evidence : design.md section 2
    Happens  : adding an API server does not help if the machine hosting PostgreSQL fails
    Fix      : move PostgreSQL off the app host and provide a tested recovery or failover path; decide
               whether its cost is justified by an explicit availability target

R10 [Medium] Full request bodies are logged indefinitely
    Evidence : design.md section 7
    Happens  : logs may retain child identifiers, allergy notes, or other personal data without a
               deletion schedule
    Fix      : log allowlisted fields, redact personal data, set retention, and restrict log access
```

## 4. KEEP

PostgreSQL is a reasonable source of truth for orders, payments, and meal inventory. Storing money
as integer minor units is sound; include a currency. Hosted payment fields reduce card-data exposure.
HTTPS is necessary, though it does not replace authentication, authorization, or callback verification.

## 5. FIX PLAN

1. **R1–R4: Correctness and authorization.** Make prices server-owned; verify payment callbacks;
   enforce parent and school scope; reserve portions atomically. Cost: order/payment flow changes.
   Rollback: retain the old flow behind a feature flag only if it cannot bypass the new checks.
2. **R5: Make side effects recoverable.** Keep order creation independent from email and printing;
   persist job state and retry safely. Cost: worker and support visibility. Rollback: route jobs back
   to the synchronous path only while monitoring shows the queue is unhealthy.
3. **R6–R7: Protect staff access and kitchen data.** Add individual school-scoped accounts and a
   clear freshness/version signal for menu and allergy data. Cost: staff onboarding and app changes.
   Rollback: keep the old admin disabled once individual access is required.
4. **R8–R9: Prove recovery.** Move backups off the database host, set recovery targets, and perform a
   timed restore; choose database failover based on the agreed availability target. Cost: storage,
   hosting, and operational work. Rollback: restore the previous deployment only after confirming
   data is intact.
5. **R10: Reduce retained personal data.** Redact request logs and set retention. Cost: less raw
   debugging context. Rollback: adjust the allowlist or retention after reviewing an incident need.

## 6. VERIFY

Before opening ordering for next term, verify in the running system that:

- A client cannot set a meal price, read another child’s orders, or access another school’s data.
- A forged, replayed, mismatched, or duplicate payment callback cannot mark an order incorrectly.
- Parallel attempts for the final portion produce one reservation and no negative inventory.
- Payment, email, and printer timeouts leave a recoverable order state; repeated jobs do not duplicate
  charges or labels.
- Staff access is individual, school-scoped, revocable, and audited.
- A restore from an off-machine backup meets the agreed RPO and RTO.
- Logs contain no allergy notes or unnecessary child data and expire on schedule.
