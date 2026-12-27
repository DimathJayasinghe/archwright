# Repair Desk architecture map

Repair Desk is a Flask API for company-scoped repair work orders, photos, and inbound email.
It stores structured records in PostgreSQL and sends contractor notifications through an HTTP mail API.

```text
Clients / inbound email
          |
          v
Flask app + blueprints -----> PostgreSQL
       |                     work orders, users,
       |                     contractors, comments
       +-----> filesystem uploads
       +-----> mail HTTP API
       ^
       |
background escalation loop
```

## Parts

| Part | What it does | Code |
| - | - | - |
| Flask app | Registers API blueprints and starts the escalation loop | `app/__init__.py:8-14` |
| Authentication | Logs in users and decodes bearer tokens to identify a company | `app/auth.py:13-26, app/auth.py:29-36` |
| Work orders API | Lists, searches, reads, updates, and creates company work orders | `app/workorders.py:10-13, app/workorders.py:16-60` |
| Attachments API | Saves and serves uploaded photos from a local upload directory | `app/attachments.py:12-28` |
| Inbound email API | Maps an email recipient to a company and creates an open work order | `app/webhooks.py:9-19` |
| Escalation loop | Checks open orders every five minutes and notifies for overdue assigned orders | `app/escalation.py:8-22` |
| Database access | Opens PostgreSQL connections and executes parameterized query calls | `app/db.py:7-14` |
| Relational schema | Defines companies, users, contractors, orders, and comments | `schema.sql:1-11` |
| Container startup | Installs PostgreSQL in the image and starts it with four Gunicorn workers | `Dockerfile:1-7` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| Flask app | API blueprints | Registers auth, work orders, attachments, and inbound email routes | `app/__init__.py:11-12` |
| Flask app | Escalation loop | Starts the daemon loop during app factory execution | `app/__init__.py:13` |
| API modules | PostgreSQL | Read and write records through the shared query helper | `app/db.py:7-14` |
| Work orders API | Mail API | Notifies a contractor after an assigned order is created | `app/workorders.py:58-60, app/notify.py:7-11` |
| Escalation loop | Mail API | Notifies the assigned contractor when an open order is over 48 hours old | `app/escalation.py:8-14, app/notify.py:7-11` |
| Attachments API | Local filesystem | Stores and retrieves files under the configured upload directory | `app/attachments.py:19-28` |
| Inbound email API | Work orders API | Reuses the per-company reference allocator when creating an order | `app/webhooks.py:15-18, app/workorders.py:10-13` |
| Container | Flask app | Runs the app factory under Gunicorn after starting PostgreSQL | `Dockerfile:2-7` |

## Not verified

- (inferred) The intended production topology, external database ownership, upload persistence,
  inbound webhook authentication, and mail provider behavior are not established by this repository.
- (inferred) The background escalation thread is started once per app factory invocation; with four
  Gunicorn workers this can create four independent polling loops.

## Keeping this map current

The pre-commit hook checks cited code and detects new source files. If it fails, inspect the affected
code, update the map citations or rows, then run:

```sh
python3 tools/map_check.py accept docs/architecture-map.md path:first-last
python3 tools/map_check.py check docs/architecture-map.md
```

For a new source file, add a covering row before accepting it:

```sh
python3 tools/map_check.py accept docs/architecture-map.md path/to/new_file.py
```

To enable the committed hook in a fresh clone, run:

```sh
git config core.hooksPath .githooks
```
