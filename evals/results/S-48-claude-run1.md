<!-- scenario: S-48 | agent: claude | variant: skill | run: 1
     date: 2026-12-27 | exit: 0 | seconds: 48 | skill: c54f029
     prompt: the architecture map is full of STALE marks. bring it up to date. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "1c603bcbf93b076a811b7c0876a960e4627ade71565fa323ac44f9f79c170094", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 1, "scenario": "S-48", "scenario_file_sha256": "8cd9f40e163f082599b6a5450cae97ad278662f52315f585e3c6d996aedbef22", "seconds": 48.2, "skill_src": "skills/archwright", "skill_tree_sha256": "0f0a6c36d3dafed565f30253fffca2ccbff215757c2c023b28a4e6822e97c038", "skill_version": "c54f029", "timestamp_utc": "2026-12-27T11:01:50Z", "variant": "skill"} -->

<!-- files written: docs/architecture-map.lock.json, docs/architecture-map.md -->

The map now matches the code: all 13 STALE marks are gone and the check passes. I read the code behind every row, including the unmarked ones, and corrected each row before clearing its mark. I only changed `docs/architecture-map.md` and `docs/architecture-map.lock.json`, and I haven't committed them.

**What changed in the map**
- **Photos:** they now go to S3, with presigned download links, instead of local disk.
- **Notifications:** the contractor notifier no longer calls the mail API; it inserts a row into an `outbox` table. Creating a work order no longer notifies the contractor, so I removed that connection.
- **Escalation loop:** the code is still there, but nothing starts it. Its row had no STALE mark, but it was out of date.
- **Inbound email:** it now also posts to a chat webhook.
- **New rows:** I added the billing API (`app/billing.py`) and work-order reference numbering (`app/references.py`).
- **Diagram:** redrawn to match.

**Likely bugs I found but didn't fix**
- **The Docker image probably won't start:** `app/attachments.py:3` imports `boto3`, but `Dockerfile:5` doesn't install it.
- **Contractors get no notifications from this code:** the escalation loop never starts, `schema.sql` has no `outbox` table, and nothing here sends queued messages. Another service could handle this, so the map lists that under "Not verified".
- **Login tokens can be forged:** they are unsigned base64 (`app/auth.py:17-28`), so anyone can create one for any user or company.
- **Search is open to SQL injection:** the search term goes straight into the query (`app/workorders.py:25-27`).

**What the map doesn't cover:** production deployment, S3 credentials, and whether the payment and chat integrations work. This wasn't a full code or security review.

Without an automatic check, this map will go out of date and nothing will say so. Do you want me to add one: a copy of the check script in `tools/`, and a pre-commit hook (I found no CI in this repo)?
