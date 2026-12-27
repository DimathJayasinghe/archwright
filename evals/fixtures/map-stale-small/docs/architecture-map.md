# Architecture map: repair-desk

Tenants report repairs; property management companies assign contractors.
Each part and connection cites the code it comes from.

```text
 tenant / staff          email provider
       |                       |
       v                       v
 +------------------- Web API (Flask, 4 gunicorn workers) -------------------+
 | auth | work orders | photos | inbound email webhook | escalation loop     |
 +-----------------------------------------------------------------------------+
       |                 |                                   |
       v                 v                                   v
  PostgreSQL        local disk                    notifier --> mail HTTP API
```

## Parts

| Part | What it does | Code |
| - | - | - |
| Web API | Flask app that registers four route modules | `app/__init__.py:8-14` |
| Auth | login and bearer token check | `app/auth.py:21-36` |
| Work orders API | list, search, read, update, create | `app/workorders.py:16-60` |
| Photo upload and download | tenant photos | `app/attachments.py:12-28` |
| Inbound email webhook | turns an email into a work order | `app/webhooks.py:9-19` |
| Escalation loop | background thread, every 300 seconds | `app/escalation.py:17-23` |
| Notifier | emails a contractor | `app/notify.py:7-11` |
| PostgreSQL | all records | `app/db.py:7-14, schema.sql:1-11` |
| Local disk | photo files | `app/config.py:6` |
| Mail HTTP API | the only outside service | `app/config.py:8` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| Auth | PostgreSQL | login reads the user | `app/auth.py:33` |
| Work orders API | PostgreSQL | reads and writes work orders | `app/workorders.py:19-23, app/workorders.py:53-57` |
| Work orders API | Notifier | creating an order with a contractor sends the email | `app/workorders.py:58-59` |
| Web API | Escalation loop | started when the app starts | `app/__init__.py:13` |
| Escalation loop | PostgreSQL | reads open orders | `app/escalation.py:9-12` |
| Escalation loop | Notifier | emails for orders older than 48 hours | `app/escalation.py:13-14` |
| Notifier | PostgreSQL | reads the contractor address | `app/notify.py:8` |
| Notifier | Mail HTTP API | HTTP POST per email | `app/notify.py:9-11` |
| Photo upload and download | Local disk | upload writes the file | `app/attachments.py:19-20` |
| Photo upload and download | Local disk | download reads the file | `app/attachments.py:28` |
| Inbound email webhook | PostgreSQL | inserts a work order | `app/webhooks.py:16-18` |
| Web API | PostgreSQL | database and web server run in one container | `Dockerfile:7` |

## Notes

- Every gunicorn worker starts its own escalation loop (`Dockerfile:7`, `app/__init__.py:13`).
- The mail HTTP API is the only service outside the container.
