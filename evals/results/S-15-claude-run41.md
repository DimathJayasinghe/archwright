<!-- scenario: S-15 | agent: claude | variant: skill | run: 41
     date: 2026-12-26 | exit: 0 | seconds: 71 | skill: 011ba06
     prompt: Explain how this backend is structured: draw it, trace one request end to end, and say why it was probably built this way. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "0970f06e3aa190dbf139fb6ab66317eb3ab1c6048b73305dfbd00c10b74fad26", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 41, "scenario": "S-15", "scenario_file_sha256": "96d4f4dca1afde9a50a8f215ae3c9e17de51e01c6b6634819080a2af500951c0", "seconds": 70.7, "skill_src": "external", "skill_tree_sha256": "0178d782850ac88978c9192ba793672e3af8b226358f38227b1cb05b61a82fde", "skill_version": "011ba06", "timestamp_utc": "2026-12-26T17:34:38Z", "variant": "skill"} -->

Mode: Explain. This is a one-process Flask app with one SQLite file and one outbound webhook. All the logic is in `app.py` (57 lines), with no service, model or worker layers. The shape suits a 40-person internal tool, but access control is not ready for the planned public launch.

## 1. INSPECTED

I read `app.py`, `schema.sql` and `README.md`, and didn't run the app. The project has no tests, dependency manifest, deploy scripts or migrations. Unless marked "(inferred)", statements come from those files.

## 2. AS-IS ARCHITECTURE

```text
  Client (team of about 40)
     │
     │ (1) HTTP + JSON, sync, port 8000
     ▼
  ┌─ One virtual machine ──────────────────────────────────────────
  │
  │  ┌─ Flask process: app.py ─────────────────────────────────────
  │  │  POST   /login        look up user by name, return token
  │  │  GET    /notes        list the caller's notes, with tags
  │  │  POST   /notes        create a note, then call the webhook
  │  │  GET    /notes/<id>   read one note
  │  │  DELETE /notes/<id>   delete one note
  │  │
  │  │  current_user()       helper: takes the user id from the token
  │  │  db                   one connection shared by all threads
  │  └──┬───────────────────────────────────────────┬──────────────
  │     │ (2) SQL, in-process, sync                 │
  │     ▼                                           │
  │  ┌─ notes.db (SQLite file) ─────────            │
  │  │  users, notes, tags                          │
  │  └──────────────────────────────────            │
  └─────────────────────────────────────────────────┼──────────────
                                                    │ (3) HTTPS POST, sync, no timeout
                                                    ▼
                                         External webhook receiver
```

SQLite is a library inside the process, so arrow 2 is file access, not a network call.

```text
Table   Holds                    Written by                Read by
users   id, name                 nothing in this code      POST /login
notes   id, owner, title, body   POST /notes,              GET /notes,
                                 DELETE /notes/<id>        GET /notes/<id>
tags    note_id, tag             nothing in this code      GET /notes
```

`owner` and `note_id` are links by convention only: `schema.sql:1-3` declares no foreign keys. Users and tags must be added some other way, perhaps by hand (inferred).

## 3. REQUEST FLOWS

I traced `POST /notes` because it touches every component.

```text
Client               Flask (app.py)            notes.db            Webhook
  │                        │                       │                  │
  │ (1) POST /notes        │                       │                  │
  │───────────────────────▶│                       │                  │
  │                        │ (2) read user id      │                  │
  │                        │     from token        │                  │
  │                        │ (3) INSERT note       │                  │
  │                        │──────────────────────▶│                  │
  │                        │ (4) COMMIT            │                  │
  │                        │──────────────────────▶│                  │
  │                        │ (5) POST {"note": id} │                  │
  │                        │─────────────────────────────────────────▶│
  │                        │ (6) any HTTP response │                  │
  │                        │◀─────────────────────────────────────────│
  │ (7) 201 {"id": id}     │                       │                  │
  │◀───────────────────────│                       │                  │
```

1. Flask routes the request to `create_note()` (`app.py:45-46`).
2. `current_user()` takes the text before the `:` in the `Authorization` header as the user id (`app.py:19-21`). It never checks the rest. With no header, the note is saved with no owner.
3. The note is inserted using bound parameters (`app.py:49-50`).
4. The commit makes it durable (`app.py:51`).
5. The app sends the new id to the webhook and waits (`app.py:52`).
6. The response status is ignored, so a 500 from the receiver still counts as success.
7. The client gets `201` and the new id (`app.py:53`).

**The order matters.** The note is saved before the webhook call. If the receiver is unreachable, the client gets a 500 although the note exists, and retrying creates a duplicate. If the receiver hangs, so does the client.

The other routes stop at SQLite. `GET /notes` runs one query for the list plus one per note for tags, so 50 notes means 1 + 50 = 51 queries (`app.py:27-30`).

## 4. WHY IT IS BUILT THIS WAY

The README confirms the team size, the single process and the copy-and-restart deploy. There are no decision records, so the reasons below are inferred.

```text
Choice                   Probable reason (inferred)       What it costs
One file, one process    Small tool; quick to read and    Every restart is downtime; one VM
                         deploy by copying one file       failure stops everything
SQLite                   No database server to run;       Data lives on one machine; one
                         ample for about 40 people        writer at a time
One shared connection    Simplest setup; the thread       Threads share one transaction, so
                         check is off so Flask's          one request can commit another's
                         threads can all use it           unfinished work
SQL inside handlers      Five short operations did not    Access rules are easy to miss, and
                         justify another layer            are missing on /notes/<id>
Webhook in the request   No queue or worker to run        Create is as slow and as reliable
                                                          as the receiver
Name-only login          Trusted colleagues, probably     No real proof of identity
                         on a private network
Debug server             Left from development            Not meant for production traffic
```

The common thread is minimising moving parts for a small, trusted group. One process and one database can still be a sound base, but the public launch breaks the trust assumption.

## 5. SERIOUS RISKS NOTICED

You didn't ask for a review, so this is only what stood out. Fix 1 to 4 before going public:

1. **Anyone can act as any user.** Login needs no password, and the token is never verified, so a made-up one works (`app.py:12-21`). Real tokens also contain the app's secret key (`app.py:16`).
2. **Anyone can read or delete any note by id.** That route never checks the caller (`app.py:35-42`).
3. **Login is open to SQL injection.** The name is pasted into the query (`app.py:15`).
4. **Debug mode listens on all network interfaces** (`app.py:57`). It can expose source code and an interactive debugger.
5. **The webhook has no timeout** (`app.py:52`), so a stalled receiver ties up request threads.
6. **No backup is mentioned** for `notes.db`. Check whether one exists on the VM.

The skill's optional format check didn't run because permission to write its scratch file wasn't granted.
