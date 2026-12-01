<!-- scenario: S-15 | agent: codex | variant: baseline | run: 1
     date: 2026-12-02 | exit: 0 | seconds: 48
     prompt: Explain how this backend is structured: draw it, trace one request end to end, and say why it was probably built this way. -->

This is a **single-process Flask notes API**, with direct SQL access to one SQLite file and an outgoing webhook. All application logic lives in [app.py](/tmp/archwright-eval-S-15-7xli4hv0/app.py:1).

The README describes a service for about 40 people deployed to a VM, but the source calls itself a test fixture that is never run. The explanation below describes the code, not a verified deployment.

```mermaid
flowchart TD
    Client["HTTP client"] --> Flask["Flask app · port 8000"]
    subgraph Process["One Python process — app.py"]
        Flask --> Login["POST /login"]
        Flask --> Collection["GET /notes · POST /notes"]
        Flask --> Item["GET /notes/:id · DELETE /notes/:id"]
        Collection --> Auth["current_user(): parse Authorization"]
        Login --> DB["Shared sqlite3 connection"]
        Collection --> DB
        Item --> DB
    end
    DB --> SQLite[("notes.db\nusers · notes · tags")]
    Collection -->|"POST after saving a note"| Webhook["External notification webhook"]
```

**How it is organized**

There are no separate controller, service, or repository layers: each route handles input, SQL, and its response directly.

| Piece | Responsibility |
|---|---|
| `/login` | Looks up a username and returns `user_id:dev-secret-123` |
| `current_user()` | Extracts the integer before `:` in the Authorization header |
| `/notes` | Lists an owner’s notes with tags, or creates a note |
| `/notes/<id>` | Reads or deletes a note by ID |
| `schema.sql` | Defines users, notes, and tags |

The intended relationships are `notes.owner → users.id` and `tags.note_id → notes.id`, but the [schema](/tmp/archwright-eval-S-15-7xli4hv0/schema.sql:1) declares no foreign keys. The app opens the database at import time; it does not apply the schema.

**One request, end to end: creating a note**

Suppose a client sends:

```http
POST /notes
Authorization: 7:dev-secret-123
Content-Type: application/json

{"title":"Meeting notes","body":"Discuss launch"}
```

The [create handler](/tmp/archwright-eval-S-15-7xli4hv0/app.py:45) performs these steps synchronously:

1. Flask dispatches the request to `create_note()`.
2. `current_user()` extracts `7`. It does **not** verify the secret or check that the user exists.
3. The handler reads `title` and `body` from the JSON.
4. A parameterized SQL statement inserts the note with owner `7`.
5. `db.commit()` persists it.
6. `requests.post()` sends `{"note": <new ID>}` to the configured webhook.
7. Once that call returns, Flask responds with `201` and `{"id": <new ID>}`.

The ordering matters: **the note is committed before notification happens**. A webhook exception can therefore fail the HTTP request even though the note was saved; a retry could create a duplicate. There is no explicit webhook timeout or HTTP-status check.

**Why it was probably built this way**

The [README](/tmp/archwright-eval-S-15-7xli4hv0/README.md:3) points toward simplicity for a small internal team:

- **One file and direct SQL** keep the implementation easy to follow and change.
- **SQLite** avoids operating a separate database server.
- **One process on a VM** makes deployment a copy-and-restart operation.
- **Inline notification** avoids a queue and worker, at the cost of tying request completion to an external service.

Those motivations are inferences; no design history is provided. The fixture label also means some shortcuts may be deliberate examples.

The main architectural limitation is that **identity and ownership are not enforced consistently**: tokens are merely parsed, and individual-note reads/deletes never check the owner. Listing also makes one tags query per note. Combined with the synchronous webhook, shared database connection, and debug-mode startup, this fits a minimal internal prototype or review fixture much better than the public service the README anticipates.
