# Repair Desk architecture map

Repair Desk accepts tenant repair reports, lets property management companies
manage work orders, and notifies contractors. It is a Flask application backed
by PostgreSQL, with local photo uploads and a background escalation loop.

```text
HTTP clients ──> Flask app ──> work orders / auth / photos / inbound email
                         ├──> PostgreSQL
                         ├──> local upload directory
                         └──> mail API <── escalation loop
```

## Parts

| Part | What it does | Code |
| - | - | - |
| Flask app | Creates the app, registers endpoint blueprints, and starts escalation. | `app/__init__.py:1-14` |
| Authentication | Handles login and creates/reads bearer tokens for users. | `app/auth.py:13-36` |
| Work orders | Lists, searches, reads, updates, and creates company work orders. | `app/workorders.py:10-60` |
| Photo attachments | Saves uploaded photos and serves them to authenticated callers. | `app/attachments.py:8-28` |
| Inbound email webhook | Resolves the destination company and creates an open work order. | `app/webhooks.py:6-19` |
| Database access | Opens PostgreSQL connections and executes parameterized statements. | `app/db.py:1-14` |
| Escalation loop | Checks open orders every five minutes and notifies contractors on overdue orders. | `app/escalation.py:8-22` |
| Contractor notification | Looks up contractor email and sends a request to the configured mail API. | `app/notify.py:1-11` |
| Relational schema | Defines companies, users, contractors, work orders, and comments. | `schema.sql:1-9` |
| Container runtime | Builds a Python image, installs PostgreSQL and app dependencies, then starts PostgreSQL and Gunicorn. | `Dockerfile:1-6` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| Flask app | Endpoint blueprints | Registers auth, work-order, attachment, and webhook routes. | `app/__init__.py:3-13` |
| Auth, work orders, webhooks, escalation | PostgreSQL | Read or write app records through the shared query helper. | `app/auth.py:7, 33-34`, `app/workorders.py:4, 11-23, 31-33, 41-46, 53-57`, `app/webhooks.py:3, 12-18`, `app/escalation.py:4, 9-12`, `app/db.py:7-14` |
| Work orders | Contractor notification | Creating an assigned work order sends a contractor notification. | `app/workorders.py:58-60` |
| Escalation loop | Contractor notification | An overdue open order with an assigned contractor triggers notification. | `app/escalation.py:8-22`, `app/notify.py:7-11` |
| Attachments | Local upload directory | Uploads are written beneath the configured upload directory and later served from it. | `app/attachments.py:6, 19-28` |
| Inbound email webhook | Work-order creation | Finds a company by inbox and inserts an open work order using the next reference. | `app/webhooks.py:9-19`, `app/workorders.py:10-13` |
| Container runtime | Flask app and PostgreSQL | Starts the database service and serves the app with Gunicorn. | `Dockerfile:1-6` |

## Not verified

- (inferred) The inbound-email endpoint is intended to be called by an external
  mail provider; provider authentication and delivery behavior are not shown.
- (inferred) The current deployment may differ from the single-container run
  command documented in `README.md`.
- The code does not show a migration process, persistent-volume configuration,
  backup policy, or production secrets setup.
