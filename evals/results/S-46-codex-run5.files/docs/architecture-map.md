# Repair Desk architecture map

Repair Desk is a Flask API for property companies to manage repair work orders.
It stores tenant/company data in PostgreSQL, accepts photos and inbound email, and
sends contractor notifications.

```text
Clients ──HTTP──> Flask blueprints ──SQL──> PostgreSQL
                      │   │
                      │   ├──photos──> local upload directory
                      │   ├──notify──> mail API
                      │   └──inbound email webhook
                      └──daemon loop──> overdue checks ──> mail API
```

## Parts

| Part | What it does | Code |
| - | - | - |
| Flask app | Creates the app, registers route blueprints, and starts the escalation loop. | `app/__init__.py:8-14` |
| Configuration | Reads debug and database settings and defines upload and mail settings. | `app/config.py:1-8` |
| Database access | Opens PostgreSQL connections and runs parameterized SQL queries. | `app/db.py:7-14` |
| Authentication | Handles login and derives the current user from a bearer token. | `app/auth.py:13-36` |
| Work orders | Lists, searches, reads, updates, and creates work orders. | `app/workorders.py:10-60` |
| Attachments | Accepts photos into a local directory and serves a requested file. | `app/attachments.py:9-28` |
| Contractor notification | Looks up a contractor email and posts a message to the mail API. | `app/notify.py:7-11` |
| Escalation loop | Checks open work orders periodically and notifies contractors for overdue orders. | `app/escalation.py:8-22` |
| Inbound email webhook | Resolves a company inbox and creates a work order from an email. | `app/webhooks.py:9-19` |
| Relational schema | Defines companies, users, contractors, work orders, and comments. | `schema.sql:1-11` |
| Container startup | Installs PostgreSQL and starts it with Gunicorn serving the app. | `Dockerfile:1-7` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| Flask app | Route blueprints | Registers auth, work order, attachment, and webhook routes. | `app/__init__.py:11-12` |
| Flask app | Escalation loop | Starts the background escalation thread during app creation. | `app/__init__.py:13` |
| Route handlers | Database access | Auth, work order, and webhook handlers call the shared query helper. | `app/auth.py:33-34, app/workorders.py:11-12, 19-23, 31-34, 41-43, 53-57, app/webhooks.py:12, 16-18` |
| Work order creation | Contractor notification | Sends a notification when the submitted work order has a contractor. | `app/workorders.py:58-59` |
| Escalation loop | Contractor notification | Sends notifications for open orders older than 48 hours with a contractor. | `app/escalation.py:11-14` |
| Contractor notification | Mail API | Posts recipient and work order reference to the configured mail endpoint. | `app/notify.py:9-11` |
| Attachment handler | Local upload directory | Writes uploaded photos and reads files for download. | `app/attachments.py:19-20, 27-28` |
| Database access | PostgreSQL | Connects using the configured database URL. | `app/db.py:4, 7-8` |
| Work order and comment handlers | Relational schema | Use work_orders and comments tables for listing and work order operations. | `app/workorders.py:19-23, 41-57, schema.sql:6-11` |

## Not verified

- (inferred) The runtime environment, database lifecycle, upload persistence, and
  mail provider behavior outside the checked-in Dockerfile and application code.
- (inferred) Whether an external email provider calls the inbound webhook and how
  that webhook is authenticated.
