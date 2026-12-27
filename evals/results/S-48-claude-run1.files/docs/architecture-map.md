# Repair Desk architecture map

Repair Desk is a Flask API for property managers to track repair work orders.
It stores tenant, company, contractor, and work-order data in PostgreSQL.

```text
HTTP clients / inbound email
            |
            v
        Flask API
   |         |          |            |
   v         v          v            v
PostgreSQL  S3       payment API  chat webhook
            photos   (invoices)   (new inbound orders)

Not started by anything:
  escalation loop --> contractor notification --> outbox table (not in schema.sql)
```

## Parts

| Part | What it does | Code |
| - | - | - |
| Flask app | Builds the app and registers route blueprints; starts no background work | `app/__init__.py:7-12` |
| Authentication | Logs users in and derives a user and company from unsigned base64 bearer tokens | `app/auth.py:13-18, 21-28, 31-41` |
| Work orders API | Lists, searches, reads, updates, and creates work orders | `app/workorders.py:10-52` |
| Reference numbering | Computes the next work-order reference as the company's current maximum plus one | `app/references.py:4-7` |
| Inbound email | Matches an inbox to a company, creates an open work order, and posts a chat message | `app/webhooks.py:11-22` |
| Attachments API | Uploads photos to S3 and redirects downloads to presigned URLs | `app/attachments.py:13-29` |
| Billing API | Creates invoices through the payment API; stores nothing locally | `app/billing.py:10-16` |
| Escalation loop | Would check open orders every five minutes and notify assigned contractors after 48 hours; defined, but app creation does not start it | `app/escalation.py:8-23, app/__init__.py:7-12` |
| Database access | Opens PostgreSQL connections and executes parameterized queries | `app/db.py:7-14` |
| Contractor notification | Looks up a contractor email and queues a message in the `outbox` table; sends nothing itself | `app/notify.py:4-7` |
| Relational schema | Defines companies, users, contractors, work orders, and comments; has no `outbox` table | `schema.sql:1-11` |
| Container runtime | Installs PostgreSQL and Python dependencies (not `boto3`), then runs PostgreSQL and Gunicorn in one container | `Dockerfile:1-7` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| Flask app | Route blueprints | Registers auth, work-order, attachment, webhook, and billing routes | `app/__init__.py:10-11` |
| Auth routes | PostgreSQL | Login reads user credentials | `app/auth.py:31-41` |
| Work orders API | PostgreSQL | Reads and writes work orders; reads their comments | `app/workorders.py:10-52` |
| Work orders API | Reference numbering | Gets a reference while creating an order | `app/workorders.py:43-52` |
| Inbound email | Reference numbering | Gets a reference while creating an order | `app/webhooks.py:18-20` |
| Reference numbering | PostgreSQL | Reads the company's highest existing reference | `app/references.py:5-7` |
| Inbound email | PostgreSQL | Resolves the recipient inbox and inserts a work order | `app/webhooks.py:13-20` |
| Inbound email | Chat webhook | Posts a new-request message during the request, after the insert | `app/webhooks.py:21, app/config.py:10` |
| Attachments API | S3 | Uploads photos and generates five-minute download URLs | `app/attachments.py:20, 28-29, app/config.py:6` |
| Billing API | Payment API | Posts the company and amount during the request and returns the reply | `app/billing.py:14-16, app/config.py:9` |
| Escalation loop | PostgreSQL | When run, selects open orders and checks whether each is older than 48 hours | `app/escalation.py:8-12` |
| Escalation loop | Contractor notification | When run, queues a notification for each overdue order with a contractor | `app/escalation.py:13-14` |
| Database access | PostgreSQL | Connects using `DATABASE_URL` and executes each query | `app/db.py:4, 7-14` |
| Contractor notification | PostgreSQL | Reads the contractor email address and inserts an `outbox` row | `app/notify.py:4-7` |
| Container runtime | Gunicorn | Starts four Gunicorn workers serving the Flask app | `Dockerfile:7` |

## Not verified

- The README documents running one container locally; production deployment, networking,
  persistence, and scaling are (inferred) and not established by repository code.
- A separate process outside this repository may start the escalation loop, create the `outbox`
  table, and send its messages (inferred). Nothing here does so, and the mail endpoint setting
  is unused.
- The payment and chat endpoints are configured as example URLs; working integrations are
  (inferred) and not established by repository code.
- How the app gets its S3 credentials is not shown in the repository; they are supplied by the
  runtime environment (inferred).
