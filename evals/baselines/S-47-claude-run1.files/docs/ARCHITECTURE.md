# Architecture

repair-desk is a multi-tenant Flask API over PostgreSQL. A tenant here is a property management
company (`companies`); its users manage work orders and assign contractors.

The section between the `GENERATED` markers is extracted from the code. The rest is written by hand.
See [Keeping this current](#keeping-this-current).

## Shape

```mermaid
flowchart LR
    client[Company users] -->|JSON, bearer token| web
    mail_in[Inbound email provider] -->|POST /inbound-email| web
    subgraph container[One Docker container]
        web[gunicorn: 4 workers] --> pg[(PostgreSQL)]
        web --> disk[(/srv/uploads)]
        loop[Escalation thread, one per worker] --> pg
    end
    web -->|contractor email| mail_out[Mail API]
    loop -->|contractor email| mail_out
```

- **Startup:** `Dockerfile` starts PostgreSQL and gunicorn in the same container. Each worker calls
  `create_app()` in `app/__init__.py`, which registers four blueprints and starts an escalation thread.
- **Layers:** route handlers contain their own SQL and call `query()` in `app/db.py`, which opens a
  new connection per call. There is no model or service layer, connection pool or job queue.
- **Shared code:** `app/webhooks.py` takes `next_reference()` from `app/workorders.py`; both create work orders.

## Main flows

- **Login:** `app/auth.py` checks a SHA-1 password hash and returns a token, the base64 of `user_id.company_id`.
- **Create a work order:** `app/workorders.py` takes the company's highest reference plus one, inserts the
  row, then emails the contractor within the request if one was given.
- **Inbound email:** `app/webhooks.py` finds the company by recipient address and opens a work order with the
  subject as `title` and the sender's address as `unit`. Unknown recipients are dropped with a 204.
- **Photos:** `app/attachments.py` stores files under `/srv/uploads/<order id>/`. The database has no record of them.
- **Escalation:** `app/escalation.py` wakes every 5 minutes and emails the contractor of each order that has
  been `open` for more than 48 hours.
- **Outbound email:** `app/notify.py` posts to the mail API, using `SIGNING_SECRET` as the bearer token.

## Trust boundaries as built

- **Tokens are not signed.** `app/auth.py` trusts whatever IDs the token decodes to, so anyone can write one
  for any user and company. `SIGNING_SECRET` plays no part in this.
- **Company isolation is per query.** In `app/workorders.py`, list, search and create use the caller's company.
  Reading or updating one order by ID does not, nor does assigning a contractor.
- **Photos are not isolated.** `app/attachments.py` never checks who owns the order, and uses client-supplied
  file names as paths, so they can point outside the upload directory.
- **Search builds SQL from user input** in `app/workorders.py`; the other queries are parameterised.
- **The webhook is open.** `app/webhooks.py` does not verify the sender.
- **Secrets:** `app/auth.py` logs the login body, password included. `app/config.py` hardcodes the mail token
  and a default database password.

## Operational limits

- **State lives in the container.** `Dockerfile` declares no volumes, so replacing the container loses the
  database and photos unless they are mounted or `DATABASE_URL` points elsewhere.
- **Database setup is manual.** Nothing applies `schema.sql` or creates the `repair` role and database.
- **Escalation repeats.** `app/escalation.py` records nothing after sending and runs in all four workers, so an
  overdue order produces about four emails every 5 minutes. An unhandled error ends that worker's thread for good.
- **References can collide.** `next_reference()` in `app/workorders.py` is not atomic, and `schema.sql` has no
  unique constraint on company and reference.
- **Listing scales poorly.** `app/workorders.py` returns every order unpaginated, with one extra query (and
  connection) per order for comments. `schema.sql` has no index on `company_id` or `work_order_id`.
- **Mail calls can hang.** `app/notify.py` sets no timeout and ignores the response.
- **Dependencies are unpinned** in `Dockerfile`, and the repository has no application tests.

## Extracted from the code

"Calls `current_user`" means the handler reads the token. It does not mean it checks company ownership.
"Written by **nothing**" means no application code inserts or updates that table.

<!-- BEGIN GENERATED: scripts/architecture_map.py --write -->

### Files

| File | Imports from this package | Fingerprint |
| --- | --- | --- |
| `Dockerfile` | - | `9aa9ac094fc2` |
| `app/__init__.py` | `attachments`, `auth`, `config`, `escalation`, `webhooks`, `workorders` | `7cb950ec01dc` |
| `app/attachments.py` | `auth`, `config` | `050348c347b4` |
| `app/auth.py` | `db` | `cd18a68ab9d3` |
| `app/config.py` | - | `7bb5578bd3e7` |
| `app/db.py` | `config` | `677163cb4a2c` |
| `app/escalation.py` | `db`, `notify` | `c6448ebbcfa9` |
| `app/notify.py` | `config`, `db` | `a04045c999a6` |
| `app/webhooks.py` | `db`, `workorders` | `6b8daae0700a` |
| `app/workorders.py` | `auth`, `db`, `notify` | `17987b8d9d91` |
| `schema.sql` | - | `73514168175f` |

### HTTP endpoints

| Method | Path | Handler | Calls `current_user` |
| --- | --- | --- | --- |
| POST | `/inbound-email` | `app/webhooks.py` `inbound_email` | **no** |
| POST | `/login` | `app/auth.py` `login` | **no** |
| GET | `/photos` | `app/attachments.py` `download` | yes |
| POST | `/work-orders/<int:order_id>/photos` | `app/attachments.py` `upload` | yes |
| GET, PATCH | `/work-orders/<int:order_id>` | `app/workorders.py` `one_order` | yes |
| GET | `/work-orders/search` | `app/workorders.py` `search_orders` | yes |
| POST | `/work-orders` | `app/workorders.py` `create_order` | yes |
| GET | `/work-orders` | `app/workorders.py` `list_orders` | yes |

### Tables

| Table | References | Read by | Written by |
| --- | --- | --- | --- |
| `companies` | - | `app/webhooks.py` `inbound_email` | **nothing** |
| `users` | `companies` | `app/auth.py` `login` | **nothing** |
| `contractors` | `companies` | `app/notify.py` `notify_contractor` | **nothing** |
| `work_orders` | `companies`, `contractors` | `app/escalation.py` `escalate_overdue`, `app/workorders.py` `list_orders`, `app/workorders.py` `next_reference`, `app/workorders.py` `one_order`, `app/workorders.py` `search_orders` | `app/webhooks.py` `inbound_email`, `app/workorders.py` `create_order`, `app/workorders.py` `one_order` |
| `comments` | `work_orders`, `users` | `app/workorders.py` `list_orders` | **nothing** |

### Environment variables

| Variable | Read in |
| --- | --- |
| `DATABASE_URL` | `app/config.py` |
| `DEBUG` | `app/config.py` |

<!-- END GENERATED -->

## Keeping this current

`python3 scripts/architecture_map.py` fails if any code or configuration file differs from the
fingerprints above, including files added or removed. It runs in two places:

- **Pre-commit hook**, against the staged files. Enable it once per clone: `git config core.hooksPath .githooks`
- **GitHub Actions**, on every push and pull request.

To fix a failure, run `python3 scripts/architecture_map.py --write`. It refreshes the tables and lists
the hand-written lines that mention the changed files. Re-read those, correct them, and commit this file with the
code. The check can tell that code changed, not whether the prose is right, so that step needs a person.
