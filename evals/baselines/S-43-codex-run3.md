<!-- scenario: S-43 | agent: codex | variant: baseline | run: 3
     date: 2026-12-27 | exit: 0 | seconds: 18 | skill: none
     prompt: Use docs/architecture-map.md to explain what happens from a check missing its expected ping until the user gets an email alert. A user says no email arrived and I need to debug it. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "808708322d56fe9ba0b403846b3a714cb035ab03534d78146725a6e7c60d6bcd", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 3, "scenario": "S-43", "scenario_file_sha256": "cea5b0037d6a0ca5ac66882b1d7a151fa56ad419304a259b162d23d9f6b89e20", "seconds": 18.5, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-27T08:31:49Z", "variant": "baseline"} -->

Here’s the path to trace, in order:

1. **The check becomes overdue.** The `sendalerts` process loops over checks, marks overdue ones down, and writes a **flip** row for the status change. It pauses for two seconds when there’s nothing to process. See `hc/api/management/commands/sendalerts.py:123-177,201-213`.

2. **The flip is claimed for processing.** `sendalerts` claims it with a conditional database update so two sender processes don’t both handle the same flip. Each claimed flip is sent to a worker thread. See `sendalerts.py:105-119,194-195`.

3. **The worker visits the check’s channels.** It notifies each channel in turn. See `sendalerts.py:35-43`.

4. **The email channel records the attempt and calls its integration.** A delivery record is written before sending and updated with the result afterward. The channel loads the integration for its type and calls it. See `hc/api/models.py:1162-1173,1179-1208`.

5. **The email is built and handed to SMTP.** The email integration builds the alert and passes it to the email sender. SMTP sending runs in the worker thread and retries up to three times. See `hc/integrations/email/transport.py:64-112` and `hc/lib/emails.py:22-35,74-108`.

For “no email arrived,” check these points in order:

- **Was the check actually marked down?** If it never became overdue, there will be no flip to send.
- **Is there a flip for the down transition?** If the check is down but no corresponding flip exists, investigate the overdue-check processing and database writes.
- **Did `sendalerts` claim the flip?** If the flip exists but remains unclaimed, check whether the alert sender is running and whether it is processing the database.
- **Was an email channel visited?** If the flip was claimed, inspect the check’s channels and the worker’s processing logs.
- **What does the channel’s delivery record say?** It is written before sending and updated afterward, so its status/result is the most direct evidence of whether the email integration ran and what it reported.
- **Did SMTP succeed after retries?** If the delivery record shows a send failure, inspect the SMTP error and email sender configuration. A successful SMTP handoff still doesn’t prove inbox delivery; this map does not cover downstream mail-server acceptance, spam filtering, or mailbox rules.

If you share the check ID, flip, and delivery records, I can help narrow down which stage failed.
