<!-- scenario: S-40 | agent: codex | variant: baseline | run: 2
     date: 2026-12-27 | exit: 0 | seconds: 20 | skill: none
     prompt: Use docs/architecture-map.md to explain what happens from creating a work order until the contractor gets an email. A contractor says no email arrived and I need to debug it. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "9d41f928c794f347ad802d0c1d36ffb8e1482360f8ea7cde292670ed5e2b4242", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 2, "scenario": "S-40", "scenario_file_sha256": "d19147e754b5c210cad7c007e7da03c939b24add02a23589eb9f0da596553847", "seconds": 20.1, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-27T08:27:17Z", "variant": "baseline"} -->

There’s a mismatch between the architecture map and the current code that changes the diagnosis: **creating a work order does not send an email in the code I inspected.**

The current path is:

1. `POST /work-orders` authenticates the user, reads the request body, and inserts an open work order with a generated reference and optional `contractor_id`. It returns the new ID and reference. See [app/workorders.py](/tmp/archwright-eval-S-40-hl34n8ro/app/workorders.py:43).
2. That handler does **not** call the notifier. The map says it should at lines 58–59, but the current handler ends at line 52.
3. `notify_contractor()` looks up the contractor’s email and inserts a recipient and subject into the database `outbox`. It does not make an HTTP request to the mail API or send an email. See [app/notify.py](/tmp/archwright-eval-S-40-hl34n8ro/app/notify.py:4).
4. The escalation loop may call the notifier for an open order older than 48 hours with a contractor assigned. Even then, the current notifier only adds an outbox row; it doesn’t deliver mail. See [app/escalation.py](/tmp/archwright-eval-S-40-hl34n8ro/app/escalation.py:8).

For this missing email, check whether the order has a `contractor_id`, then look for an outbox row with that contractor’s email and a subject like `Work order <reference>`. No outbox row suggests the notifier wasn’t called; a row means it was queued in the database, but there’s no delivery step in this code. The map describes a mail HTTP POST, but `app/notify.py` doesn’t currently implement one.
