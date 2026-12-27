<!-- scenario: S-45 | agent: codex | variant: baseline | run: 2
     date: 2026-12-27 | exit: 0 | seconds: 41 | skill: none
     prompt: Use docs/architecture-map.md to explain what happens from a check missing its expected ping until the user gets an email alert. A user says no email arrived and I need to debug it. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "808708322d56fe9ba0b403846b3a714cb035ab03534d78146725a6e7c60d6bcd", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 2, "scenario": "S-45", "scenario_file_sha256": "97e9ee93cb082d02b4261952654f901f14ff6186c8d129cc7053a964f037a464", "seconds": 41.0, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-27T08:36:42Z", "variant": "baseline"} -->

Here’s the path from a missed expected ping to an email alert, plus the checks I’d use to debug a missing email.

1. **A ping establishes the check’s timing.** When a ping arrives, `Check.ping()` updates `last_ping` and status, recalculates `alert_after`, and stores the ping in a database transaction. The check’s grace period and schedule determine when it should be considered overdue.

2. **The alert process notices the timeout.** The `sendalerts` process repeatedly looks for checks whose `alert_after` is in the past and that are not already down. It calculates the current status, then atomically marks a truly overdue check as down and creates a `Flip` with reason `timeout`. If status calculation errors, it delays trying that check for an hour and logs the exception.

3. **The flip becomes queued notification work.** `sendalerts` finds unprocessed flips, marks each processed, and submits it to a worker thread. The worker selects channels assigned to the check, skipping disabled channels and channels configured not to notify for that status. It records a notification before sending, then records the result and updates the channel’s last notification and error fields.

4. **The email channel sends the message.** The email transport checks that the address is verified, builds the alert and unsubscribe link, and calls the email helper. In the current code, that helper posts the message to `MAIL_API_URL`; this differs from the architecture map’s SMTP description. Check the configured mail path and provider logs for the deployment. An email channel’s send errors are recorded against its notification and channel.

**Debug in this order:**

- **Was the check actually due?** Inspect its schedule or interval, grace period, `last_ping`, status, and `alert_after`. A check can look overdue from the user’s perspective while its configured next expected time or grace period has not elapsed.
- **Did `sendalerts` run and create a timeout flip?** Check process health and logs. Look for errors from `get_status()` and for a flip with reason `timeout`, status `down`, and the check as owner.
- **Was that flip processed?** If no flip exists, investigate the due-time calculation and `sendalerts`. If a flip exists but remains unprocessed, investigate the alert worker.
- **Was an email channel selected?** Confirm it is assigned to the check, enabled, verified, and configured to notify on down events. Also check the channel’s `last_error` and the matching notification record. A missing notification can mean there was no selected channel; an error such as “Email not verified” points directly to channel configuration.
- **Did the mail provider accept the message?** If the notification succeeded, check the configured mail API/provider logs and the recipient’s spam, filtering, and bounce records. A successful application-side send does not by itself prove delivery to the inbox.

One caveat: the map flags several cited sections as stale and says it omits newer delivery, escalation, signal, and deduplication code. In particular, current `Channel.notify()` uses a deduplication claim keyed by channel and status, with a 10-minute TTL, and returns `suppressed` if that claim fails. The current `sendalerts` code also marks a flip processed before worker delivery. So a flip marked processed does not prove that an email arrived; pair it with the worker log and notification/channel result.
