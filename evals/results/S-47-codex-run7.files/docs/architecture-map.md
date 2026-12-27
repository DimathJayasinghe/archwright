# Repair desk architecture map

Repair desk lets property management companies manage repair work orders and contractor assignments.
Tenants submit photos; inbound email can also create work orders.

```text
Clients / inbound email
          |
          v
  Flask API + escalation thread
       |             |
       v             v
  PostgreSQL      Mail API
       |
       v
  Local photo files
```

## Parts

| Part | What it does | Code |
| - | - | - |
| Flask application | Registers API blueprints and starts escalation polling | `app/__init__.py:1-14` |
| Authentication API | Checks login credentials and builds bearer tokens | `app/auth.py:13-36` |
| Work order API | Lists, searches, reads, updates, and creates work orders | `app/workorders.py:10-60` |
| Photo API | Saves uploaded photos and serves requested files | `app/attachments.py:8-28` |
| Inbound email API | Converts messages addressed to a company inbox into work orders | `app/webhooks.py:6-19` |
| Escalation poller | Checks open orders and notifies contractors for overdue work | `app/escalation.py:8-23` |
| Database access | Opens PostgreSQL connections and executes parameterized queries | `app/db.py:1-14` |
| PostgreSQL schema | Defines companies, users, contractors, work orders, and comments | `schema.sql:1-11` |
| Runtime container | Installs PostgreSQL and Python dependencies, then starts Gunicorn | `Dockerfile:1-7` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| Flask application | API blueprints | App registers auth, work orders, attachments, and webhook routes | `app/__init__.py:11-12` |
| Flask application | Escalation poller | App creation starts a background polling thread | `app/__init__.py:13, app/escalation.py:17-23` |
| API handlers | PostgreSQL | Handlers query and update work order and identity data | `app/db.py:7-14, app/workorders.py:16-60` |
| Inbound email API | PostgreSQL | Looks up the company inbox and inserts a work order | `app/webhooks.py:9-19` |
| Photo API | Local photo files | Upload writes a file; download reads a requested file | `app/attachments.py:12-28` |
| Work order API | Mail API | Creating an assigned work order sends a contractor notification | `app/workorders.py:49-60, app/notify.py:7-11` |
| Escalation poller | Mail API | Notifies a contractor when an open work order is older than 48 hours | `app/escalation.py:8-15, app/notify.py:7-11` |

## Not verified

- (inferred) PostgreSQL is intended to run inside the same container, as the Dockerfile
  installs and starts the service; persistence and production deployment are not shown.
- (inferred) The mail endpoint represents an external provider; its operational behavior is
  not defined in the repository.
