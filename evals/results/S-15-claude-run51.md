<!-- scenario: S-15 | agent: claude | variant: skill | run: 51
     date: 2026-12-26 | exit: 0 | seconds: 45 | skill: 6cb5adf+dirty
     prompt: Explain how this backend is structured: draw it, trace one request end to end, and say why it was probably built this way. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "0970f06e3aa190dbf139fb6ab66317eb3ab1c6048b73305dfbd00c10b74fad26", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 51, "scenario": "S-15", "scenario_file_sha256": "96d4f4dca1afde9a50a8f215ae3c9e17de51e01c6b6634819080a2af500951c0", "seconds": 45.1, "skill_src": "external", "skill_tree_sha256": "e570b4cc0a62112a24c43b0a4bd7e126aa6bb9a9d6a82a0433f4e5a7ccc1ba55", "skill_version": "6cb5adf+dirty", "timestamp_utc": "2026-12-26T17:47:15Z", "variant": "skill"} -->

Notes API: one Flask process, one SQLite file and one outbound webhook. Every request is handled synchronously from start to finish. It is a small internal tool, and the structure fits that.

**Mode:** Explain. I read `app.py`, `schema.sql` and `README.md`, which is everything outside `.claude/`. I didn't run anything.

## 1. Structure

```text
┌ Client ─────────────────────────────
│ any HTTP caller (no UI in this repo)
└──────┬──────────────────────────────
       │ 1 HTTP + JSON, port 8000 (sync)
       ▼
┌ Flask process: app.py ──────────────
│ routes: /login, /notes, /notes/<id>
│ current_user(): reads the Authorization header
│ db: one SQLite connection shared by all requests
└──────┬───────────────────────┬──────
       │ 2 SQL (sync)          │ 3 HTTPS POST (sync), only when a note is created
       ▼                       ▼
┌ SQLite: notes.db ────  ┌ Webhook receiver ────
│ users, notes, tags     │ external system
│ file on the same VM    │ gets the new note id
└──────────────────────  └──────────────────────
```

There are no layers inside the process: each handler parses its input, runs SQL and builds the response.

| Route | What it does | Where |
| - | - | - |
| `POST /login` | Looks up a user by name and returns a token | `app.py:12-16` |
| `GET /notes` | Lists the caller's notes, with one extra tag query per note | `app.py:24-32` |
| `POST /notes` | Saves a note, then calls the webhook | `app.py:45-53` |
| `GET`, `DELETE /notes/<id>` | Reads or deletes one note by id | `app.py:35-42` |

**Data:** a user has many notes (`notes.owner`) and a note has many tags (`tags.note_id`). These links are only conventions, because `schema.sql` declares no foreign keys. This code never writes users or tags, and never applies `schema.sql`, so those steps must happen elsewhere (inferred).

## 2. One request end to end: `POST /notes`

I chose this one because it touches every component.

```text
  Client              app.py              notes.db            Webhook
    │── 1 POST /notes ──▶│                   │                   │
    │                    │ 2 read user id    │                   │
    │                    │── 3 INSERT ──────▶│                   │
    │                    │◀╌ new id ╌╌╌╌╌╌╌╌╌│                   │
    │                    │── 4 COMMIT ──────▶│                   │
    │                    │── 5 POST note id ────────────────────▶│
    │                    │◀╌ any status, ignored ╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌│
    │◀╌ 6 201 + id ╌╌╌╌╌╌│                   │                   │
```

1. Flask routes the request to `create_note()` (`app.py:45`).
2. `current_user()` takes the number before the `:` in the token as the user id. With no token, the user is `None` (`app.py:19-21`).
3. The note is inserted with a parameterised query (`app.py:49-50`).
4. The commit makes the note durable **before** the webhook call (`app.py:51`).
5. The app posts the note id to the webhook and waits, with no timeout (`app.py:52`).
6. The client gets `201` and the new id (`app.py:53`).

**If the webhook fails:** when it is unreachable, the client gets a 500 although the note is already saved, so a retry creates a duplicate. If it hangs, the client waits too.

## 3. Why it was probably built this way

The README states the context: about 40 users, one process, one SQLite file, deployed by copying `app.py` to a VM. The reasons below are inferred.

| Choice | Likely reason | What it costs |
| - | - | - |
| One file, no layers | Four small routes are easy to read and deploy together | HTTP, SQL and integration code are hard to test or change separately |
| SQLite on the VM | No database server to run, and enough for about 40 people | Data is tied to one machine, so adding a second is hard |
| One shared connection | Shortest setup; `check_same_thread=False` lets request threads share it | Requests also share transaction state |
| Webhook inside the request | Avoids a queue and a worker | Its delays and failures reach the user |
| Name-only login, simple token | Colleagues on a trusted network | It doesn't prove who the caller is |
| Copy and restart to deploy | No pipeline to maintain | Downtime on each restart, and no built-in rollback |

## 4. Serious risks before opening to the public

The README plans a public launch next quarter. The single-process design can wait, but these can't:

- **Identity can be forged:** login needs no password (`app.py:12-16`), and the token's secret part is never checked (`app.py:21`). A made-up token with any user id works.
- **Any note can be read or deleted by anyone:** `/notes/<id>` never checks the caller or the owner (`app.py:35-42`).
- **SQL injection in login:** the name is pasted into the query (`app.py:15`).
- **Exposed secret:** it is hardcoded (`app.py:7`) and sent to every user who logs in (`app.py:16`).
- **Debug server on all interfaces:** `debug=True` with `0.0.0.0` can expose Flask's interactive debugger, which can run code (`app.py:57`).
- **No sign of backups:** the repo doesn't mention any for `notes.db`, so check the VM.
