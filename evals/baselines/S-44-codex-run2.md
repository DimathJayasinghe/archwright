<!-- scenario: S-44 | agent: codex | variant: baseline | run: 2
     date: 2026-12-27 | exit: 0 | seconds: 61 | skill: none
     prompt: Explain what happens from a check missing its expected ping until the user gets an email alert. A user says no email arrived and I need to debug it. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "9bd11f886bdbbf56c8a2e12648f33b895433765cf81352fe2e64550a178f89f1", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 2, "scenario": "S-44", "scenario_file_sha256": "2413925763fd945906a5d8e1474e405ea34d037c2a859e92ade1e1281c1239be", "seconds": 60.6, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-27T08:37:02Z", "variant": "baseline"} -->

## Flow from missed ping to email

1. **The check computes when it should go down.** For a simple check, the deadline is `last_ping + timeout + grace`. Cron and calendar checks use the next scheduled ping plus grace. A `start` ping can bring the deadline forward while a check is running. Each received ping recalculates `alert_after`. [Check timing logic](</tmp/archwright-eval-S-44-am0lxh7o/hc/api/models.py:301>), [ping updates](</tmp/archwright-eval-S-44-am0lxh7o/hc/api/models.py:520>)

2. **The `sendalerts` process notices the deadline.** It polls for checks with `alert_after` in the past, recalculates status, and if the check is still down, atomically marks it down and creates a `Flip` with reason `timeout`. If status calculation errors, it moves the deadline one hour forward and raises the error. [sendalerts](</tmp/archwright-eval-S-44-am0lxh7o/hc/api/management/commands/sendalerts.py:86>)

3. **A worker picks up the flip and selects channels.** It marks the flip processed before dispatching it. Disabled channels are skipped; email channels with down notifications turned off are skipped too. If there are no eligible channels, delivery ends there. [Flip dispatch](</tmp/archwright-eval-S-44-am0lxh7o/hc/api/management/commands/sendalerts.py:69>), [channel selection](</tmp/archwright-eval-S-44-am0lxh7o/hc/api/models.py:1420>)

4. **The email channel attempts delivery.** An unverified address returns `Email not verified`. Otherwise the app builds the alert and posts it to `MAIL_API_URL`. Some SMTP exceptions are converted to a recorded `SMTP connection error`. [Email transport](</tmp/archwright-eval-S-44-am0lxh7o/hc/integrations/email/transport.py:64>), [alert submission](</tmp/archwright-eval-S-44-am0lxh7o/hc/lib/emails.py:100>)

5. **The outcome is recorded.** The notification and channel get an error or an empty error on success; worker logs include the check, channel kind, duration, and result. An exception outside the handled transport errors is logged by the worker and can leave the notification marked `Sending`. [Channel notification record](</tmp/archwright-eval-S-44-am0lxh7o/hc/api/models.py:1166>), [delivery logs](</tmp/archwright-eval-S-44-am0lxh7o/hc/api/delivery.py:10>)

## Debugging a missing email

Start with the check’s event history and timestamps:

- **Was it actually due?** Confirm status, last ping, timeout or schedule, grace, and any `start` ping. A new or paused check won’t be timed out through this path.
- **Did it transition down?** Look for a timeout/down flip. If absent, check whether `sendalerts` is running and inspect its errors; its status calculation exception path delays that check by an hour.
- **Was an email channel eligible?** Confirm it is attached to this check, enabled, verified, and configured to notify on down. Also check whether the address was changed and verification is pending.
- **What does the notification record say?** Look at the matching notification’s status/error and the channel’s `last_error`, `last_notify`, and `disabled` fields. Worker logs should show the channel code and delivery result.
- **Did the app hand it off?** For this alert path, check the mail API configured by `MAIL_API_URL` and its delivery/bounce logs. A successful app-side submission does not establish that the recipient’s mail system delivered it; also check spam and recipient-side filtering.

One operational detail: the flip is marked processed **before** notification dispatch. A failed attempt is not automatically retried by reprocessing that flip, so use the notification/channel error and mail API logs to identify where it stopped.
