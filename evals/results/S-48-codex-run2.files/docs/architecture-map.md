# Repair Desk architecture map

Repair Desk is a Flask API for property managers to track repair work orders and
submit invoices. It reads and writes PostgreSQL data and sends photos to S3.

```text
HTTP clients / inbound email
            |
            v
       Flask API
        |  |  |  \
        |  |  |   +------> payment API
        |  |  +----------> S3 photo bucket
        |  +-------------> chat hook (inbound email)
        +----------------> PostgreSQL
```

## Parts

| Part | What it does | Code |
| - | - | - |
| Flask app | Builds the app and registers auth, work-order, attachment, inbound-email, and billing routes | `app/__init__.py:7-11` |
| Authentication | Creates a base64-encoded user/company token and derives those IDs from the bearer header; token is not signed | `app/auth.py:17-28` |
| Authentication routes | Checks login credentials against the users table and returns a token | `app/auth.py:31-41` |
| Work orders API | Lists, searches, reads, updates, and creates work orders; listing also loads comments | `app/workorders.py:10-18, 21-27, 30-40, 43-52` |
| Inbound email | Resolves the recipient inbox and creates an open work order for a matching company | `app/webhooks.py:11-20` |
| Attachments API | Uploads photos to S3 and redirects downloads to a presigned S3 URL | `app/attachments.py:13-21, 24-29` |
| Billing API | Forwards invoice requests to the configured payment API | `app/billing.py:10-16` |
| Work-order references | Gets the highest reference for a company and returns the next integer | `app/references.py:4-7` |
| Database access | Opens PostgreSQL connections and executes parameterized queries | `app/db.py:7-14` |
| Contractor notification helper | Looks up a contractor address and inserts a notification record into `outbox` | `app/notify.py:4-7` |
| Relational schema | Defines companies, users, contractors, work orders, and comments | `schema.sql:1-11` |
| Container runtime | Installs PostgreSQL and Python dependencies, then runs four Gunicorn workers | `Dockerfile:1-7` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| Flask app | Route blueprints | Registers auth, work-order, attachment, inbound-email, and billing routes | `app/__init__.py:10-11` |
| Auth routes | PostgreSQL | Login reads user credentials | `app/auth.py:31-41` |
| Work orders API | PostgreSQL | Reads and writes work orders and comments | `app/workorders.py:13-18, 25-27, 35-40, 47-52` |
| Work orders API | Work-order references | Requests the next company reference during creation | `app/workorders.py:47-51` |
| Inbound email | PostgreSQL | Resolves the recipient inbox and inserts a work order | `app/webhooks.py:13-20` |
| Inbound email | Chat hook | Posts a new-repair message after inserting a work order | `app/webhooks.py:21` |
| Attachments API | S3 photo bucket | Uploads photos and creates presigned download URLs | `app/attachments.py:20, 28-29` |
| Billing API | Payment API | Posts company ID and invoice cents, then returns the API response | `app/billing.py:14-16` |
| Work-order references | PostgreSQL | Reads the company's current maximum reference | `app/references.py:4-7` |
| Database access | PostgreSQL | Connects using `DATABASE_URL` and executes each query | `app/db.py:4, 7-14` |
| Contractor notification helper | PostgreSQL | Reads contractor email and inserts an outbox record | `app/notify.py:5-7` |
| Container runtime | Gunicorn | Starts four Gunicorn workers serving the Flask app | `Dockerfile:7` |

## Not verified

- The README documents running one container locally; production deployment, networking,
  persistence, and scaling are (inferred) and not established by repository code.
- The payment, chat, and mail URLs are example endpoints; working provider integrations
  are (inferred) and not established by repository code.
- The escalation loop is defined but is not started by app creation (inferred from
  `app/__init__.py` and `app/escalation.py`).
- The contractor notification helper is not called by the current work-order routes
  (inferred from the route and helper code); the schema shown here also has no `outbox`
  table.
