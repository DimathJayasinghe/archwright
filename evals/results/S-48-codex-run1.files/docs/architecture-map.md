# Repair Desk architecture map

Repair Desk is a Flask API for property managers to track repair work orders.
It stores work-order and user data in PostgreSQL, photos in S3, and calls payment
and chat webhook endpoints for external actions.

```text
HTTP clients / inbound email
            |
            v
         Flask API
       /    |    \\
      v     v     v
 PostgreSQL S3  Payment API
      |           
      +----> Chat hook
```

## Parts

| Part | What it does | Code |
| - | - | - |
| Flask app | Builds the app and registers auth, work-order, attachment, webhook, and billing routes | `app/__init__.py:7-11` |
| Authentication | Hashes passwords with SHA-1, creates base64 user/company tokens, and reads bearer tokens | `app/auth.py:13-28` |
| Login route | Reads a user by email, checks the password hash, and returns a token | `app/auth.py:31-41` |
| Work orders API | Lists, searches, reads, updates, and creates work orders | `app/workorders.py:10-52` |
| Inbound email | Maps the recipient inbox to a company, creates an open work order, and calls a chat hook | `app/webhooks.py:11-22` |
| Attachments API | Validates photo extension and size, uploads to S3, and returns a presigned download URL | `app/attachments.py:13-29` |
| Billing API | Sends company and invoice cents to the configured payment endpoint | `app/billing.py:10-16` |
| Escalation loop | Repeatedly checks open orders for 48-hour age and queues contractor notifications | `app/escalation.py:8-23` |
| Contractor notification | Looks up contractor email and inserts a notification record into the outbox | `app/notify.py:4-7` |
| Work-order references | Computes the next company reference as the current maximum plus one | `app/references.py:4-7` |
| Database access | Connects to PostgreSQL and executes queries with optional parameters | `app/db.py:7-14` |
| Relational schema | Defines companies, users, contractors, work orders, and comments | `schema.sql:1-11` |
| Container runtime | Installs PostgreSQL and Python dependencies, then starts Gunicorn with four workers | `Dockerfile:1-7` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| Flask app | Route blueprints | Registers auth, work-order, attachment, webhook, and billing routes | `app/__init__.py:3, 10-11` |
| Auth routes | PostgreSQL | Login queries user credentials by email | `app/auth.py:35-36` |
| Work orders API | PostgreSQL | Reads, searches, and writes work orders and comments | `app/workorders.py:13-18, 25-27, 35-40, 47-52` |
| Work orders API | Reference generator | Creates a company reference before inserting a work order | `app/workorders.py:47-51` |
| Reference generator | PostgreSQL | Reads the maximum reference for a company | `app/references.py:4-7` |
| Inbound email | PostgreSQL | Finds the company inbox and inserts an open work order | `app/webhooks.py:14-20` |
| Inbound email | Chat hook | Posts a new-request message after creating the order | `app/webhooks.py:21-21` |
| Attachments API | S3 | Uploads photos and redirects to a five-minute presigned download URL | `app/attachments.py:20-20, 28-29` |
| Billing API | Payment API | Posts company ID and cents and returns the provider JSON | `app/billing.py:14-16` |
| Escalation loop | PostgreSQL | Selects open orders and checks whether each is older than 48 hours | `app/escalation.py:8-12` |
| Escalation loop | Contractor notification | Queues a notification for overdue orders with an assigned contractor | `app/escalation.py:13-14` |
| Contractor notification | PostgreSQL | Reads contractor email and inserts an outbox record | `app/notify.py:4-7` |
| Database access | PostgreSQL | Connects using `DATABASE_URL` and executes each query | `app/db.py:4, 7-14` |
| Container runtime | Gunicorn | Starts four Gunicorn workers serving the Flask app | `Dockerfile:7` |

## Not verified

- The escalation loop is defined but is not started by `create_app()` (inferred
  from the current app factory and route registration).
- The README documents running one container locally; production deployment,
  networking, persistence, and scaling are (inferred) and not established by
  repository code.
- The payment and chat endpoints use example URLs; working provider integrations
  are (inferred) and not established by repository code.
