# Repair Desk architecture map

Repair Desk accepts property repair work orders through its HTTP API and inbound email.
It stores tenant/company/work-order data in PostgreSQL, photos on local disk, and sends
contractor notifications through an external mail API.

```text
HTTP clients ──> Flask app ──> PostgreSQL
                     ├──────> local photo directory
                     └──────> mail API
                  startup ──> escalation thread ──> PostgreSQL + mail API
```

## Parts

| Part | What it does | Code |
| - | - | - |
| Flask app | Creates the app, registers route blueprints, and starts escalation. | `app/__init__.py:1-14` |
| Authentication | Handles login and derives the current user/company from a bearer token. | `app/auth.py:13-36` |
| Work orders | Lists, searches, reads, updates, and creates company work orders; loads comments. | `app/workorders.py:10-60` |
| Photo attachments | Accepts image uploads and serves files from the configured upload directory. | `app/attachments.py:8-28` |
| Inbound email webhook | Resolves an inbox to a company and creates an open work order. | `app/webhooks.py:6-19` |
| Database access | Opens PostgreSQL connections and executes parameterized or supplied SQL. | `app/db.py:1-14` |
| Escalation loop | Checks open orders every five minutes and notifies contractors for orders older than 48 hours. | `app/escalation.py:8-23` |
| Contractor notifier | Looks up a contractor email and posts a notification to the mail API. | `app/notify.py:1-11` |
| Relational schema | Defines companies, users, contractors, work orders, and comments. | `schema.sql:1-11` |
| Container entry point | Installs runtime dependencies, starts PostgreSQL, and launches Gunicorn. | `Dockerfile:1-7` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| Flask app | Route blueprints | Registers auth, work-order, attachment, and webhook routes. | `app/__init__.py:3-13` |
| Auth routes | PostgreSQL | Login fetches a user by email and compares the stored password hash. | `app/auth.py:29-36` |
| Work-order routes | Auth helper | Protected order routes resolve the bearer token to a user/company. | `app/workorders.py:16-20, 27-30, 36-39, 49-52` |
| Work-order routes | PostgreSQL | Reads and writes work orders and comments, scoped by company for list/search/create. | `app/workorders.py:10-13, 16-24, 27-34, 36-46, 49-57` |
| Work-order routes | Contractor notifier | Creating an assigned work order sends a contractor notification. | `app/workorders.py:49-60` |
| Attachment routes | Local photo directory | Upload saves under the order ID; download serves a path from the configured directory. | `app/attachments.py:12-28` |
| Inbound email webhook | PostgreSQL | Maps the recipient inbox to a company and inserts a work order. | `app/webhooks.py:9-19` |
| Inbound email webhook | Work-order reference helper | Generates the next company reference before inserting the order. | `app/webhooks.py:3-4, 15-18` |
| Escalation thread | PostgreSQL | Reads open work orders and checks their age. | `app/escalation.py:8-12, 17-23` |
| Escalation thread | Contractor notifier | Sends a notification when an open order is overdue and assigned. | `app/escalation.py:8-15` |
| Contractor notifier | PostgreSQL | Looks up the contractor email by ID. | `app/notify.py:7-8` |
| Contractor notifier | External mail API | Posts a message with the configured authorization header. | `app/notify.py:7-11` |
| Database access | PostgreSQL | Connects using the configured database URL and runs SQL. | `app/db.py:1-14` |

## Not verified

- (inferred) The README's Docker command is the intended local deployment path; production
  hosting, persistent volume setup for uploads, and database lifecycle are not documented.
- (inferred) No CI configuration is present in the tracked repository files inspected.
