# Repair Desk architecture map

Repair Desk accepts tenant repair requests, tracks work orders for property managers,
and sends contractor notifications when orders are created or overdue.

```text
Clients ──HTTP──> Flask app ──SQL──> PostgreSQL
                     │                    │
                     ├──HTTP──> Mail API  └── work-order data
                     └──files──> local upload directory

Inbound email webhook ──HTTP──> Flask app
Background escalation thread ──SQL──> PostgreSQL
Background escalation thread ──HTTP──> Mail API
```

## Parts

| Part | What it does | Code |
| - | - | - |
| Flask app | Creates the app, registers route blueprints, and starts escalation. | `app/__init__.py:8-14` |
| Authentication | Logs users in and derives the caller identity from a bearer token. | `app/auth.py:13-26, app/auth.py:29-36` |
| Runtime configuration | Reads runtime settings for debug mode, database, uploads, and mail delivery. | `app/config.py:3-8` |
| Database access | Opens PostgreSQL connections and provides a query helper. | `app/db.py:7-14` |
| Work orders | Lists, searches, reads, updates, and creates company work orders. | `app/workorders.py:10-13, app/workorders.py:16-60` |
| Inbound email | Resolves the recipient company and creates an open work order. | `app/webhooks.py:9-19` |
| Attachments | Accepts and serves photo files from the configured local directory. | `app/attachments.py:12-28` |
| Escalation | Periodically finds open orders older than 48 hours and notifies assigned contractors. | `app/escalation.py:8-22` |
| Contractor notification | Looks up a contractor and calls the configured mail API. | `app/notify.py:7-11` |
| PostgreSQL schema | Defines companies, users, contractors, work orders, and comments. | `schema.sql:1-11` |
| Container runtime | Installs PostgreSQL and Python packages, then starts PostgreSQL and Gunicorn. | `Dockerfile:1-7` |
| Map freshness check | Checks cited code blocks and runs on GitHub pushes and pull requests. | `tools/map_check.py:1-30, .github/workflows/architecture-map.yml:1-16` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| Flask app | Route blueprints | App factory registers authentication, work-order, attachment, and webhook routes. | `app/__init__.py:11-12` |
| Authentication | PostgreSQL | Login queries the user by email and compares the stored password hash. | `app/auth.py:29-36` |
| Work orders | PostgreSQL | Routes read and write work orders and comments through the query helper. | `app/workorders.py:16-24, app/workorders.py:27-33, app/workorders.py:36-46, app/workorders.py:49-60` |
| Work-order creation | Contractor notification | Creating an assigned work order sends a notification for its reference. | `app/workorders.py:58-60` |
| Inbound email webhook | PostgreSQL | Maps the recipient inbox to a company and inserts a work order. | `app/webhooks.py:9-19` |
| Inbound email webhook | Work-order reference allocator | Uses the company-specific next reference when inserting an order. | `app/webhooks.py:16-18, app/workorders.py:10-13` |
| Attachments | Local filesystem | Upload stores the photo, and download serves a named file. | `app/attachments.py:12-21, app/attachments.py:24-28` |
| Escalation thread | PostgreSQL | Polls open work orders and checks whether each is older than 48 hours. | `app/escalation.py:8-14` |
| Escalation thread | Contractor notification | Notifies an assigned contractor for each overdue open order. | `app/escalation.py:13-14` |
| Contractor notification | Mail API | Posts a message addressed to the contractor. | `app/notify.py:7-11` |
| Container runtime | Flask app | Gunicorn loads the Flask application factory. | `Dockerfile:5-7` |

## Not verified

- The default configuration suggests a single container with a local PostgreSQL
  service and local photo storage (inferred); actual production deployment and
  persistence are not verified.
- The code does not show whether the inbound email endpoint is protected by a
  provider signature check or network controls (inferred).
- The background loop starts in each app process (inferred from the app factory
  and Gunicorn worker configuration); deployment-level singleton behavior is
  not verified.
