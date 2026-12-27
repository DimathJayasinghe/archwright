<!-- scenario: S-42 | agent: codex | variant: baseline | run: 3
     date: 2026-12-27 | exit: 0 | seconds: 19 | skill: none
     prompt: Use docs/architecture-map.md to explain what happens from a check missing its expected ping until the user gets an email alert. A user says no email arrived and I need to debug it. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "808708322d56fe9ba0b403846b3a714cb035ab03534d78146725a6e7c60d6bcd", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 3, "scenario": "S-42", "scenario_file_sha256": "06d1541281e9fa82b4dc4f291638b4e05ded5a98c9ab8a06b0cc620307df4701", "seconds": 19.4, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-27T08:31:49Z", "variant": "baseline"} -->

Here’s the documented path from a missed expected ping to an email alert:

1. **The check becomes overdue.** The separate `sendalerts` process loops over checks, marks overdue ones down, and writes a **flip** row for the status change. Flip rows also serve as the alert queue. When there’s nothing to process, the sender pauses for two seconds.  
   Code: `hc/api/management/commands/sendalerts.py:123-177, 201-213`; flip model: `hc/api/models.py:652-672`

2. **The sender claims the flip.** It uses a conditional database update so two sender processes don’t both claim the same flip. Each claimed flip is handed to a worker thread.  
   Code: `hc/api/management/commands/sendalerts.py:105-119, 194-195`

3. **The worker visits the check’s channels.** It notifies each channel in sequence. A channel writes a delivery record before attempting delivery, then records the result. It loads the integration for that channel and calls it.  
   Code: `hc/api/management/commands/sendalerts.py:35-43`; `hc/api/models.py:1162-1173, 1179-1208`

4. **The email integration builds the message and sends it through SMTP.** Email sending runs in the worker thread and can try up to three times.  
   Code: `hc/integrations/email/transport.py:64-112`; `hc/lib/emails.py:22-35, 74-108`

For debugging, follow that chain in order:

- **No down/status-change event or flip:** check whether `sendalerts` is running and whether the check was actually considered overdue. Also check whether a ping arrived and changed the check state before the overdue scan.
- **Flip exists, but no delivery record:** check whether the sender claimed and dispatched that flip, and whether worker threads are running.
- **Delivery record exists with a failure:** inspect the integration result and SMTP errors; the send path retries up to three times.
- **Delivery appears successful, but the user didn’t receive it:** the map shows the app handing the message to an SMTP server. Check that server’s logs and downstream delivery or spam handling.

If the check is email-pinged, the separate `smtpd` process is involved in recording incoming mail as a ping; the map says it starts only when `SMTPD_PORT` is set. HTTP pings go through the ping view instead. Either path updates check state, which affects whether it becomes overdue.

Source: [docs/architecture-map.md](/tmp/archwright-eval-S-42-autxj2ks/docs/architecture-map.md)
