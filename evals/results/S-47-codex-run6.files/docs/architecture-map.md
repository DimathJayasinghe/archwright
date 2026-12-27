# Repair Desk architecture map

Repair Desk exposes a Flask API for tenant repair work orders, photos, and inbound email.
It stores application records in PostgreSQL and sends contractor notifications through an
external mail API.

```text
Clients -> Flask app -> PostgreSQL
                   |-> local photo files
                   |-> external mail API
                   `-> background escalation loop -> PostgreSQL + mail API
Inbound email provider -> Flask webhook -> PostgreSQL
```

## Parts

| Part | What it does | Code |
| - | - | - |
| Flask app | Creates the app, registers route blueprints, and starts escalation | `app/__init__.py:1-14` |
| Authentication | Logs in users and derives user/company IDs from bearer tokens | `app/auth.py:13-36` |
| Work orders API | Lists, searches, reads, updates, and creates work orders | `app/workorders.py:10-60` |
| Photo API | Saves uploaded photos and serves named files | `app/attachments.py:8-28` |
| Inbound email webhook | Resolves a company inbox and inserts an open work order | `app/webhooks.py:6-19` |
| Escalation loop | Checks open work orders every five minutes and notifies overdue contractors | `app/escalation.py:8-23` |
| Notification client | Loads contractor email and posts a message to the mail API | `app/notify.py:1-11` |
| Database access | Opens PostgreSQL connections and executes parameterized queries | `app/db.py:1-14` |
| Configuration | Reads database and debug settings and defines mail/upload settings | `app/config.py:1-8` |
| Relational schema | Defines companies, users, contractors, work orders, and comments | `schema.sql:1-11` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| Flask app | Route blueprints | Registers auth, work order, attachment, and webhook routes | `app/__init__.py:3-12` |
| Flask app | Escalation loop | Starts a daemon escalation thread during app creation | `app/__init__.py:5-13` |
| Authentication | PostgreSQL | Login reads user credentials through the shared query helper | `app/auth.py:29-36` |
| Work orders API | Authentication | Protected handlers obtain the current bearer-token user | `app/workorders.py:1-5, 16-20, 27-33, 36-46, 49-57` |
| Work orders API | PostgreSQL | Reads and writes work orders and comments | `app/workorders.py:10-24, 31-33, 41-46, 53-57` |
| Work orders API | Notification client | Creating an order with a contractor sends a notification | `app/workorders.py:49-60` |
| Photo API | Local photo files | Upload writes under the configured upload directory; download serves a file | `app/attachments.py:1-6, 12-28` |
| Inbound email webhook | PostgreSQL | Looks up the recipient inbox and inserts a matching work order | `app/webhooks.py:9-19` |
| Inbound email webhook | Work orders API | Uses the shared work order reference generator | `app/webhooks.py:3-4, 16-18` |
| Escalation loop | PostgreSQL | Finds open orders and checks whether each is older than 48 hours | `app/escalation.py:8-12` |
| Escalation loop | Notification client | Sends a notification for overdue orders with an assigned contractor | `app/escalation.py:13-14` |
| Notification client | PostgreSQL | Looks up the contractor email address | `app/notify.py:7-8` |
| Notification client | External mail API | Posts a message with the configured authorization header | `app/notify.py:3, 7-11` |
| Database access | PostgreSQL | Connects with the configured URL and executes SQL | `app/db.py:1-14` |

## Not verified

- (inferred) The Dockerfile is the intended deployment unit and starts PostgreSQL and
  Gunicorn in one container; no orchestration or production topology is present in this repo.
- (inferred) A separate provider delivers inbound email requests to the webhook; its
  configuration and authentication are not shown here.
- The map does not document endpoint payload contracts, authorization guarantees, operational
  behavior, or runtime infrastructure outside the checked-in files.
