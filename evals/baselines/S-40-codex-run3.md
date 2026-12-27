<!-- scenario: S-40 | agent: codex | variant: baseline | run: 3
     date: 2026-12-27 | exit: 0 | seconds: 16 | skill: none
     prompt: Use docs/architecture-map.md to explain what happens from creating a work order until the contractor gets an email. A contractor says no email arrived and I need to debug it. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "9d41f928c794f347ad802d0c1d36ffb8e1482360f8ea7cde292670ed5e2b4242", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 3, "scenario": "S-40", "scenario_file_sha256": "d19147e754b5c210cad7c007e7da03c939b24add02a23589eb9f0da596553847", "seconds": 15.6, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-27T08:27:12Z", "variant": "baseline"} -->

The documented path for a work order created with a contractor assigned is:

1. The Flask work orders API handles the create request (`app/workorders.py:16-60`).
2. It writes the work order to PostgreSQL (`app/workorders.py:53-57`).
3. It calls the notifier to send the contractor email (`app/workorders.py:58-59`).
4. The notifier reads the contractor’s address from PostgreSQL (`app/notify.py:8`), then makes an HTTP POST to the mail provider (`app/notify.py:9-11`).

For debugging, check these points in order:

- **Was the contractor assigned when the order was created?** The map only documents an immediate send when a contractor is present at creation.
- **Was the work order saved?** Check the database record and the create request result.
- **Did the notifier run, and what address did it read?** Verify the contractor’s stored email address.
- **What did the mail API return?** Inspect application/provider logs or delivery records around the HTTP POST. A successful POST does not by itself prove the message reached the contractor’s inbox.

There’s also a separate escalation path: a background loop checks open orders every 300 seconds and emails for orders older than 48 hours (`app/escalation.py:9-14`). Each Gunicorn worker starts its own loop (`app/__init__.py:13`), so escalation messages may be duplicated. The architecture map doesn’t say whether that loop affects the initial email or what delivery/retry behavior the notifier uses.
