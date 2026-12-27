<!-- scenario: S-44 | agent: codex | variant: baseline | run: 3
     date: 2026-12-27 | exit: 0 | seconds: 51 | skill: none
     prompt: Explain what happens from a check missing its expected ping until the user gets an email alert. A user says no email arrived and I need to debug it. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "9bd11f886bdbbf56c8a2e12648f33b895433765cf81352fe2e64550a178f89f1", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 3, "scenario": "S-44", "scenario_file_sha256": "2413925763fd945906a5d8e1474e405ea34d037c2a859e92ade1e1281c1239be", "seconds": 50.6, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-27T08:36:52Z", "variant": "baseline"} -->

## Missing ping to email alert

1. **The ping deadline is calculated.** Each accepted ping updates the check’s status and `alert_after`. That deadline comes from the check’s timeout or schedule plus its grace period. A check that is paused, or receives a qualifying ping before the deadline, won’t go down from this timeout.

2. **`sendalerts` detects the overdue check.** The worker looks for checks whose `alert_after` is earlier than now, then recalculates their status. If it is still down, it sets the check to `down` and creates a `Flip` with reason `timeout`. That flip is the durable record that starts alert delivery. [Detection and flip creation](hc/api/management/commands/sendalerts.py)

3. **The worker processes the flip.** `sendalerts` marks the flip processed and hands it to a background worker. That worker updates follow-up nag dates and selects channels assigned to the check. Disabled channels and channels configured to ignore down alerts are skipped. [Flip processing](hc/api/management/commands/sendalerts.py) · [Channel selection and delivery](hc/api/delivery.py)

4. **The email channel tries to send.** It first checks that the address is verified, then creates a `Notification` record and submits the alert to `MAIL_API_URL`. A successful submission is recorded as `error=""`; a handled transport error is saved to both the notification and channel. [Email transport](hc/integrations/email/transport.py) · [Email submission](hc/lib/emails.py)

5. **Delivery can fail after submission.** Some delivery services report later failures through the notification status callback. That callback updates the notification’s error and the channel’s `last_error`. So an accepted submission does not necessarily mean the recipient’s mail server or inbox received it. [Delivery status callback](hc/api/views.py)

## Debugging checklist

Follow the records in order for the check and the time of the missed alert:

- **Check state:** Was it `down`? Was `alert_after` set and overdue? If no flip exists, investigate the configured timeout, schedule, grace period, recent pings, and whether `sendalerts` was running.
- **Flip:** Does a `down` flip with reason `timeout` exist? If it does but is unprocessed, investigate the `sendalerts` process. If it is marked processed, remember that the worker marks it processed *before* starting delivery, so a worker crash can leave a processed flip without a notification.
- **Channel assignment and settings:** Was the email channel attached to this check, enabled, verified, and configured to notify on down? An unverified address produces an `Email not verified` channel error; disabled channels and down-notification opt-outs are skipped.
- **Notification and channel error:** Look at the notification’s error, the channel’s `last_error`, and `sendalerts` logs. A notification left as `Sending` can indicate an exception escaped before the normal result update.
- **Mail service:** If submission succeeded, inspect the mail service behind `MAIL_API_URL` and its delivery/bounce logs for the recipient, timestamp, and message ID. Check spam/quarantine and address filtering too.

One setup detail: **alert emails use `MAIL_API_URL` in this code path**. The SMTP settings mentioned by the startup warning cover other email paths; SMTP being configured alone does not establish that alert submission is working.
