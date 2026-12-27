# Healthchecks architecture map

Healthchecks is a Django application that receives HTTP and email pings from
scheduled jobs, tracks their status, and notifies configured channels when a
check changes state or misses its expected schedule.

The code is a modular monolith: web requests, persistence, integrations, and
long-running management commands live in one Django project and share its DB.

```text
Job / browser / SMTP client
          |
          v
    Django / Gunicorn <-------> PostgreSQL / MySQL / SQLite
      |       |                             ^
      |       +--> accounts, dashboard, API |
      |                                     |
      +--> Check / Ping / Flip records ------+
                           ^
                           |
                  sendalerts process
                           |
                 Channel transports
                           |
             email, webhooks, chat, etc.
```

## Parts

| Part | What it does | Code |
| - | - | - |
| Django composition | Registers the account, API, dashboard, payments, and integration routes. | `hc/urls.py:15-51` |
| Runtime configuration | Loads Django apps and middleware, selects the database engine, and optionally loads local settings. | `hc/settings.py:92-159, 202-253, 451-453` |
| Ping API | Accepts UUID and slug ping routes, validates incoming ping details, then records the ping. | `hc/api/urls.py:74-80, hc/api/views.py:198-261` |
| Check and ping model | Persists check state and ping history; each accepted ping updates the check and writes a ping record transactionally. | `hc/api/models.py:192-238, 493-585` |
| Alert worker | Polls checks due for timeout, creates state-change flips, then claims unprocessed flips and dispatches notifications. | `hc/api/management/commands/sendalerts.py:91-121, 123-181` |
| Notification channels | Stores channel configuration and dispatches through registered transport implementations. | `hc/api/models.py:48-80, 1039-1051, 1175-1207` |
| Account and project domain | Owns user profiles, projects, team membership, and check ownership. | `hc/accounts/models.py:83-130, 470-513, 628-651` |
| Container entrypoint | Runs migrations and starts alert/report workers, optional SMTP listener, and Gunicorn in the container. | `docker/run.sh:14-31` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| Ping client | Django ping API | HTTP ping request is routed to the view, which applies request metadata and body rules before calling the check model. | `hc/api/urls.py:74-78, hc/api/views.py:198-261` |
| Ping API | Check and ping model | A ping transaction locks and updates the check, creates a Ping, and may create a Flip on status change. | `hc/api/views.py:249-261, hc/api/models.py:493-564` |
| Check model | Database | Django database settings select SQLite by default or PostgreSQL/MySQL/MariaDB from environment. | `hc/settings.py:205-253` |
| Alert worker | Check and flip records | `sendalerts` finds due checks, records flips, and uses a conditional update to claim pending flip work. | `hc/api/management/commands/sendalerts.py:91-121, 123-181` |
| Alert worker | Channel transports | For each flip, the worker selects channels and invokes each channel's `notify` implementation. | `hc/api/management/commands/sendalerts.py:24-55, hc/api/models.py:1175-1207` |
| Channel transport | External notification service | Transport implementations deliver notifications to configured external services. | `hc/api/transports.py:62-74, hc/api/models.py:48-80` |
| Container | Web and worker processes | Startup applies migrations, launches background management commands, and starts Gunicorn. | `docker/run.sh:14-31` |

## Not verified

- (inferred) Production instances usually place a reverse proxy or load balancer
  in front of Gunicorn; deployment topology and scaling are operator-specific.
- (inferred) External notification delivery depends on network access and each
  provider's credentials and availability.
- (inferred) The optional object storage path is enabled only when configured;
  this map focuses on the primary request and alert flow.
