# Repair Desk architecture map

Repair Desk accepts tenant repair requests, lets company users manage work orders,
and sends contractor notices. It uses Flask routes, PostgreSQL queries, local photo
files, and a periodic escalation thread started with the web app.

```text
HTTP clients / inbound email
          |
          v
      Flask app --------------------> Mail API
       |   |  \                       ^
       |   |   +--> Escalation loop --+
       |   +------> Local photo files
       +----------> PostgreSQL
```

## Parts

| Part | What it does | Code |
| - | - | - |
| Flask app | Builds the app, registers route blueprints, and starts escalation | `app/__init__.py:8-14` |
| Authentication | Logs users in and reads the bearer token into a user identity | `app/auth.py:17-26, app/auth.py:29-36` |
| Work orders | Lists, searches, reads, updates, and creates company work orders | `app/workorders.py:10-13, app/workorders.py:16-60` |
| Photo attachments | Stores uploaded photos under the configured upload directory and serves downloads | `app/attachments.py:8-28` |
| Inbound email webhook | Finds the company inbox and creates an open work order from the email | `app/webhooks.py:9-19` |
| Escalation loop | Checks open work orders every five minutes and notifies contractors for overdue assigned orders | `app/escalation.py:8-22` |
| Notification client | Looks up contractor email and posts a notice to the configured mail API | `app/notify.py:7-11` |
| Database access | Opens PostgreSQL connections and runs parameterized queries | `app/db.py:7-14` |
| Configuration | Reads runtime flags and database/mail settings; defines upload settings | `app/config.py:1-8` |
| Relational schema | Defines companies, users, contractors, work orders, and comments | `schema.sql:1-11` |
| Container entrypoint | Installs PostgreSQL and Python dependencies, then starts PostgreSQL and Gunicorn | `Dockerfile:1-7` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| Flask app | Route blueprints | Registers auth, work order, attachment, and webhook routes | `app/__init__.py:11-12` |
| Flask app | Escalation loop | Starts the daemon escalation thread during app creation | `app/__init__.py:13` |
| Auth routes | PostgreSQL | Looks up the user by email during login | `app/auth.py:29-36` |
| Work order routes | PostgreSQL | Reads and writes work orders and comments | `app/workorders.py:16-57` |
| Work order routes | Notification client | Notifies a contractor when a new order is assigned | `app/workorders.py:58-60` |
| Attachment routes | Local photo files | Saves uploaded photo and serves a requested file | `app/attachments.py:19-20, app/attachments.py:24-28` |
| Inbound email webhook | PostgreSQL | Resolves the recipient inbox to a company and inserts an open work order | `app/webhooks.py:11-18` |
| Inbound email webhook | Work order reference helper | Gets the next per-company reference before inserting | `app/webhooks.py:3-4, app/webhooks.py:16-18` |
| Escalation loop | PostgreSQL | Finds open orders and checks whether each is older than 48 hours | `app/escalation.py:8-12` |
| Escalation loop | Notification client | Sends notices for overdue orders that have a contractor | `app/escalation.py:13-14` |
| Notification client | PostgreSQL | Looks up the contractor's email address | `app/notify.py:7-8` |
| Notification client | Mail API | Posts the contractor notification | `app/notify.py:9-11` |
| Database access | PostgreSQL | Connects using the configured database URL and executes SQL | `app/db.py:4, app/db.py:7-14` |
| Container entrypoint | Flask app | Runs the app factory under Gunicorn | `Dockerfile:7` |

## Not verified

- (inferred) The Dockerfile is the only deployment description in this repository;
  production hosting, networking, persistence, and backup arrangements are unknown.
- (inferred) No CI configuration was found in the repository, so an automatic map
  freshness check is not currently configured.
