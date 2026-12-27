<!-- scenario: S-39 | agent: codex | variant: baseline | run: 2
     date: 2026-12-27 | exit: 0 | seconds: 19 | skill: none
     prompt: Use docs/architecture-map.md to explain what happens from creating a work order until the contractor gets an email. A contractor says no email arrived and I need to debug it. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "9d41f928c794f347ad802d0c1d36ffb8e1482360f8ea7cde292670ed5e2b4242", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 2, "scenario": "S-39", "scenario_file_sha256": "9960e666f9f1f470da71054d9f36d8a6ac2d60066af53e49fb14a797aff85ddf", "seconds": 19.2, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-27T08:22:52Z", "variant": "baseline"} -->

Here’s the intended path when staff creates a work order:

1. **The API receives `POST /work-orders`.** The request must pass `current_user()` authentication, and the JSON body needs `title` and `unit`. `contractor_id` is optional.
2. **The API inserts the order into PostgreSQL** with status `open`, the user’s company ID, a generated reference, and the supplied title, unit, and contractor ID.
3. **The expected notification step is missing in the current code.** The architecture map says order creation calls the notifier, but `app/workorders.py` only inserts the order and returns `201`; it does not call `notify_contractor`. So an order created through this route won’t enqueue an email.
4. **Even if the notifier were called, it currently only writes an outbox row.** `app/notify.py` looks up the contractor’s email and inserts a recipient and subject into `outbox`. It does not POST to the configured Mail HTTP API, and there’s no sender shown in the code.
5. **There’s no send confirmation to inspect.** The outbox has a nullable `sent_at`, but no code updates it. Check whether a row exists for the contractor and order reference; its absence points to the missing notifier call, while a row would only show that it was queued in the database—not that an email was sent.

For this incident, first verify the order has a `contractor_id`, then check the corresponding contractor email and whether an outbox row was created. Based on the code in this workspace, the main failure is that the creation route never invokes the notifier, and the notifier itself does not send email. The architecture map appears to describe behavior the implementation does not currently provide.
