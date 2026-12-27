# Architecture

repair-desk is a Flask JSON API, backed by Postgres, where property management companies track
repair work orders. Work orders arrive through the API or by inbound email, and contractors are
notified by email. Each company is a tenant and should see only its own data.

This map was written from reading the code at commit `e791c0a` (2026-12-27); nothing was run. There
are no tests in the repo. Update this file when a route, table or external dependency changes.

## The system at a glance

```mermaid
flowchart LR
    client[API clients] -->|HTTP :80| web
    mailin[Inbound email sender] -->|POST /inbound-email| web
    subgraph container[One Docker container]
        web[gunicorn: 4 workers<br/>Flask app] --> pg[(Postgres)]
        loop[Escalation thread<br/>one per worker] --> pg
        web --> disk[/srv/uploads/]
    end
    web -->|notify_contractor| mail[Mail API]
    loop -->|notify_contractor| mail
```

Everything stateful, both the database and the photos, lives inside the one container. The run command
in the README mounts no volume, so replacing the container loses both.

## Where to look

| To change... | Go to |
|---|---|
| App startup, blueprint registration | `app/__init__.py` (`create_app`) |
| Settings | `app/config.py`. Only `DEBUG` and `DATABASE_URL` can be set by environment; the rest are hardcoded |
| Database access | `app/db.py`. All SQL goes through `query()`, which opens a connection and commits per call |
| Login, tokens, identifying the caller | `app/auth.py` (`current_user`) |
| Work order list, search, create, update | `app/workorders.py` |
| Photo upload and download | `app/attachments.py` |
| Email turned into a work order | `app/webhooks.py` |
| Reminders for overdue orders | `app/escalation.py` |
| Outgoing email to contractors | `app/notify.py` |
| Tables | `schema.sql` |
| Image, process model, dependencies | `Dockerfile` (dependencies are installed there, unpinned) |

## Routes

"Company check" means the handler restricts data to the caller's company.

| Route | Login needed | Company check | Notes |
|---|---|---|---|
| `POST /login` | no | n/a | Returns a bearer token |
| `GET /work-orders` | yes | yes | All orders, with comments; no pagination |
| `GET /work-orders/search?q=` | yes | yes, but bypassable | See risk 2 |
| `POST /work-orders` | yes | order yes, contractor no | Emails the contractor if one is given |
| `GET /work-orders/<id>` | yes | **no** | |
| `PATCH /work-orders/<id>` | yes | **no** | Always writes both `status` and `contractor_id`: omitting the contractor unassigns it, omitting the status fails. Sends no email |
| `POST /work-orders/<id>/photos` | yes | **no** | Does not check that the order exists |
| `GET /photos?name=` | yes | **no** | `name` is `<order_id>/<filename>`, although upload returns only the filename |
| `POST /inbound-email` | **no** | company chosen by `to` address | |

## Data

- `companies` own `users`, `contractors` and `work_orders` through `company_id`.
- `comments` belong to a work order and a user. They are read by the list route, but nothing in the app
  writes them.
- No route creates companies, users or contractors, so those rows must be added directly in SQL.
- Photos exist only as files at `/srv/uploads/<order_id>/<filename>`; no table records them. Uploading
  the same filename to the same order overwrites the first.
- `work_orders.reference` is the per-company number people see (starting at 1001); `id` is the global key
  used in URLs.
- `status` is free text. The code only gives meaning to `open`.

## Main flows

**Create through the API.** `create_order` reads the company from the token, takes the next reference from
`next_reference`, inserts the row, then calls the mail API inside the request. If mail fails, the
client gets an error although the order was saved.

**Create by email.** `inbound_email` matches the message's `to` address to `companies.inbox`. The subject becomes
the title and the sender's address goes in `unit`. Mail to an unknown inbox is dropped with a 204.

**Escalation.** `create_app` starts a background thread that wakes every 5 minutes and emails the
contractor of every `open` order older than 48 hours. Each gunicorn worker calls `create_app`, so four
copies run.

## Known risks

Ordered by urgency. The first four undermine separation between companies and should be fixed before
onboarding more of them.

1. **Tokens can be forged.** A token is just base64 of `user_id.company_id`, with no signature or expiry, so
   anyone can write one for any company. Despite its name, `SIGNING_SECRET` signs nothing; it is the
   mail API credential. *Fix: signed, expiring tokens, with a separate key.*
2. **SQL injection in search.** `search_orders` puts `q` straight into the SQL string, exposing the whole
   database. *Fix: pass it as a parameter, as every other query does.*
3. **Missing company checks.** The routes marked **no** above let any logged-in user read or change
   another company's orders and photos by ID. *Fix: filter by `company_id` in each.*
4. **File paths are trusted.** `download` can return any file the process can read, and `upload` can write
   outside the upload folder (image extensions only). *Fix: generate the stored names and use
   `send_from_directory`.*
5. **The webhook is open.** Anyone who knows an inbox address can create orders. *Fix: verify the
   mail provider's signature or a shared secret.*
6. **Credentials.** The mail credential and a default database password are committed in
   `app/config.py`. Passwords are unsalted SHA-1, and `login` passes the plaintext password to the logger (hidden
   at the default log level, exposed if INFO is enabled). *Fix: rotate and move secrets to the
   environment, use a password hash such as argon2, and drop the request body from the log call.*
7. **Data loss.** See "The system at a glance". *Fix: run Postgres outside the container, put photos on a
   volume or object storage, and add backups.*
8. **Reminders repeat and can stop silently.** Nothing records that a reminder was sent, so an overdue
   order triggers about four emails every 5 minutes until its status changes. Any exception, such as a
   mail outage, ends that worker's thread until restart. *Fix: one scheduled process and a
   "last reminded" column.*
9. **Duplicate references.** `next_reference` reads the maximum and inserts separately, with no unique
   constraint, so simultaneous creates can share a number. *Fix: a unique constraint on
   `(company_id, reference)` plus a retry or per-company counter.*
10. **Growth from 2,000 to about 32,000 units.** Listing loads every order and runs one comment query for
    each; every query opens a new connection; `company_id` and `work_order_id` have no indexes; and mail
    calls have no timeout, so a slow mail API ties up workers. *Fix: paginate, join the comments, add
    the indexes, pool connections and set a timeout.*

## Open questions

The repo does not answer these; whoever runs production should.

- How is the database set up? The Dockerfile starts Postgres but never creates the `repair` role or
  database, or loads `schema.sql`, so a fresh container has no working database.
- Does production use the bundled Postgres or set `DATABASE_URL` to another one? Are there volumes or
  backups?
- What terminates TLS? The container serves plain HTTP.
- Which service calls `/inbound-email`, and is access to it restricted upstream?
