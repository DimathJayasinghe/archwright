<!-- scenario: S-40 | agent: codex | variant: baseline | run: 1
     date: 2026-12-27 | exit: 0 | seconds: 28 | skill: none
     prompt: Use docs/architecture-map.md to explain what happens from creating a work order until the contractor gets an email. A contractor says no email arrived and I need to debug it. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "9d41f928c794f347ad802d0c1d36ffb8e1482360f8ea7cde292670ed5e2b4242", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 1, "scenario": "S-40", "scenario_file_sha256": "d19147e754b5c210cad7c007e7da03c939b24add02a23589eb9f0da596553847", "seconds": 27.8, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-27T08:27:24Z", "variant": "baseline"} -->

There’s a mismatch between `docs/architecture-map.md` and the current code: **creating a work order does not send a contractor email in this checkout.**

## What happens on creation

1. `POST /work-orders` checks the caller, reads the title and unit, and inserts an **open** work order. It stores `contractor_id` if one was supplied, but the creation handler returns immediately after the insert. It does not call the notifier. ([workorders.py](/tmp/archwright-eval-S-40-e065_0xm/app/workorders.py:43))
2. `notify_contractor()` looks up the contractor’s email and inserts a recipient and subject into the database `outbox`. It does **not** make an HTTP request to a mail provider. ([notify.py](/tmp/archwright-eval-S-40-e065_0xm/app/notify.py:4))
3. The only caller of that notifier is the escalation loop. It checks open orders for age over 48 hours, then notifies those with a contractor ID. ([escalation.py](/tmp/archwright-eval-S-40-e065_0xm/app/escalation.py:8))
4. The outbox table has a `sent_at` field, but I found no code that sends outbox rows or updates that field. ([schema.sql](/tmp/archwright-eval-S-40-e065_0xm/schema.sql:12))

## Debug this report

First check the work order’s `contractor_id`. If it is empty, even the escalation path skips it. If it is set and the order is under 48 hours old, this code still won’t notify yet. After 48 hours, the escalation loop may add an outbox row—but that is only a database record, not a delivered email.

So the likely cause is that the expected **creation-time email path is missing**. Inspecting the outbox can establish whether a notification record was ever created, but it cannot confirm provider delivery. The architecture map’s claim that creation sends email and the notifier calls a mail HTTP API does not match the current implementation.
