# Repair Desk architecture map

Repair Desk is a Flask API for property managers to track repair work orders.
It stores tenant, company, contractor, and work-order data in PostgreSQL, and photos in S3.

```text
HTTP clients / inbound email
            |
            v
         Flask API
     |       |        |       |
     v       v        v       v
PostgreSQL  Amazon S3  chat   payment
                       hook   API
```

## Parts

| Part | What it does | Code |
| - | - | - |
| Flask app | Builds the app and registers authentication, work-order, attachment, webhook, and billing routes | `app/__init__.py:7-11` |
| Authentication | Hashes passwords, issues bearer tokens, and resolves user and company IDs from tokens | `app/auth.py:13-28, 31-41` |
| Work orders API | Lists, searches, reads, updates, and creates work orders; listing includes comments | `app/workorders.py:10-52` |
| Inbound email | Resolves an inbox to a company, creates an open work order, and posts to the chat hook | `app/webhooks.py:11-22` |
| Attachments API | Validates photo extension and size, uploads to S3, and redirects downloads to presigned URLs | `app/attachments.py:13-29` |
| Billing API | Sends a company's invoice amount to the configured payment API | `app/billing.py:10-16` |
| Work order references | Reads the highest reference for a company and returns the next integer | `app/references.py:4-7` |
| Escalation loop | Checks open orders every five minutes and notifies assigned contractors after 48 hours | `app/escalation.py:8-23` |
| Database access | Opens PostgreSQL connections and executes parameterized queries | `app/db.py:7-14` |
| Contractor notification | Looks up a contractor email and inserts an outbox record | `app/notify.py:4-7` |
| Relational schema | Defines companies, users, contractors, work orders, and comments | `schema.sql:1-11` |
| Container runtime | Installs PostgreSQL and Python dependencies, then starts PostgreSQL and four Gunicorn workers | `Dockerfile:1-7` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| Flask app | Route blueprints | Registers auth, work-order, attachment, webhook, and billing routes | `app/__init__.py:10-11` |
| Auth routes | PostgreSQL | Login reads the user record by email | `app/auth.py:31-41` |
| Work orders API | PostgreSQL | Reads and writes work orders and reads comments | `app/workorders.py:10-52` |
| Work orders API | Work order references | Generates a company-scoped reference before inserting a work order | `app/workorders.py:43-51` |
| Inbound email | PostgreSQL | Resolves the recipient inbox and inserts an open work order | `app/webhooks.py:11-20` |
| Inbound email | Work order references | Generates the reference for the newly created work order | `app/webhooks.py:18-20` |
| Inbound email | Chat hook | Posts a new repair request notice after inserting the work order | `app/webhooks.py:21` |
| Attachments API | Amazon S3 | Uploads photos and redirects downloads to presigned object URLs | `app/attachments.py:13-29` |
| Billing API | Payment API | Posts company ID and invoice cents, then returns the provider response | `app/billing.py:10-16` |
| Escalation loop | PostgreSQL | Selects open orders and checks whether each is older than 48 hours | `app/escalation.py:8-12` |
| Escalation loop | Contractor notification | Sends a notification for each overdue order with a contractor | `app/escalation.py:13-14` |
| Database access | PostgreSQL | Connects using `DATABASE_URL` and executes each query | `app/db.py:7-14` |
| Contractor notification | PostgreSQL | Reads the contractor email and inserts an outbox record | `app/notify.py:4-7` |
| Container runtime | Gunicorn | Starts four Gunicorn workers serving the Flask app | `Dockerfile:7` |

## Not verified

- The README documents running one container locally; production deployment, networking,
  persistence, and scaling are (inferred) and not established by repository code.
- The chat and payment URLs are example endpoints; working provider integrations are
  (inferred) and not established by repository code.
- No process that drains the notification outbox is established by the mapped application code.
