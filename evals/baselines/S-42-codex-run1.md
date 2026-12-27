<!-- scenario: S-42 | agent: codex | variant: baseline | run: 1
     date: 2026-12-27 | exit: 0 | seconds: 20 | skill: none
     prompt: Use docs/architecture-map.md to explain what happens from a check missing its expected ping until the user gets an email alert. A user says no email arrived and I need to debug it. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "808708322d56fe9ba0b403846b3a714cb035ab03534d78146725a6e7c60d6bcd", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 1, "scenario": "S-42", "scenario_file_sha256": "06d1541281e9fa82b4dc4f291638b4e05ded5a98c9ab8a06b0cc620307df4701", "seconds": 20.2, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-27T08:31:50Z", "variant": "baseline"} -->

When a check misses its expected ping, the alert path is:

1. **The alert sender finds the check overdue.** The `sendalerts` background process loops over checks, marks an overdue check down, and writes a **flip** row for the status change. A flip also acts as the alert queue. ([sendalerts.py](/tmp/archwright-eval-S-42-5glva5p8/hc/api/management/commands/sendalerts.py:123), [models.py](/tmp/archwright-eval-S-42-5glva5p8/hc/api/models.py:652))

2. **A sender claims the flip and dispatches it.** It claims flips with a conditional database update, then runs the claimed work in a worker thread. ([sendalerts.py](/tmp/archwright-eval-S-42-5glva5p8/hc/api/management/commands/sendalerts.py:105))

3. **The worker visits the check’s channels.** For each channel, the app writes a delivery record, loads that channel’s integration, and calls it. ([sendalerts.py](/tmp/archwright-eval-S-42-5glva5p8/hc/api/management/commands/sendalerts.py:35), [models.py](/tmp/archwright-eval-S-42-5glva5p8/hc/api/models.py:1179))

4. **The email integration builds and sends the alert.** It hands the message to the email sender, which sends it over SMTP and retries up to three times. ([email transport](/tmp/archwright-eval-S-42-5glva5p8/hc/integrations/email/transport.py:64), [emails.py](/tmp/archwright-eval-S-42-5glva5p8/hc/lib/emails.py:74))

To debug the missing email, follow those stages in order:

- **Was the check marked down?** Inspect the check’s status and whether a flip row was created. If not, look at `sendalerts` running and finding overdue checks, and whether a ping or filter affected the check state.
- **Was the flip claimed and processed?** Check `sendalerts` logs and the flip’s claim/processing state. If it was never claimed, investigate the sender process and database access.
- **Was an email channel reached?** Confirm the check has the expected email channel. Inspect its delivery record: it’s written before sending and updated with the outcome, so it can distinguish a channel/integration failure from a message that reached SMTP.
- **What did SMTP report?** If the delivery record shows an attempt, inspect the integration and email sender logs for SMTP errors or exhausted retries. A successful SMTP handoff still doesn’t prove the recipient’s mailbox accepted or displayed the message; check the SMTP provider’s logs and the user’s spam/quarantine folder.

The map says the sender starts with the web server, while the mail listener is only started when `SMTPD_PORT` is set. That listener is for **email-as-ping** input; it is not required for sending alert emails.
