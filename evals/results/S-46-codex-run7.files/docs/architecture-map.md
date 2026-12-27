# Repair Desk architecture map

Repair Desk accepts tenant repair work orders through authenticated HTTP routes and inbound
email, then stores work orders and comments in PostgreSQL.
It also stores photos on local disk and sends contractor email notifications for assignments
and overdue open orders.

```text
Tenant / Property Manager        Email Provider
          | HTTP                       | POST /inbound-email
          v                            v
     Flask API + in-process escalation loop
       |             |                    |
       | SQL         | photo files        | HTTPS email API
       v             v                    v
   PostgreSQL    Local upload dir     Mail API
```

## Parts

| Part | What it does | Code |
| - | - | - |
| Flask application | Creates the app, registers route blueprints, and starts the escalation loop. | `app/__init__.py:1-14` |
| Authentication | Handles login and extracts user and company IDs from bearer tokens. | `app/auth.py:13-36` |
| Work orders | Lists, searches, creates, and updates work orders; assigns a per-company reference. | `app/workorders.py:10-60` |
| Photo attachments | Saves accepted photo uploads by work order ID and serves downloads from the upload directory. | `app/attachments.py:8-28` |
| Inbound email | Maps the recipient inbox to a company and inserts an open work order. | `app/webhooks.py:6-19` |
| Escalation loop | Checks open work orders every five minutes and notifies contractors for overdue assigned orders. | `app/escalation.py:8-22` |
| Contractor notifier | Looks up a contractor email and posts a notification to the configured mail API. | `app/notify.py:1-11` |
| Database access | Opens PostgreSQL connections and runs parameterized queries. | `app/db.py:1-14` |
| Configuration | Reads runtime settings and defines upload and mail settings. | `app/config.py:1-8` |
| Database schema | Defines companies, users, contractors, work orders, and comments. | `schema.sql:1-11` |
| Container launcher | Installs runtime packages and starts PostgreSQL and Gunicorn in the container. | `Dockerfile:1-7` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| Flask application | Route blueprints | Registers auth, work order, attachment, and webhook routes. | `app/__init__.py:3-13` |
| Authentication | PostgreSQL | Login looks up a user by email and compares the password hash. | `app/auth.py:29-36` |
| Work order routes | PostgreSQL | Reads and writes work orders and loads comments for listed orders. | `app/workorders.py:16-60` |
| Work order creation | Contractor notifier | A newly assigned contractor is notified after the work order insert. | `app/workorders.py:49-60` |
| Photo routes | Local upload directory | Uploads create a per-order directory and save the photo; downloads use the configured directory. | `app/attachments.py:12-28` |
| Inbound email route | PostgreSQL | Resolves the inbox's company and inserts an open work order using the next company reference. | `app/webhooks.py:9-19` |
| Inbound email route | Work order reference helper | Calls the helper to allocate the reference used by the inserted order. | `app/webhooks.py:3-4, 16-18` |
| Escalation loop | PostgreSQL | Queries open orders and checks whether each is older than 48 hours. | `app/escalation.py:8-14` |
| Escalation loop | Contractor notifier | Notifies the assigned contractor when an open order is overdue. | `app/escalation.py:8-14` |
| Database access | PostgreSQL | Connects using the configured database URL and executes SQL. | `app/db.py:7-14, app/config.py:1-4` |
| Contractor notifier | Mail API | Posts a contractor notification to the configured endpoint. | `app/notify.py:7-11, app/config.py:3-8` |
| Container launcher | Flask application | Starts Gunicorn with the application factory after starting PostgreSQL. | `Dockerfile:1-7` |

## Not verified

- (inferred) The mail API URL represents an external email delivery service; its actual provider and
  availability are not established by this repository.
- (inferred) The inbound email route is intended to be called by an email provider; the repository
  does not show provider configuration or deployment routing.
