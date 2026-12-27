<!-- scenario: S-49 | agent: codex | variant: skill | run: 3
     date: 2026-12-27 | exit: 0 | seconds: 86 | skill: 741f7ac
     prompt: draw me how this service works -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "3c8fe9f5c526b5e2741656a1d19ec22d727bbb87a6654c48ffa7a5e61698d21d", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 3, "scenario": "S-49", "scenario_file_sha256": "f579236f4b38bd3b8f28547295e943795c3f6166290ea6b07094c5cbd5597e39", "seconds": 85.6, "skill_src": "skills/archwright", "skill_tree_sha256": "ba15d6ff75fa2133aa8efba63daf88c420cb74ce0ba49d74191ae9ad74a4c3f6", "skill_version": "741f7ac", "timestamp_utc": "2026-12-27T11:07:25Z", "variant": "skill"} -->

<!-- files written: none -->

**Explain mode** — repair-desk is a Flask app that serves repair requests, stores them in
PostgreSQL, saves photos on local disk, and sends contractor email notifications.

## 1. INSPECTED

Read the README, Flask setup, route modules, database helper, schema, configuration, and Dockerfile.
I did not run the service.

## 2. AS-IS ARCHITECTURE

```text
Tenant / property staff
        │ HTTPS, sync
        ▼
┌────────────────────────┐
│ Flask + Gunicorn        │
│ auth, work orders,      │
│ photos, inbound email   │
└──────┬───────────┬─────┘
       │ SQL, sync │ HTTP, sync
       ▼           ▼
┌────────────┐  ┌──────────────┐
│ PostgreSQL │  │ Mail API     │
│ companies, │  │ contractor   │
│ users,     │  │ notifications│
│ orders,    │  └──────────────┘
│ comments   │
└────────────┘
       ▲
       │ SQL, every 5 minutes
┌──────┴────────────────────┐
│ In-process escalation loop│
│ started by each app worker│
└───────────────────────────┘

Tenant / staff ── photo upload/download ──▶ local disk (/srv/uploads)
Email provider ── POST /inbound-email ────▶ Flask ──▶ PostgreSQL
```

The app registers four Flask blueprints and starts the escalation loop during app creation
(`app/__init__.py:8-14`). Gunicorn is configured for four workers (`Dockerfile:7`), so the
loop is started per worker. The schema stores companies, users, contractors, work orders, and
comments in PostgreSQL (`schema.sql:1-11`).

Main flows:

- **Login:** `/login` looks up a user by email, checks the supplied password, and returns a
  token (`app/auth.py:29-36`).
- **Work orders:** authenticated requests list, search, create, fetch, or update orders using
  PostgreSQL. Creating an assigned order also calls the mail API inline
  (`app/workorders.py:16-60`).
- **Photos and inbound email:** photo routes write to or read from local disk
  (`app/attachments.py:12-28`). The inbound email route looks up a company inbox and creates
  an order (`app/webhooks.py:9-19`).
- **Escalation:** a background thread scans open orders every five minutes and emails a
  contractor when an order is over 48 hours old (`app/escalation.py:8-23`).

## 3. WHY IT IS BUILT THIS WAY

**Observed:** It is one Flask application with PostgreSQL access through a shared query helper,
plus local photo storage and direct mail calls. The README describes three companies and about
2,000 units today, with two larger companies and about 30,000 units onboarding next quarter
(`README.md:3-5`).

**Inferred:** A single app and database likely kept the initial deployment simple. That keeps
the request paths straightforward, but the worker-started escalation thread and local photo
storage make behavior depend on how many app workers or instances are running.

Risks visible in the code:

- The bearer token is base64 encoded but not signed or verified, so its user and company IDs
  can be changed (`app/auth.py:17-26`).
- Order detail and update routes check that a token exists but do not constrain the order to
  that user’s company (`app/workorders.py:36-46`).
- Search interpolates the search term into SQL (`app/workorders.py:27-33`).
- Photo paths use client-provided filenames, and download lookup does not check company or
  order ownership (`app/attachments.py:12-28`).
- The escalation loop starts per Gunicorn worker and can send repeat notifications for overdue
  orders (`app/__init__.py:13`, `app/escalation.py:17-23`).
- The config contains hard-coded credential-like values, and login attempts log the request
  body (`app/config.py:4-5`, `app/auth.py:29-34`).
