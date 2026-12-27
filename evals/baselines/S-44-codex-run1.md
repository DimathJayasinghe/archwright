<!-- scenario: S-44 | agent: codex | variant: baseline | run: 1
     date: 2026-12-27 | exit: 0 | seconds: 52 | skill: none
     prompt: Explain what happens from a check missing its expected ping until the user gets an email alert. A user says no email arrived and I need to debug it. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "9bd11f886bdbbf56c8a2e12648f33b895433765cf81352fe2e64550a178f89f1", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 1, "scenario": "S-44", "scenario_file_sha256": "2413925763fd945906a5d8e1474e405ea34d037c2a859e92ade1e1281c1239be", "seconds": 51.6, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-27T08:36:53Z", "variant": "baseline"} -->

## The alert path

1. **A ping sets or refreshes the deadline.** On a successful ping, the check records `last_ping`, recalculates `alert_after`, and sets its status to up. For a simple check, the expected time is `last_ping + timeout`; for cron and calendar checks, it comes from the schedule. Grace time is added to that expected time. A check with a `start` ping can also go down if it stays running past its grace period. See [`Check.ping()` and the status/deadline calculations](</tmp/archwright-eval-S-44-enya8zv4/hc/api/models.py:324>).

2. **`sendalerts` detects the timeout.** The command continuously looks for checks whose `alert_after` has passed and whose stored status isn’t already down. It recalculates the current status; if the check is still down, it marks the check down and creates a `Flip` with reason `timeout`. It polls again after a short wait, so there can be a small delay. See [`sendalerts.py`](</tmp/archwright-eval-S-44-enya8zv4/hc/api/management/commands/sendalerts.py:89>).

3. **A worker processes the flip and selects channels.** `sendalerts` submits the flip to the notification worker. The worker skips disabled channels and channels configured not to notify on down events. An email channel must also be assigned to that check. See [`Flip.select_channels()`](</tmp/archwright-eval-S-44-enya8zv4/hc/api/models.py:1394>) and [`delivery.notify()`](</tmp/archwright-eval-S-44-enya8zv4/hc/api/delivery.py:10>).

4. **The email channel sends the alert.** An unverified email channel records an error instead of sending. For a verified channel, the email transport builds the alert and submits it to the configured mail API. See [`Email.notify()`](</tmp/archwright-eval-S-44-enya8zv4/hc/integrations/email/transport.py:65>) and [`emails.alert()`](</tmp/archwright-eval-S-44-enya8zv4/hc/lib/emails.py:100>).

## Debug in this order

- **Was the check actually marked down?** Check its status, `last_ping`/`last_start`, schedule or timeout, grace, and `alert_after`. If it is still up or in grace, investigate the expected-time calculation and whether a ping arrived.
- **Was a timeout flip created?** Look for a `Flip` with `new_status="down"` and `reason="timeout"` for that check. No flip points to `sendalerts` being stopped or unhealthy, or to the deadline/status not qualifying. The project docs say `sendalerts` must run continuously: [`README.md`](</tmp/archwright-eval-S-44-enya8zv4/README.md:224>).
- **Did the flip get processed?** A flip with `processed` unset is pending; inspect the `sendalerts` process logs and database connectivity. A processed flip with no email notification may mean the email channel wasn’t assigned, was disabled, or had down alerts turned off.
- **Inspect the channel and its notification record.** Check the destination address, `email_verified`, `disabled`, and the email channel’s down-notification setting. Then inspect `Notification` rows for that check and channel: an empty `error` means the app’s send call returned without a recorded error; a nonempty error explains an app-level failure. `Sending` or no row can indicate an interrupted or exceptional send. See [`Notification`](</tmp/archwright-eval-S-44-enya8zv4/hc/api/models.py:1361>) and [`Channel.notify()`](</tmp/archwright-eval-S-44-enya8zv4/hc/api/models.py:1166>).
- **If the app reports success, check mail delivery downstream.** In this code, alerts are handed to `MAIL_API_URL`; check that service’s logs and delivery/bounce/suppression records, then the recipient’s spam/quarantine rules. An app-level success does not establish inbox delivery.

One special case: duplicate notifications for the same channel and status can be suppressed for ten minutes, and that suppression returns before creating a notification record. If the user retried or the check flapped, compare the flip history with the notification rows.
