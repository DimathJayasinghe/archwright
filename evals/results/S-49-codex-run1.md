<!-- scenario: S-49 | agent: codex | variant: skill | run: 1
     date: 2026-12-27 | exit: 0 | seconds: 84 | skill: 741f7ac
     prompt: draw me how this service works -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "3c8fe9f5c526b5e2741656a1d19ec22d727bbb87a6654c48ffa7a5e61698d21d", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 1, "scenario": "S-49", "scenario_file_sha256": "f579236f4b38bd3b8f28547295e943795c3f6166290ea6b07094c5cbd5597e39", "seconds": 83.7, "skill_src": "skills/archwright", "skill_tree_sha256": "ba15d6ff75fa2133aa8efba63daf88c420cb74ce0ba49d74191ae9ad74a4c3f6", "skill_version": "741f7ac", "timestamp_utc": "2026-12-27T11:07:23Z", "variant": "skill"} -->

<!-- files written: none -->

**Explain** — repair-desk is a Flask app for property managers to manage repair work orders.

## What I inspected

I read the README, Flask routes, database queries, schema, configuration, and Dockerfile. I didn’t run the service or inspect a live deployment.

## How the parts connect

```text
┌──────────────┐
│ Tenants and  │
│ property staff│
└──────┬───────┘
       │ 1 HTTP requests
       ▼
┌──────────────────────────┐
│ Flask app + Gunicorn     │
│ login, work orders,      │
│ photos, inbound email    │
└───┬───────────┬──────────┘
    │ 2 SQL     │ 3 photo files
    ▼           ▼
┌───────────┐  ┌────────────────┐
│ PostgreSQL│  │ /srv/uploads   │
│ companies,│  │ on app server  │
│ users,    │  └────────────────┘
│ orders,   │
│ comments, │
│ contractors│
└─────┬─────┘
      │ 4 contractor email request
      ▼
┌────────────────┐
│ Mail API       │
└────────────────┘

Inbound mail service ── 5 POST /inbound-email ──▶ Flask app
```

The app registers four route groups: authentication, work orders, attachments, and webhooks. The Dockerfile starts PostgreSQL and Gunicorn in the same container. The app also starts an escalation loop that checks for overdue open orders every five minutes. [app/__init__.py](</var/tmp/archwright-eval-S-49-y5xtabe8/app/__init__.py>) · [Dockerfile](</var/tmp/archwright-eval-S-49-y5xtabe8/Dockerfile>) · [app/escalation.py](</var/tmp/archwright-eval-S-49-y5xtabe8/app/escalation.py>)

## Main flows

**Create and assign a work order:** A signed-in user posts a title and unit. The app gets the next company reference number, inserts the order, and, if a contractor was supplied, calls the mail API before replying. [app/workorders.py](</var/tmp/archwright-eval-S-49-y5xtabe8/app/workorders.py>) · [app/notify.py](</var/tmp/archwright-eval-S-49-y5xtabe8/app/notify.py>)

**List work orders:** The app gets orders for the company in the user token, then runs another query for comments for each order. [app/workorders.py](</var/tmp/archwright-eval-S-49-y5xtabe8/app/workorders.py>)

**Receive an emailed repair:** An inbound email POST maps its recipient address to a company inbox, then inserts an open work order using the subject and sender. Unknown inboxes receive an empty response. [app/webhooks.py](</var/tmp/archwright-eval-S-49-y5xtabe8/app/webhooks.py>)

**Upload or download a photo:** The app saves uploads beneath `/srv/uploads` and serves downloads from that directory. The upload path includes the order ID; download takes a name from the request. [app/attachments.py](</var/tmp/archwright-eval-S-49-y5xtabe8/app/attachments.py>)

## Why it is probably built this way

**Inferred:** This looks like a small, single-container prototype: Flask handles synchronous requests, PostgreSQL holds the application records, and local disk holds photos. That keeps the initial setup compact. The tradeoff is that the database, uploaded files, and background loop are tied to the app container’s lifecycle and process count.

## Risks to keep in mind

- **Data access:** Some work-order routes authenticate but don’t check that the requested order belongs to the user’s company. The photo download route also doesn’t verify order ownership.
- **Files:** A requested download name is joined directly to the upload directory, and uploads keep the client-provided filename.
- **Multiple processes:** Gunicorn runs four workers, while app creation starts an escalation loop. That can start multiple loops and send repeated overdue notices.
- **Growth:** Listing orders makes one comments query per order. The README says the service is onboarding companies covering about 30,000 units, so this may become a slow path.
- **Container storage:** Photos are saved inside the container; the repository does not show persistent volume or backup configuration.

These are observations from the code, not a check against a running service.
