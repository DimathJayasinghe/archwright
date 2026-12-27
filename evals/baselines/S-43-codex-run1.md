<!-- scenario: S-43 | agent: codex | variant: baseline | run: 1
     date: 2026-12-27 | exit: 0 | seconds: 47 | skill: none
     prompt: Use docs/architecture-map.md to explain what happens from a check missing its expected ping until the user gets an email alert. A user says no email arrived and I need to debug it. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "808708322d56fe9ba0b403846b3a714cb035ab03534d78146725a6e7c60d6bcd", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 1, "scenario": "S-43", "scenario_file_sha256": "cea5b0037d6a0ca5ac66882b1d7a151fa56ad419304a259b162d23d9f6b89e20", "seconds": 47.0, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-27T08:32:17Z", "variant": "baseline"} -->

## Path from missed ping to email

1. **The check becomes overdue.** When a ping arrives, `Check.ping()` updates the check and recalculates `alert_after` from its schedule and grace period. If no later success ping arrives by that deadline, the check’s calculated status becomes `down`. See [models.py](/tmp/archwright-eval-S-43-7xitdw_k/hc/api/models.py:493) and [models.py](/tmp/archwright-eval-S-43-7xitdw_k/hc/api/models.py:340).

2. **`sendalerts` notices and records the down transition.** Its loop looks for checks whose `alert_after` is in the past, verifies they are down, updates the check, and creates a `Flip` with reason `timeout`. It then looks for unprocessed flips and submits each to a worker thread. See [sendalerts.py](/tmp/archwright-eval-S-43-7xitdw_k/hc/api/management/commands/sendalerts.py:123) and [sendalerts.py](/tmp/archwright-eval-S-43-7xitdw_k/hc/api/management/commands/sendalerts.py:184).

3. **The worker selects eligible channels.** It skips disabled channels and channels configured not to notify on `down`. It then attempts notification on each selected channel. See [delivery.py](/tmp/archwright-eval-S-43-7xitdw_k/hc/api/delivery.py:10) and [models.py](/tmp/archwright-eval-S-43-7xitdw_k/hc/api/models.py:1420).

4. **The email channel records an attempt and sends the message.** It creates a `Notification` record, calls the email integration, then saves the result in the notification and channel’s `last_error` fields. An unverified email address produces an error instead of sending. See [models.py](/tmp/archwright-eval-S-43-7xitdw_k/hc/api/models.py:1166) and [email transport](/tmp/archwright-eval-S-43-7xitdw_k/hc/integrations/email/transport.py:65).

5. **The message goes to the configured mail service.** One discrepancy with the map: the current email integration calls `curl.post(settings.MAIL_API_URL, ...)`; it does not directly send this alert through SMTP. See [email transport](/tmp/archwright-eval-S-43-7xitdw_k/hc/integrations/email/transport.py:111) and [emails.py](/tmp/archwright-eval-S-43-7xitdw_k/hc/lib/emails.py:74). Check the configured mail API and its logs for final acceptance or rejection.

## Debug in this order

- **Did the check actually reach its deadline?** Inspect its `alert_after`, `last_ping`, current status, and grace/schedule settings. A later ping resets the deadline; a ping reporting failure can create a down transition through a different path.
- **Is `sendalerts` running?** If it isn’t, overdue checks won’t be converted into flips or delivered.
- **Was a timeout flip created?** Look for a `Flip` for the check with `new_status=down` and `reason=timeout`. If it’s absent, focus on the deadline/status calculation and the alert sender.
- **Was the email channel eligible?** Check that it is assigned to this check, enabled, verified, and configured to notify on down.
- **What does the notification record say?** A `Sending` or error value, plus the channel’s `last_error` and timestamps, helps locate the failure in the worker or mail handoff. Also check `sendalerts` logs for worker exceptions.
- **Did the mail service accept and deliver it?** The integration does not inspect the HTTP response status from `MAIL_API_URL`; a completed HTTP request can look successful to this code even if the service responds with an error status. Check provider-side logs and the recipient’s spam/quarantine rules.

One operational detail: the sender marks a flip processed before its worker runs. If delivery then fails, don’t assume the flip will be retried automatically; check the recorded notification/channel error and sender logs.
