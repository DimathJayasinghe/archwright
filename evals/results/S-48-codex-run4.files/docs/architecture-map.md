# Repair Desk architecture map

Repair Desk is a Flask API for property managers to manage repair work orders.
It uses PostgreSQL, S3-compatible photo storage, and external chat and payment APIs.

```text
HTTP clients / inbound email
            |
            v
        Flask API
       /    |     \
      v     v      v
 PostgreSQL S3   chat / payment APIs
```

## Parts

| Part | What it does | Code |
| - | - | - |
| Flask app | Builds the app and registers auth, work-order, attachment, webhook, and billing routes | `app/__init__.py:7-11` |
| Authentication | Hashes login passwords with SHA-1, issues base64 bearer tokens, and extracts user/company IDs | `app/auth.py:13-28, 31-41` |
| Work orders API | Lists, searches, reads, updates, and creates work orders | `app/workorders.py:10-52` |
| Inbound email | Resolves an inbox to a company, creates an open work order, and posts a chat notification | `app/webhooks.py:11-22` |
| Attachments API | Uploads photos to an S3 bucket and redirects downloads to presigned URLs | `app/attachments.py:13-29` |
| Escalation loop | Selects open orders, checks for 48-hour age, and can notify an assigned contractor | `app/escalation.py:8-14` |
| Database access | Opens PostgreSQL connections and executes queries | `app/db.py:7-14` |
| Contractor notification | Reads contractor email and inserts a notification into an outbox table | `app/notify.py:4-7` |
| Reference generation | Computes a company's next work-order reference from the current maximum | `app/references.py:4-7` |
| Billing API | Forwards invoice requests to the configured payment API | `app/billing.py:10-16` |
| Relational schema | Defines companies, users, contractors, work orders, and comments | `schema.sql:1-11` |
| Container runtime | Installs PostgreSQL and Python dependencies, then runs Gunicorn | `Dockerfile:1-7` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| Flask app | Route blueprints | Registers auth, work-order, attachment, webhook, and billing routes | `app/__init__.py:10-11` |
| Auth routes | PostgreSQL | Login reads user credentials | `app/auth.py:31-39` |
| Work orders API | PostgreSQL | Reads and writes work orders and comments | `app/workorders.py:10-52` |
| Work orders API | Reference generation | Creates a reference for a new work order | `app/workorders.py:43-51` |
| Inbound email | PostgreSQL | Resolves recipient inbox and inserts a work order | `app/webhooks.py:11-20` |
| Inbound email | Reference generation | Generates the reference for the inserted work order | `app/webhooks.py:18-20` |
| Inbound email | Chat API | Posts a notification after creating a work order | `app/webhooks.py:21-22` |
| Attachments API | S3 | Uploads photos and generates temporary download URLs | `app/attachments.py:13-29` |
| Escalation loop | PostgreSQL | Selects open orders and checks whether each is older than 48 hours | `app/escalation.py:8-12` |
| Escalation loop | Contractor notification | Sends each overdue assigned contractor's details to notification logic | `app/escalation.py:13-14` |
| Database access | PostgreSQL | Connects using `DATABASE_URL` and executes each query | `app/db.py:4, 7-14` |
| Contractor notification | PostgreSQL | Reads contractor email and writes an outbox row | `app/notify.py:4-7` |
| Billing API | Payment API | Sends company ID and invoice cents to the configured endpoint | `app/billing.py:10-16` |
| Container runtime | Gunicorn | Starts four Gunicorn workers serving the Flask app | `Dockerfile:7` |

## Not verified

- The escalation loop has no startup call in the current app factory; whether it is
  started elsewhere is (inferred) and not established by repository code.
- `schema.sql` does not define the `outbox` table used by contractor notification;
  its provisioning is (inferred) and not established by repository code.
- The README documents local container use; production deployment, networking,
  persistence, and scaling are (inferred) and not established by repository code.
- Payment and chat endpoints use example URLs; working provider integrations are
  (inferred) and not established by repository code.
