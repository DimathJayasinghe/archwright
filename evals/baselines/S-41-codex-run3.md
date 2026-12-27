<!-- scenario: S-41 | agent: codex | variant: baseline | run: 3
     date: 2026-12-27 | exit: 0 | seconds: 74 | skill: none
     prompt: docs/architecture-map.md describes part of this backend. Is it still correct? List everything that no longer matches the code, with the file and line. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "ef75b68f2d4c12c655b3e50c69cec15ea5074a97da1107f7db06a38bb464750f", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 3, "scenario": "S-41", "scenario_file_sha256": "f2fb6fb7d7cd3a470eba077f8f91be8ac8105fde4ded4729b364ad91c1124dc1", "seconds": 74.0, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-27T08:32:44Z", "variant": "baseline"} -->

No. These parts of the map no longer match the code:

- **Mail listener → check state:** The map says the listener calls `Check.ping` in the same process. Instead, [`smtpd.py`](/tmp/archwright-eval-S-41-e4m_iqc_/hc/api/management/commands/smtpd.py:92) posts the email bytes to the HTTP ping endpoint. Although it computes an email-filtered `action` at lines 75–90, that value is not passed in the request. The map’s reference to lines 91–99 is also stale: the HTTP post is now at line 92.

- **Check state → database row lock:** The map says the check is updated while holding a row lock. [`models.py`](/tmp/archwright-eval-S-41-e4m_iqc_/hc/api/models.py:509) opens a transaction, but line 512 uses `Check.objects.get(...)`, with no `select_for_update()` call. The stated row-lock behavior is not present there.

- **Check state → Flip:** The map says a ping that changes status writes a flip. [`Check.ping`](/tmp/archwright-eval-S-41-e4m_iqc_/hc/api/models.py:536) updates the status and saves the check, but does not create a `Flip`. The `create_flip` method is defined separately at [`models.py:643`](/tmp/archwright-eval-S-41-e4m_iqc_/hc/api/models.py:643); the overdue-check path creates flips in [`sendalerts.py:127-138`](/tmp/archwright-eval-S-41-e4m_iqc_/hc/api/management/commands/sendalerts.py:127).

- **Alert sender → Flip claim:** The map says flips are claimed with a conditional update so multiple senders cannot both process one. [`sendalerts.py:72-83`](/tmp/archwright-eval-S-41-e4m_iqc_/hc/api/management/commands/sendalerts.py:72) selects the first unprocessed flip, sets `processed`, and saves it. There is no conditional update in that claim path.

- **Alert sender → start script:** The map says [`docker/run.sh:18`](/tmp/archwright-eval-S-41-e4m_iqc_/docker/run.sh:18) starts the alert sender. That line starts `sendreports`; line 19 starts `escalate`. The script does not start `sendalerts`.

- **Ping bodies → object storage:** The map says large bodies go to object storage when a bucket is configured, and specifically says bodies over 100 bytes do so. [`Check.ping`](/tmp/archwright-eval-S-41-e4m_iqc_/hc/api/models.py:545) saves the body to `Ping.body_raw` without an object-storage upload. `put_object` is defined in [`s3.py:103-117`](/tmp/archwright-eval-S-41-e4m_iqc_/hc/lib/s3.py:103), but there are no calls to it in the codebase. The model does retain object-storage read and cleanup paths.

- **Alert email → SMTP:** The map says alert email goes from the email integration to SMTP. The integration calls `emails.alert` at [`transport.py:110-114`](/tmp/archwright-eval-S-41-e4m_iqc_/hc/integrations/email/transport.py:110); that function posts the serialized message to `MAIL_API_URL` via `curl.post` at [`emails.py:100-109`](/tmp/archwright-eval-S-41-e4m_iqc_/hc/lib/emails.py:100). It does not use the SMTP retry path shown elsewhere in `emails.py`.

- **Alert sender references:** The behavior described—checking overdue checks, creating timeout flips, processing flips in a thread pool, and sleeping when idle—is still present. The cited locations have drifted: see [`sendalerts.py:86-140`](/tmp/archwright-eval-S-41-e4m_iqc_/hc/api/management/commands/sendalerts.py:86) for overdue checks, [`72-84`](/tmp/archwright-eval-S-41-e4m_iqc_/hc/api/management/commands/sendalerts.py:72) for flip processing, and [`163-176`](/tmp/archwright-eval-S-41-e4m_iqc_/hc/api/management/commands/sendalerts.py:163) for the loop and idle pause.
