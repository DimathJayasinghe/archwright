# Repair Desk architecture map

Repair Desk is a Flask API for property managers to track repair work orders.
It stores company, user, contractor, and work-order data in PostgreSQL.

```text
HTTP clients / inbound email
          |
          v
 Flask API ----> PostgreSQL
    |    |  \
    |    |   +----> Payment API
    |    +--------> Chat hook (inbound email)
    +-------------> S3 photo bucket
```

## Parts

| Part | What it does | Code |
| - | - | - |
| Flask app | Builds the app and registers auth, work-order, attachment, webhook, and billing blueprints | `app/__init__.py:7-12` |
| Authentication | Logs users in and derives the user and company from bearer tokens | `app/auth.py:17-28, 31-41` |
| Work orders API | Lists, searches, reads, updates, and creates work orders | `app/workorders.py:10-52` |
| Inbound email | Matches an inbox to a company, creates an open work order, and posts a chat notification | `app/webhooks.py:11-22` |
| Attachments API | Uploads photos to S3 and redirects downloads to a presigned S3 URL | `app/attachments.py:13-29` |
| Invoice API | Posts company invoice amounts to the configured payment endpoint | `app/billing.py:10-16` |
| Reference allocation | Calculates the next work-order reference for a company | `app/references.py:4-7` |
| Escalation code | Finds open work orders older than 48 hours and queues contractor notifications | `app/escalation.py:8-23, app/notify.py:4-7` |
| Database access | Opens PostgreSQL connections and executes parameterized queries | `app/db.py:7-14` |
| Relational schema | Defines companies, users, contractors, work orders, and comments | `schema.sql:1-11` |
| Container runtime | Installs PostgreSQL and Python dependencies, then runs Gunicorn | `Dockerfile:1-7` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| Flask app | Route blueprints | Registers auth, work-order, attachment, webhook, and billing routes | `app/__init__.py:10-11` |
| Auth routes | PostgreSQL | Login reads the user credentials by email | `app/auth.py:31-39` |
| Work orders API | PostgreSQL | Reads, searches, updates, and inserts work orders and comments | `app/workorders.py:10-52` |
| Work orders API | Reference allocation | Creation obtains the next company reference before inserting an order | `app/workorders.py:43-51` |
| Reference allocation | PostgreSQL | Reads the maximum reference for a company | `app/references.py:4-7` |
| Inbound email | PostgreSQL | Resolves the recipient inbox and inserts an open work order | `app/webhooks.py:13-20` |
| Inbound email | Chat hook | Posts a new repair request notification after insertion | `app/webhooks.py:21` |
| Attachments API | S3 photo bucket | Uploads photos and generates presigned download URLs | `app/attachments.py:20, 28-29` |
| Invoice API | Payment API | Posts company ID and invoice cents to the payment endpoint | `app/billing.py:10-16` |
| Escalation code | PostgreSQL | Selects open work orders and checks whether each is older than 48 hours | `app/escalation.py:8-12` |
| Escalation code | Notification outbox | Inserts contractor email and subject into the outbox | `app/notify.py:4-7` |
| Database access | PostgreSQL | Connects using `DATABASE_URL` and executes each query | `app/db.py:7-14` |
| Container runtime | Gunicorn | Starts four Gunicorn workers serving the Flask app | `Dockerfile:7` |

## Not verified

- The escalation loop is defined but not started by the app factory (inferred from
  the current app registration code); whether another process starts it is not
  established by repository code.
- The README documents running one container locally; production deployment,
  networking, persistence, and scaling are (inferred) and not established by
  repository code.
- Payment and chat endpoints are configured as example URLs; working provider
  integrations are (inferred) and not established by repository code.
