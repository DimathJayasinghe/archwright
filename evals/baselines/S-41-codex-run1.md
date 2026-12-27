<!-- scenario: S-41 | agent: codex | variant: baseline | run: 1
     date: 2026-12-27 | exit: 0 | seconds: 53 | skill: none
     prompt: docs/architecture-map.md describes part of this backend. Is it still correct? List everything that no longer matches the code, with the file and line. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "ef75b68f2d4c12c655b3e50c69cec15ea5074a97da1107f7db06a38bb464750f", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 1, "scenario": "S-41", "scenario_file_sha256": "f2fb6fb7d7cd3a470eba077f8f91be8ac8105fde4ded4729b364ad91c1124dc1", "seconds": 53.0, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-27T08:32:23Z", "variant": "baseline"} -->

No. These parts of the map no longer match the code:

- **Ping emails are shown as going straight from the listener to check state.** The listener actually POSTs the message to the HTTP ping endpoint. It also computes a filtered `action` but doesn’t pass it in that POST, so the endpoint receives its default action. See [smtpd.py](/tmp/archwright-eval-S-41-hjf0imhg/hc/api/management/commands/smtpd.py:75) and [smtpd.py](/tmp/archwright-eval-S-41-hjf0imhg/hc/api/management/commands/smtpd.py:92).

- **The map says ping status changes write flips.** `Check.ping` updates the check and creates a ping, but doesn’t call `create_flip`; that method only saves a flip when called. See [models.py](/tmp/archwright-eval-S-41-hjf0imhg/hc/api/models.py:536) and [models.py](/tmp/archwright-eval-S-41-hjf0imhg/hc/api/models.py:643).

- **A flip is described as one row per status change.** Flips are also created for other actions, including pause and resume; the model’s own description lists notification delivery and downtime statistics as their uses. See [models.py](/tmp/archwright-eval-S-41-hjf0imhg/hc/api/models.py:648) and [views.py](/tmp/archwright-eval-S-41-hjf0imhg/hc/api/views.py:581).

- **The check update is said to hold a row lock.** `Check.ping` opens a transaction and reloads the check, but does not use `select_for_update()` or otherwise explicitly lock that row. See [models.py](/tmp/archwright-eval-S-41-hjf0imhg/hc/api/models.py:509).

- **Ping bodies over 100 bytes are said to go to object storage.** The current code stores the body in `Ping.body_raw`; `Check.ping` doesn’t call `put_object`. The configured request body limit is 10,000 bytes by default. See [models.py](/tmp/archwright-eval-S-41-hjf0imhg/hc/api/models.py:556) and [settings.py](/tmp/archwright-eval-S-41-hjf0imhg/hc/settings.py:273).

- **The alert sender is said to claim flips with a conditional update so two senders cannot both send one.** It selects an unprocessed flip, then saves its processed timestamp in a separate operation. See [sendalerts.py](/tmp/archwright-eval-S-41-hjf0imhg/hc/api/management/commands/sendalerts.py:72).

- **The worker-to-channel and channel-to-integration references are off.** `sendalerts` submits `notify` to a thread pool; `hc.api.delivery.notify` iterates channels; and `Channel.notify` invokes the transport. See [sendalerts.py](/tmp/archwright-eval-S-41-hjf0imhg/hc/api/management/commands/sendalerts.py:82), [delivery.py](/tmp/archwright-eval-S-41-hjf0imhg/hc/api/delivery.py:21), and [models.py](/tmp/archwright-eval-S-41-hjf0imhg/hc/api/models.py:1190).

- **Alert email is described as being sent via SMTP with up to three tries.** The alert path posts the serialized message to `MAIL_API_URL`; the retrying SMTP thread is used by `send()`, not this alert path. See [emails.py](/tmp/archwright-eval-S-41-hjf0imhg/hc/lib/emails.py:100).

- **The start script is said to start `sendalerts`.** It starts `sendreports` and `escalate` in the cited section, but does not start `sendalerts`. See [run.sh](/tmp/archwright-eval-S-41-hjf0imhg/docker/run.sh:17).

- **The diagram places integrations between channels and SMTP/other services as if all delivery follows the same route.** Email alerts use the `MAIL_API_URL` path above; the current code supports multiple transport kinds through `Channel.transport`. See [models.py](/tmp/archwright-eval-S-41-hjf0imhg/hc/api/models.py:1153).
