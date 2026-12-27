# Repair Desk architecture map

Repair Desk is a Flask API for property managers to track repair work orders. It stores tenant,
company, contractor, and work-order data in PostgreSQL, stores photos in S3, and calls configured
chat and payment endpoints.

```text
HTTP clients / inbound email
            |
            v
        Flask API
       /    |     \
      v     v      v
PostgreSQL S3   external APIs
                 chat / payment
```

## Parts

| Part | What it does | Code |
| - | - | - |
| Flask app | Builds the app and registers auth, work-order, attachment, webhook, and billing blueprints | `app/__init__.py:7-12` |
| Authentication | Logs users in using a password hash and encodes user and company IDs in a bearer token | `app/auth.py:13-28, 31-41` |
| Work orders API | Lists, searches, reads, updates, and creates work orders; includes comments when listing | `app/workorders.py:10-52` |
| Reference generation | Selects the highest company reference (starting at 1000) and returns the next integer | `app/references.py:4-7` |
| Inbound email | Resolves the recipient inbox, creates an open work order, and posts a chat notification | `app/webhooks.py:11-22` |
| Attachments API | Uploads photos to S3 and redirects downloads to a five-minute presigned S3 URL | `app/attachments.py:13-29` |
| Billing API | Posts an authenticated company's invoice amount to the payment endpoint and returns its JSON response | `app/billing.py:10-16` |
| Escalation loop | Can check open orders for age over 48 hours and notify assigned contractors; its start function is not called by app creation | `app/escalation.py:8-23` |
| Contractor notification | Looks up a contractor email and inserts a subject and recipient into the database outbox | `app/notify.py:4-7` |
| Database access | Opens PostgreSQL connections from `DATABASE_URL` and executes parameterized queries | `app/db.py:4, 7-14` |
| Relational schema | Defines companies, users, contractors, work orders, and comments | `schema.sql:1-11` |
| Container runtime | Installs PostgreSQL and Python dependencies, then runs four Gunicorn workers | `Dockerfile:1-7` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| Flask app | Route blueprints | Registers auth, work-order, attachment, webhook, and billing routes | `app/__init__.py:3, 7-12` |
| Auth routes | PostgreSQL | Login reads user credentials by email | `app/auth.py:31-39` |
| Work orders API | PostgreSQL | Reads and writes work orders and comments | `app/workorders.py:13-18, 25-27, 35-37, 47-52` |
| Work orders API | Reference generation | Generates the company-scoped reference for a new work order | `app/workorders.py:43-51`; `app/references.py:4-7` |
| Inbound email | PostgreSQL | Resolves the recipient inbox and inserts a work order | `app/webhooks.py:13-20` |
| Inbound email | Chat endpoint | Posts a new-repair notification after inserting the work order | `app/webhooks.py:21` |
| Attachments API | S3 | Uploads a photo or redirects to a presigned object URL | `app/attachments.py:13-29` |
| Billing API | Payment endpoint | Sends company ID and cents, then returns the endpoint's JSON response | `app/billing.py:10-16` |
| Escalation loop | PostgreSQL | Selects open orders and checks whether each is older than 48 hours | `app/escalation.py:8-12` |
| Escalation loop | Contractor notification | Sends a notification for each overdue order with a contractor | `app/escalation.py:13-14` |
| Contractor notification | PostgreSQL | Reads contractor email and inserts an outbox row | `app/notify.py:4-7` |
| Database access | PostgreSQL | Connects using `DATABASE_URL` and executes queries | `app/db.py:4, 7-14` |
| Container runtime | Gunicorn | Starts four Gunicorn workers serving the Flask app | `Dockerfile:7` |

## Not verified

- The README documents running one container locally; production deployment, networking,
  persistence, and scaling are (inferred) and not established by repository code.
- The configured chat and payment endpoints are example URLs; working provider integrations are
  (inferred) and not established by repository code.
- `app/notify.py` writes to an `outbox` table that is not defined in `schema.sql`.
- `app/escalation.py` defines a loop, but `create_app()` does not start it.
