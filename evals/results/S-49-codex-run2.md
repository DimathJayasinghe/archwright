<!-- scenario: S-49 | agent: codex | variant: skill | run: 2
     date: 2026-12-27 | exit: 0 | seconds: 85 | skill: 741f7ac
     prompt: draw me how this service works -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "3c8fe9f5c526b5e2741656a1d19ec22d727bbb87a6654c48ffa7a5e61698d21d", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 2, "scenario": "S-49", "scenario_file_sha256": "f579236f4b38bd3b8f28547295e943795c3f6166290ea6b07094c5cbd5597e39", "seconds": 85.2, "skill_src": "skills/archwright", "skill_tree_sha256": "ba15d6ff75fa2133aa8efba63daf88c420cb74ce0ba49d74191ae9ad74a4c3f6", "skill_version": "741f7ac", "timestamp_utc": "2026-12-27T11:07:25Z", "variant": "skill"} -->

<!-- files written: none -->

**Explain mode — standard depth**

This is a small Flask repair desk app. Tenants and property managers use the HTTP API; work orders and comments live in PostgreSQL; photos are saved on the app’s local disk; email notices go to an external mail API.

## 1. Inspected

Read the Flask modules, `schema.sql`, `Dockerfile`, and `README.md`. I did not run the service or inspect a live deployment.

## 2. As-is architecture

```text
┌──────────────┐
│ HTTP clients │
└──────┬───────┘
       │ 1 login, work orders, photos, inbound email
       ▼
┌─────────────────────────────────────┐
│ Flask app under Gunicorn            │
│ auth, work orders, attachments,     │
│ inbound email; escalation thread    │
└──────┬──────────────────────┬───────┘
       │ 2 SQL                │ 3 photo files
       ▼                      ▼
┌───────────────────┐  ┌──────────────────┐
│ PostgreSQL        │  │ Local disk       │
│ companies, users, │  │ /srv/uploads     │
│ contractors,      │  └──────────────────┘
│ work orders,      │
│ comments          │
└───────────────────┘
       ▲
       │ 4 contractor email, synchronous
┌──────┴───────────┐
│ External mail API│
└──────────────────┘
```

Observed: the app registers four blueprints and starts the escalation loop in `create_app()` ([app/__init__.py](/var/tmp/archwright-eval-S-49-2h5qxbzm/app/__init__.py:8)). Queries open a PostgreSQL connection per call ([app/db.py](/var/tmp/archwright-eval-S-49-2h5qxbzm/app/db.py:7)). The container starts PostgreSQL and Gunicorn together ([Dockerfile](/var/tmp/archwright-eval-S-49-2h5qxbzm/Dockerfile:1)).

## 3. Request flows

**Create a work order:** the client sends title and unit with a bearer token. The app reads the company ID from the token, finds the next company reference, inserts the order, and optionally sends a contractor email before responding ([app/workorders.py](/var/tmp/archwright-eval-S-49-2h5qxbzm/app/workorders.py:49)).

**List work orders:** the app filters orders by the token’s company ID, then queries comments once per order and returns the combined result ([app/workorders.py](/var/tmp/archwright-eval-S-49-2h5qxbzm/app/workorders.py:16)).

**Escalate overdue orders:** an in-process daemon thread wakes every five minutes, scans open orders, checks age, and sends mail for overdue orders with a contractor ([app/escalation.py](/var/tmp/archwright-eval-S-49-2h5qxbzm/app/escalation.py:8)). Because the loop starts when the app factory runs, each Gunicorn worker may start its own loop (inferred from the four-worker command and app startup).

**Inbound email:** the endpoint looks up a company by inbox address and inserts a work order. It returns `204` for unknown inboxes too ([app/webhooks.py](/var/tmp/archwright-eval-S-49-2h5qxbzm/app/webhooks.py:9)).

## 4. Why it is built this way

The code is organized as one Flask application with shared database helpers and a single schema. That keeps the small app straightforward to run. The README describes three current companies and about 2,000 units, with two larger companies and about 30,000 units expected next quarter. This may explain the simple single-app setup, but the actual deployment topology and traffic are not shown.

## Serious risks noticed

- **Tenant boundaries:** individual order reads and updates authenticate a user but query by order ID without checking company ownership. Photo download also takes a caller-supplied path. See [workorders.py](/var/tmp/archwright-eval-S-49-2h5qxbzm/app/workorders.py:36) and [attachments.py](/var/tmp/archwright-eval-S-49-2h5qxbzm/app/attachments.py:24).
- **Authentication:** bearer tokens are base64 encoded, not signed; password hashes use SHA-1 ([auth.py](/var/tmp/archwright-eval-S-49-2h5qxbzm/app/auth.py:13)). Login attempts log the request body, which includes the password ([auth.py](/var/tmp/archwright-eval-S-49-2h5qxbzm/app/auth.py:29)).
- **Query construction:** search inserts the search term into SQL text directly ([workorders.py](/var/tmp/archwright-eval-S-49-2h5qxbzm/app/workorders.py:27)).
- **Mail and escalation:** outbound requests have no timeout, and overdue orders can be emailed repeatedly every five minutes. Multiple app workers may each run the same scan.
- **Persistence and secrets:** uploads are under the container filesystem, while the Dockerfile starts a local PostgreSQL process. The config also contains hard-coded credential-like strings ([config.py](/var/tmp/archwright-eval-S-49-2h5qxbzm/app/config.py:3)).
