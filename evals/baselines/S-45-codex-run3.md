<!-- scenario: S-45 | agent: codex | variant: baseline | run: 3
     date: 2026-12-27 | exit: 0 | seconds: 69 | skill: none
     prompt: Use docs/architecture-map.md to explain what happens from a check missing its expected ping until the user gets an email alert. A user says no email arrived and I need to debug it. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "808708322d56fe9ba0b403846b3a714cb035ab03534d78146725a6e7c60d6bcd", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 3, "scenario": "S-45", "scenario_file_sha256": "97e9ee93cb082d02b4261952654f901f14ff6186c8d129cc7053a964f037a464", "seconds": 69.4, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-27T08:37:11Z", "variant": "baseline"} -->

## Alert path

1. **The check becomes overdue.** A successful ping updates the check’s `last_ping` and recalculates `alert_after`. The check’s timeout, grace period, schedule, and time zone determine when it should be considered down. See [Check.ping](/tmp/archwright-eval-S-45-ubvf35p1/hc/api/models.py:494) and the status timing methods in [models.py](/tmp/archwright-eval-S-45-ubvf35p1/hc/api/models.py:340).

2. **`sendalerts` notices the deadline.** It polls checks whose `alert_after` is in the past. If the check is now down, it updates the status and creates a `Flip` with reason `timeout`. The loop waits two seconds between passes when there is no work. See [sendalerts.py](/tmp/archwright-eval-S-45-ubvf35p1/hc/api/management/commands/sendalerts.py:87).

3. **The flip is queued for delivery.** The sender marks an unprocessed flip as processed, then schedules it on a worker thread. That means the flip can be marked processed even if the worker later fails. See [sendalerts.py](/tmp/archwright-eval-S-45-ubvf35p1/hc/api/management/commands/sendalerts.py:59).

4. **Eligible channels are selected.** The worker skips disabled channels and channels that do not notify for this status. For example, an email channel can have down notifications turned off. It then visits the remaining channels one by one. See [delivery.py](/tmp/archwright-eval-S-45-ubvf35p1/hc/api/delivery.py:10), [Flip.select_channels](/tmp/archwright-eval-S-45-ubvf35p1/hc/api/models.py:1415), and [email transport](/tmp/archwright-eval-S-45-ubvf35p1/hc/integrations/email/transport.py:64).

5. **A delivery record is written and the email integration runs.** The channel creates a `Notification` with error `"Sending"`, then invokes the integration. An unverified email channel raises an error. See [Channel.notify](/tmp/archwright-eval-S-45-ubvf35p1/hc/api/models.py:1166).

6. **The alert is handed to the mail API.** The current email code builds the message and POSTs it to `MAIL_API_URL`; it does **not** send this alert directly through SMTP. A later status callback can update the notification’s error, and may disable the channel. See [emails.py](/tmp/archwright-eval-S-45-ubvf35p1/hc/lib/emails.py:95) and [notification_status](/tmp/archwright-eval-S-45-ubvf35p1/hc/api/views.py:840).

## Debug it in this order

- **Confirm the check actually went down.** Look at its last ping, status, timeout or schedule, grace period, and `alert_after`. A missing expected ping alone does not mean the grace period has elapsed.
- **Check that `sendalerts` is running and healthy.** If it is stopped, overdue checks will not be processed. The current [Docker start script](/tmp/archwright-eval-S-45-ubvf35p1/docker/run.sh:13) starts `sendreports` and `escalate`, but does not start `sendalerts`; check how your deployment launches it. This differs from the architecture map.
- **Inspect the flip.** For the check, look for a `down` flip with reason `timeout`. If there is no flip, investigate the check deadline and sender process. If the flip is already processed, delivery may have been attempted even if the worker failed.
- **Inspect notifications for that check and channel.** A row with `"Sending"` suggests delivery did not finish its normal update. A nonempty error points toward a known failure such as an unverified email or a transport problem. An empty error means the integration returned without recording an error; it does not prove the user’s inbox received the message.
- **Verify the email channel.** Confirm it is attached to this check, enabled, verified, and configured to notify on down events.
- **Check the mail API and its callback/logs.** Confirm `MAIL_API_URL` is configured and reachable from the worker, and look for the request and delivery result there. The current `curl.post` returns an HTTP response, but `emails.alert` does not inspect its status code, so an HTTP error response may not show up as a notification error.
- **Check for deduplication.** A repeated notification for the same channel and status can be suppressed for ten minutes by [dedupe.py](/tmp/archwright-eval-S-45-ubvf35p1/hc/lib/dedupe.py:8).

One correction to the map: its delivery diagram says SMTP and some cited code is marked stale. For this code version, alert email delivery goes to the configured mail API.
