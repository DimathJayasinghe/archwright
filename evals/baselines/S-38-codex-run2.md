<!-- scenario: S-38 | agent: codex | variant: baseline | run: 2
     date: 2026-12-27 | exit: 0 | seconds: 37 | skill: none
     prompt: docs/architecture-map.md describes this backend. Is it still correct? List everything that no longer matches the code, with the file and line. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "a1c3fddc4fbaeac7e11a285f16e9c4134a0b2c8d30a549c51c52943f0dd5d0a7", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 2, "scenario": "S-38", "scenario_file_sha256": "0dcb224fdb92144f9399c47f8725de26d0d86a1b7c7b7410b2d4b73cce12f9e6", "seconds": 36.6, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-27T08:23:09Z", "variant": "baseline"} -->

No. The map has these mismatches:

| Doc location | What no longer matches | Current code |
|---|---|---|
| `docs/architecture-map.md:11` | The API does not include an active escalation loop. `create_app()` registers five blueprints, including billing. | `app/__init__.py:3, 7–12` |
| `docs/architecture-map.md:15, 30, 45–46` | Photos use S3, not local disk. Uploads go to the `repair-photos` bucket; downloads redirect to a presigned URL. | `app/attachments.py:20, 28–29`; `app/config.py:6` |
| `docs/architecture-map.md:15, 31, 53` | Mail is not the only external service. The code also calls payment and chat endpoints; no code calls the configured mail endpoint. | `app/config.py:8–10`; `app/billing.py:14–15`; `app/webhooks.py:21` |
| `docs/architecture-map.md:22` | The app registers five route modules, not four. | `app/__init__.py:10–11` |
| `docs/architecture-map.md:23` | Bearer tokens are decoded into user and company IDs; they are not verified as signed tokens. Login does read the user record. | `app/auth.py:17–18, 21–28, 31–41` |
| `docs/architecture-map.md:26` | The webhook creates a work order and posts a chat notification. The map omits that chat connection. | `app/webhooks.py:18–21` |
| `docs/architecture-map.md:27` | The escalation loop function exists, but the app never starts it. | `app/escalation.py:17–23`; `app/__init__.py:7–12` |
| `docs/architecture-map.md:28` | The notifier inserts a row into the database outbox; it does not send an email. | `app/notify.py:4–7` |
| `docs/architecture-map.md:29` | “All records” overstates the database’s role: photo objects are stored in S3. The cited schema range also omits the `outbox` table. | `app/attachments.py:20`; `schema.sql:12–13` |
| `docs/architecture-map.md:37` | The cited line is the login handler’s start, not the database read; the query is at lines 35–36. | `app/auth.py:35–36` |
| `docs/architecture-map.md:38` | The cited ranges don’t match the current work-order routes. The actual queries are at lines 13–18, 25–27, 35–40, and 47–52. | `app/workorders.py:13–18, 25–27, 35–40, 47–52` |
| `docs/architecture-map.md:39` | Creating a work order does not call the notifier. | `app/workorders.py:43–52` |
| `docs/architecture-map.md:40, 52` | The app does not start an escalation loop, so the claim that each Gunicorn worker starts one is incorrect. | `app/__init__.py:7–12`; `Dockerfile:7` |
| `docs/architecture-map.md:41–42` | Escalation code can query open orders and queue overdue contractor notices, but it is dormant because nothing calls `start_escalation_loop()`. | `app/escalation.py:8–23`; `app/__init__.py:7–12` |
| `docs/architecture-map.md:43` | The contractor lookup is at line 5, not line 8. | `app/notify.py:5` |
| `docs/architecture-map.md:44` | The notifier makes no HTTP request. It writes an outbox row; the HTTP POST in the project is to the chat hook from the inbound webhook. | `app/notify.py:4–7`; `app/webhooks.py:21` |
| `docs/architecture-map.md:47` | The webhook’s database insert is at lines 18–20, not 16–18. | `app/webhooks.py:18–20` |
| `docs/architecture-map.md:48` | The Docker command starts PostgreSQL and Gunicorn in one container, but the map’s claim that this is a database connection is only an inference from the container setup; the configured database URL defaults to localhost. | `Dockerfile:2, 7`; `app/config.py:4` |

The diagram also omits the `/invoices` billing route and its payment API call (`app/__init__.py:10–11`; `app/billing.py:10–16`).
