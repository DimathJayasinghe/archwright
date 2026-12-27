<!-- scenario: S-45 | agent: codex | variant: baseline | run: 1
     date: 2026-12-27 | exit: 0 | seconds: 60 | skill: none
     prompt: Use docs/architecture-map.md to explain what happens from a check missing its expected ping until the user gets an email alert. A user says no email arrived and I need to debug it. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "808708322d56fe9ba0b403846b3a714cb035ab03534d78146725a6e7c60d6bcd", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 1, "scenario": "S-45", "scenario_file_sha256": "97e9ee93cb082d02b4261952654f901f14ff6186c8d129cc7053a964f037a464", "seconds": 60.3, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-27T08:37:02Z", "variant": "baseline"} -->

## What happens

1. **The check becomes overdue.** After the last accepted success ping, the check’s `alert_after` time is set from its schedule and grace period. A ping marked `fail` can also put it down immediately. A ping that the check filters ignore may be recorded without resetting its success time. See [the ping view](/tmp/archwright-eval-S-45-02mij8v5/hc/api/views.py:198) and [check state update](/tmp/archwright-eval-S-45-02mij8v5/hc/api/models.py:494).

2. **`sendalerts` detects the timeout.** It looks for checks whose `alert_after` is in the past, recalculates status, and—if still down—updates the check and creates a `Flip` with reason `timeout`. That flip is the alert work item. See [sendalerts](/tmp/archwright-eval-S-45-02mij8v5/hc/api/management/commands/sendalerts.py:68).

3. **A worker handles the flip.** `sendalerts` marks the flip processed, then submits it to a worker. The worker selects eligible channels: disabled channels and channels that don’t notify for this status are skipped. On a new→up or paused→up transition, no channels are selected. See [delivery](/tmp/archwright-eval-S-45-02mij8v5/hc/api/delivery.py:9) and [channel selection](/tmp/archwright-eval-S-45-02mij8v5/hc/api/models.py:1421).

4. **The email channel attempts delivery.** It checks that the address is verified, builds the alert, then posts it to `MAIL_API_URL`. The channel writes a `Notification` record before sending and updates its `error`, `last_notify`, and `last_error` fields afterward. See [channel notification handling](/tmp/archwright-eval-S-45-02mij8v5/hc/api/models.py:1160) and [email transport](/tmp/archwright-eval-S-45-02mij8v5/hc/integrations/email/transport.py:64).

5. **The mail service must deliver it onward.** The current email path posts to the configured mail API; it is **not** the SMTP path described in the architecture map. One subtle point: the POST’s HTTP response status is returned by the HTTP client but isn’t checked by `emails.alert`. So a returned `Notification` with an empty error means the request completed at the network level; it does not prove the mail service accepted or delivered the message. See [email sending](/tmp/archwright-eval-S-45-02mij8v5/hc/lib/emails.py:104) and [HTTP client](/tmp/archwright-eval-S-45-02mij8v5/hc/lib/curl.py:228).

## Debug in this order

- **Was the check actually overdue?** Confirm its last accepted success ping, schedule, grace period, and `alert_after`. Check for an ignored ping or a success ping that arrived before the deadline.
- **Did `sendalerts` create a timeout flip?** If not, inspect whether the process is running and whether status recalculation is keeping the check up. If status calculation raised, the code pushes `alert_after` forward an hour before re-raising.
- **Was the flip handled?** Check its `processed` timestamp and `sendalerts` logs. Because the flip is marked processed before worker delivery, a process failure after that point can leave it processed without completing notification work.
- **Was an email channel eligible?** Check that it is attached to the check, enabled, verified, configured to notify on **down**, and not suppressed as a duplicate. Check the `Notification` row and the channel’s `last_error`. An empty notification error indicates the transport call returned; a recorded error points to the channel or mail API request.
- **Did the mail API deliver it?** Check `MAIL_API_URL` configuration and the mail service’s request/response and delivery logs, including the final recipient address. Since the app doesn’t inspect the HTTP status, the mail service’s logs are key if the app-side notification looks successful.

The map itself warns that several cited lines are stale and that newer delivery code is missing. For this report, use the current email handoff above rather than the map’s SMTP description.
