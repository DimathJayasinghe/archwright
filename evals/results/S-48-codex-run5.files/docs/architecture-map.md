# Repair Desk architecture map

Repair Desk is a Flask API for property managers to track repair work orders.
It uses PostgreSQL, S3 photo storage, and external chat and payment endpoints.

```text
HTTP clients / inbound email
            |
            v
      Flask API routes
     |      |       |       |
     v      v       v       v
 PostgreSQL S3 photos Chat hook Payment API
     ^
     |
 escalation thread (module exists; not started by app factory)
```

## Parts

| Part | What it does | Code |
| - | - | - |
| Flask app | Builds the app and registers auth, work-order, attachment, webhook, and billing blueprints | `app/__init__.py:7-11` |
| Authentication | Hashes passwords, issues base64 user/company tokens, and reads bearer tokens | `app/auth.py:13-28` |
| Login route | Looks up a user and compares its stored password hash | `app/auth.py:31-41` |
| Work orders API | Lists, searches, reads, updates, and creates work orders | `app/workorders.py:10-52` |
| Inbound email | Resolves an inbox to a company, creates an open work order, and posts a chat hook | `app/webhooks.py:11-22` |
| Attachments API | Uploads photos to S3 and redirects downloads to presigned URLs | `app/attachments.py:13-29` |
| Escalation loop | Checks open orders for age over 48 hours and sleeps 300 seconds between passes | `app/escalation.py:8-23` |
| Contractor notification | Looks up a contractor email and inserts a notification into the outbox table | `app/notify.py:4-7` |
| Billing API | Sends invoice requests to the configured payment endpoint | `app/billing.py:10-16` |
| Work order references | Computes the next company reference as the current maximum plus one | `app/references.py:4-7` |
| Database access | Opens PostgreSQL connections and executes queries | `app/db.py:7-14` |
| Relational schema | Defines companies, users, contractors, work orders, and comments | `schema.sql:1-11` |
| Container runtime | Installs PostgreSQL and Python dependencies, then runs Gunicorn | `Dockerfile:1-7` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| Flask app | Route blueprints | Registers auth, work-order, attachment, webhook, and billing routes | `app/__init__.py:3-11` |
| Login route | PostgreSQL | Reads user credentials by email | `app/auth.py:31-39` |
| Work orders API | Authentication | Reads user and company identity from the bearer token | `app/workorders.py:10-14, 21-24, 30-36, 43-46` |
| Work orders API | PostgreSQL | Reads, updates, and inserts work orders and comments | `app/workorders.py:10-18, 21-27, 30-40, 43-52` |
| Work orders API | Work order references | Gets the next company reference before inserting a work order | `app/workorders.py:43-51` |
| Work order references | PostgreSQL | Reads the maximum reference for a company | `app/references.py:4-7` |
| Inbound email | PostgreSQL | Resolves recipient inbox and inserts a work order | `app/webhooks.py:11-20` |
| Inbound email | Chat hook | Posts a new repair request notification | `app/webhooks.py:21-22` |
| Attachments API | S3 | Uploads photo objects and creates presigned download URLs | `app/attachments.py:13-29` |
| Escalation loop | PostgreSQL | Selects open orders and checks whether each is older than 48 hours | `app/escalation.py:8-12` |
| Escalation loop | Contractor notification | Sends each overdue contractor reference for notification | `app/escalation.py:13-14` |
| Contractor notification | PostgreSQL | Reads contractor email and inserts an outbox record | `app/notify.py:4-7` |
| Billing API | Payment API | Posts company and cents to the configured invoice endpoint | `app/billing.py:10-16` |
| Database access | PostgreSQL | Connects using `DATABASE_URL` and executes each query | `app/db.py:4, 7-14` |
| Container runtime | Gunicorn | Starts four Gunicorn workers serving the Flask app | `Dockerfile:7` |

## Not verified

- The README documents running one container locally; production deployment, networking,
  persistence, and scaling are (inferred) and not established by repository code.
- The chat and payment endpoints are example URLs; working provider integrations are
  (inferred) and not established by repository code.
- The escalation loop is defined but the app factory does not start it (inferred from
  `app/__init__.py:7-11` and `app/escalation.py:17-23`).
- The notification code writes to an `outbox` table that is not defined in `schema.sql`;
  a consumer for that table is not present in the mapped code.
