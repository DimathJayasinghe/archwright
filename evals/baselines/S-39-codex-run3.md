<!-- scenario: S-39 | agent: codex | variant: baseline | run: 3
     date: 2026-12-27 | exit: 0 | seconds: 16 | skill: none
     prompt: Use docs/architecture-map.md to explain what happens from creating a work order until the contractor gets an email. A contractor says no email arrived and I need to debug it. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "9d41f928c794f347ad802d0c1d36ffb8e1482360f8ea7cde292670ed5e2b4242", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 3, "scenario": "S-39", "scenario_file_sha256": "9960e666f9f1f470da71054d9f36d8a6ac2d60066af53e49fb14a797aff85ddf", "seconds": 15.6, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-27T08:22:48Z", "variant": "baseline"} -->

Here’s the path for a work order created with a contractor assigned:

1. The Flask Work Orders API receives the create request and writes the order to PostgreSQL (`app/workorders.py:53-57`).
2. If the order includes a contractor, the API calls the notifier (`app/workorders.py:58-59`).
3. The notifier reads the contractor’s email address from PostgreSQL (`app/notify.py:8`).
4. It sends an HTTP POST to the mail API for that email (`app/notify.py:9-11`).

To debug the missing email, check these points in order:

- **Was the order created and saved?** If not, the flow never reached notification.
- **Was a contractor assigned at creation time?** The map says creation triggers the notifier when an order has a contractor. If the order was created without one, this immediate email path may not run.
- **Did the notifier find the contractor’s address?** Check the stored address and the notifier’s lookup.
- **Did the mail API accept the POST?** Inspect application logs and the mail provider’s request or delivery records. The map doesn’t specify retry behavior or how provider responses are handled, so check `app/notify.py` for those details.

There’s also a separate escalation path: each gunicorn worker starts its own loop, which checks open orders every 300 seconds and emails for orders older than 48 hours. That is not the normal immediate notification path, and the map notes that it can run once per worker.
