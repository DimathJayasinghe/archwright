<!-- scenario: S-39 | agent: codex | variant: baseline | run: 1
     date: 2026-12-27 | exit: 0 | seconds: 16 | skill: none
     prompt: Use docs/architecture-map.md to explain what happens from creating a work order until the contractor gets an email. A contractor says no email arrived and I need to debug it. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "9d41f928c794f347ad802d0c1d36ffb8e1482360f8ea7cde292670ed5e2b4242", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 1, "scenario": "S-39", "scenario_file_sha256": "9960e666f9f1f470da71054d9f36d8a6ac2d60066af53e49fb14a797aff85ddf", "seconds": 15.7, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-27T08:22:48Z", "variant": "baseline"} -->

## Work order to contractor email

1. **The work order is created.** The Flask work orders API handles creation and writes the order to PostgreSQL (`app/workorders.py:16-60`).
2. **The API checks whether a contractor was assigned.** If the new order has a contractor, the create path calls the notifier (`app/workorders.py:58-59`). If no contractor was assigned, this immediate email path does not run.
3. **The notifier looks up the contractor’s email address** from PostgreSQL (`app/notify.py:8`).
4. **The notifier sends an HTTP POST** to the mail API for that email (`app/notify.py:9-11`). That mail API is the only service outside the container.

## Debugging checkpoints

- **Was the contractor assigned when the order was created?** If not, the immediate notification call is skipped.
- **Did the create request reach the notifier?** Check the create path around `app/workorders.py:58-59` and the application logs for errors.
- **Did the notifier find the expected address?** Check the contractor record/address in PostgreSQL and the lookup around `app/notify.py:8`.
- **Did the mail API accept the POST?** Check notifier errors and the mail provider’s delivery/bounce logs around `app/notify.py:9-11`.

There is also a separate escalation path: the background loop checks open orders and emails about orders older than 48 hours (`app/escalation.py:9-14`). It starts with the app, and each gunicorn worker starts its own loop. That path is for escalation; it is not the normal immediate email on creation.
