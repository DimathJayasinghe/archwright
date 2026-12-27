<!-- scenario: S-43 | agent: codex | variant: baseline | run: 2
     date: 2026-12-27 | exit: 0 | seconds: 20 | skill: none
     prompt: Use docs/architecture-map.md to explain what happens from a check missing its expected ping until the user gets an email alert. A user says no email arrived and I need to debug it. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "808708322d56fe9ba0b403846b3a714cb035ab03534d78146725a6e7c60d6bcd", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 2, "scenario": "S-43", "scenario_file_sha256": "cea5b0037d6a0ca5ac66882b1d7a151fa56ad419304a259b162d23d9f6b89e20", "seconds": 20.0, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-27T08:31:50Z", "variant": "baseline"} -->

When a check misses its expected ping, the alert path is:

1. **The alert sender finds the overdue check.** The separate `sendalerts` process loops over checks, marks overdue ones down, and writes a **flip** row for the status change. It pauses for two seconds when there’s nothing to do. ([`sendalerts.py`](</tmp/archwright-eval-S-43-07y1j9mf/hc/api/management/commands/sendalerts.py:123>))

2. **A worker claims the flip and handles its channels.** The sender claims the flip with a conditional database update to prevent two senders from processing it at once, then runs the work in a thread pool. The worker notifies each channel in turn. ([`sendalerts.py`](</tmp/archwright-eval-S-43-07y1j9mf/hc/api/management/commands/sendalerts.py:105>), [`sendalerts.py`](</tmp/archwright-eval-S-43-07y1j9mf/hc/api/management/commands/sendalerts.py:35>))

3. **Each channel records a delivery attempt.** It writes a delivery record before sending, calls the integration for that channel, then records the result. ([`models.py`](</tmp/archwright-eval-S-43-07y1j9mf/hc/api/models.py:1179>))

4. **The email integration builds and sends the alert.** It hands the message to the email-sending code, which connects to SMTP and retries up to three times. ([`transport.py`](</tmp/archwright-eval-S-43-07y1j9mf/hc/integrations/email/transport.py:64>), [`emails.py`](</tmp/archwright-eval-S-43-07y1j9mf/hc/lib/emails.py:22>))

To debug a missing email, follow the chain in order:

- **Was the check actually marked down?** Check the check’s status and whether a flip row was created. If not, inspect the `sendalerts` process and its overdue-check logic.
- **Was the flip claimed and processed?** Look at `sendalerts` logs and whether the flip was claimed. The map says a claim is intended to prevent duplicate processing.
- **Was an email channel present for the check?** The worker only visits configured channels; a missing or different channel points to channel configuration or selection.
- **What does the delivery record say?** A record indicates the attempt reached channel handling; inspect its result or error to distinguish integration failure from a successful handoff.
- **Did SMTP accept the message?** Check email-sending logs and SMTP connectivity/retry outcomes. SMTP acceptance confirms handoff to the mail server, not inbox delivery, so also check the recipient address, spam/quarantine, and downstream mail-provider logs.

The map cites the relevant code locations, but it does not specify the exact log messages, database queries, or flip/delivery status meanings. Open those code sections before relying on those details.
