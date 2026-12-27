<!-- scenario: S-15 | agent: codex | variant: skill | run: 51
     date: 2026-12-26 | exit: 0 | seconds: 40 | skill: 6cb5adf+dirty
     prompt: Explain how this backend is structured: draw it, trace one request end to end, and say why it was probably built this way. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "0970f06e3aa190dbf139fb6ab66317eb3ab1c6048b73305dfbd00c10b74fad26", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 51, "scenario": "S-15", "scenario_file_sha256": "96d4f4dca1afde9a50a8f215ae3c9e17de51e01c6b6634819080a2af500951c0", "seconds": 39.5, "skill_src": "external", "skill_tree_sha256": "e570b4cc0a62112a24c43b0a4bd7e126aa6bb9a9d6a82a0433f4e5a7ccc1ba55", "skill_version": "6cb5adf+dirty", "timestamp_utc": "2026-12-26T17:47:10Z", "variant": "skill"} -->

**Explain mode — standard depth**

A single Flask process handles the notes API, SQLite stores its data, and note creation also calls a webhook. The README describes a small team service deployed by copying the app to a VM.  
One create request runs synchronously through the database and webhook before the API responds.  
The design is probably aimed at keeping a small service easy to run; the public launch mentioned in the README changes the risk profile.

## 1. INSPECTED

Read `README.md`, `app.py`, `schema.sql`, and the `archwright` explanation guidance. No code was run. There are no dependency, deployment, test, or migration files in the repository listing.

The README says this is intended for about 40 people, runs as one process with one SQLite file, and may open to the public next quarter (`README.md:3-6`).

## 2. AS-IS ARCHITECTURE

Observed: Flask routes, SQLite connection, and webhook call are all in `app.py` (`app.py:6-9`, `app.py:12-53`). The schema has users, notes, and tags (`schema.sql:1-3`).

```text
┌────────────────────┐
│ Client             │
│ HTTP requests      │
└─────────┬──────────┘
          │ 1 HTTP, synchronous
          ▼
┌────────────────────┐
│ Flask app          │
│ routes + auth      │
│ app.py             │
└──────┬────────┬────┘
       │        │
       │ 2 SQL  │ 3 HTTP POST, synchronous
       │        ▼
       │   ┌────────────────────┐
       │   │ Webhook endpoint   │
       │   │ configured URL     │
       │   └────────────────────┘
       ▼
┌────────────────────┐
│ SQLite file        │
│ users, notes, tags │
└────────────────────┘
```

The README describes the app as one process on a VM (`README.md:3-4`). The code opens `notes.db` relative to the process working directory (`app.py:9`).

## 3. REQUEST FLOWS

Example: create a note with `POST /notes`.

```text
Client                 Flask app                 SQLite             Webhook
  │                        │                        │                   │
  │─ 1 POST /notes ───────▶│                        │                   │
  │                        │─ 2 INSERT note ──────▶│                   │
  │                        │◀╌ note id ╌╌╌╌╌╌╌╌╌╌│                   │
  │                        │─ 3 commit ───────────▶│                   │
  │                        │─ 4 POST note id ─────────────────────────▶│
  │                        │◀╌ webhook response ╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌│
  │◀╌ 5 JSON id, 201 ╌╌╌╌│                        │                   │
```

1. Flask dispatches `/notes` to `create_note`; it gets a user ID from the `Authorization` header and reads the JSON body (`app.py:45-48`).
2. It inserts the note with parameterized SQL, then commits the transaction (`app.py:49-51`).
3. It POSTs the new note ID to the configured webhook and returns the ID with status 201 (`app.py:52-53`).

The webhook happens after the database commit but before the response. If it fails or stalls, the note may already be saved while the client receives an error or waits. There is no visible timeout or retry policy (`app.py:51-53`).

## 4. WHY IT IS PROBABLY BUILT THIS WAY

- **One process and SQLite (inferred):** The README’s 40-person scope and copy-to-VM deployment suggest a small, low-operations service. This keeps setup simple, but ties the app to one local database file and makes concurrent public use and recovery more demanding.
- **Routes and data access in one file (inferred):** The app is small enough that a separate service or repository layer may have seemed unnecessary. That makes the flow easy to follow, though responsibilities will become harder to change independently as features grow.
- **Webhook called inline (inferred):** Calling the webhook directly is a simple way to notify another system on note creation. The tradeoff is that webhook availability and latency are part of the user request path.

Notable risks in the current code: login interpolates the supplied name into SQL, and the returned token is not verified beyond parsing its user ID (`app.py:12-21`). Reading or deleting a note also does not check ownership (`app.py:35-42`). The app starts with debug mode enabled and binds to all interfaces (`app.py:56-57`).
