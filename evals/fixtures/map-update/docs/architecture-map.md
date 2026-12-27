# Repair Desk architecture map

> Marked by a script. Rows marked STALE cite code that changed after they were recorded. Files added since then that this map does not cover: `app/billing.py`, `app/references.py`. Unmarked rows are not verified, and the diagram may describe stale rows.

Repair Desk is a Flask API for property managers to track repair work orders.
It stores tenant, company, contractor, and work-order data in PostgreSQL.

```text
HTTP clients / inbound email
            |
            v
    Flask API + escalation thread
       |       |        |
       v       v        v
  PostgreSQL  local     mail API
              uploads
```

## Parts

| Part | What it does | Code |
| - | - | - |
| Flask app | Builds the app, registers route blueprints, starts escalation loop | `app/__init__.py:8-14` **STALE: cited code changed** |
| Authentication | Logs users in and derives a user and company from bearer tokens | `app/auth.py:13-26, 29-36` **STALE: cited code changed** |
| Work orders API | Lists, searches, reads, updates, and creates work orders | `app/workorders.py:10-60` **STALE: cited code changed** |
| Inbound email | Matches an inbox to a company and creates an open work order | `app/webhooks.py:9-19` **STALE: cited code changed** |
| Attachments API | Saves and serves photo files from local disk | `app/attachments.py:12-28` **STALE: cited code changed** |
| Escalation loop | Checks open orders every five minutes and notifies assigned contractors after 48 hours | `app/escalation.py:8-22` |
| Database access | Opens PostgreSQL connections and executes parameterized queries | `app/db.py:7-14` |
| Contractor notification | Looks up a contractor email and posts a notification to the mail API | `app/notify.py:7-11` **STALE: cited code changed** |
| Relational schema | Defines companies, users, contractors, work orders, and comments | `schema.sql:1-11` |
| Container runtime | Installs PostgreSQL and Python dependencies, then runs Gunicorn | `Dockerfile:1-7` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| Flask app | Route blueprints | Registers auth, work-order, attachment, and webhook routes | `app/__init__.py:11-12` **STALE: cited code changed** |
| Flask app | Escalation loop | Starts a daemon thread during app creation | `app/__init__.py:13` **STALE: cited code changed** |
| Auth routes | PostgreSQL | Login reads user credentials | `app/auth.py:29-36` **STALE: cited code changed** |
| Work orders API | PostgreSQL | Reads and writes work orders and comments | `app/workorders.py:16-60` **STALE: cited code changed** |
| Work orders API | Contractor notification | Notifies an assigned contractor after order creation | `app/workorders.py:58-59` **STALE: cited code changed** |
| Inbound email | PostgreSQL | Resolves the recipient inbox and inserts a work order | `app/webhooks.py:13-20` |
| Attachments API | Local filesystem | Writes uploaded photos and serves requested files | `app/attachments.py:19-20, 24-28` **STALE: cited code changed** |
| Escalation loop | PostgreSQL | Selects open orders and checks whether each is older than 48 hours | `app/escalation.py:8-12` |
| Escalation loop | Contractor notification | Sends a notification for each overdue order with a contractor | `app/escalation.py:13-14` |
| Database access | PostgreSQL | Connects using `DATABASE_URL` and executes each query | `app/db.py:4, 7-14` |
| Contractor notification | PostgreSQL | Reads the contractor email address | `app/notify.py:4-5` |
| Contractor notification | Mail API | Posts an email request to the configured mail endpoint | `app/notify.py:9-11` **STALE: cited code changed** |
| Container runtime | Gunicorn | Starts four Gunicorn workers serving the Flask app | `Dockerfile:7` |

## Not verified

- The README documents running one container locally; production deployment, networking,
  persistence, and scaling are (inferred) and not established by repository code.
- The mail endpoint is configured as an example URL; a working provider integration is
  (inferred) and not established by repository code.
