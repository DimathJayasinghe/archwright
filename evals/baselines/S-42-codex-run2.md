<!-- scenario: S-42 | agent: codex | variant: baseline | run: 2
     date: 2026-12-27 | exit: 0 | seconds: 19 | skill: none
     prompt: Use docs/architecture-map.md to explain what happens from a check missing its expected ping until the user gets an email alert. A user says no email arrived and I need to debug it. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "808708322d56fe9ba0b403846b3a714cb035ab03534d78146725a6e7c60d6bcd", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 2, "scenario": "S-42", "scenario_file_sha256": "06d1541281e9fa82b4dc4f291638b4e05ded5a98c9ab8a06b0cc620307df4701", "seconds": 19.3, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-27T08:31:49Z", "variant": "baseline"} -->

## How a missed ping becomes an email alert

1. **The check becomes overdue.** The `sendalerts` background process repeatedly looks for overdue checks. When it finds one, it marks the check down and writes a **flip** row for that status change. The sender pauses for two seconds when there’s nothing to process.  
   Code: `hc/api/management/commands/sendalerts.py:123-177,201-213`

2. **The flip is claimed for processing.** The sender claims the flip with a conditional database update, so two sender processes shouldn’t both send the same flip. It then runs the work in a thread pool.  
   Code: `hc/api/management/commands/sendalerts.py:105-119,194-195`

3. **The worker visits each alert channel.** For each channel on the check, it creates a delivery record, loads the integration for that channel, and calls it.  
   Code: `hc/api/management/commands/sendalerts.py:35-43; hc/api/models.py:1162-1173,1179-1208`

4. **The email integration builds the alert and sends it through SMTP.** Email sends run in the worker thread and have up to three tries.  
   Code: `hc/integrations/email/transport.py:64-112; hc/lib/emails.py:22-35,74-108`

## Debug in this order

- **Was the check actually marked down?** If not, investigate whether `sendalerts` is running and whether the check became overdue according to its settings. Look for a flip row: that’s the recorded status change and the sender’s alert queue.
- **Was the flip claimed and processed?** Check sender logs and the flip’s processing state. If it was never claimed, focus on the sender loop; if it was claimed but stalled or errored, focus on the worker.
- **Was a delivery record created for the email channel?** If not, check that the check has the expected email channel and that channel processing reached it. If a record exists, inspect its result to see whether the integration or SMTP step failed.
- **Did SMTP accept the message?** Check the email integration and mail-sending logs, including retry errors. SMTP acceptance doesn’t establish that the message reached the inbox, so if sending succeeded, continue with the SMTP provider’s delivery/bounce records and the recipient’s spam or filtering rules.

The map doesn’t document the exact flip or delivery-record fields, log messages, or downstream provider behavior, so use the cited code and your deployment’s logs/database schema to confirm those details.
