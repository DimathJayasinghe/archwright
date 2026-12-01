<!-- scenario: S-15 | agent: codex | variant: skill | run: 3
     date: 2026-12-02 | exit: 0 | seconds: 1689
     prompt: Explain how this backend is structured: draw it, trace one request end to end, and say why it was probably built this way. -->

Explain mode: this is a **single-process Flask notes API backed by one SQLite file**, with a synchronous outbound webhook.

The README describes a service for about 40 people, deployed by copying `app.py` to a VM and restarting it. However, `app.py` explicitly calls itself a test fixture that is never run, so this is a static explanation of the supplied code—not verification of a live deployment. ([README.md](/tmp/archwright-eval-S-15-bypl_6s4/README.md:3), [app.py](/tmp/archwright-eval-S-15-bypl_6s4/app.py:1))

**How it is structured**

```text
┌─────────────────────────────────────┐
│ Client                              │
└─────────────────────────────────────┘
        │ 1. HTTP request (sync)
        ▼
┌─────────────────────────────────────┐
│ Flask application: app.py           │
│ Routes + identity parsing + SQL     │
│ JSON responses + webhook call       │
└─────────────────────────────────────┘
        │ 2. SQL reads/writes (sync)
        ▼
┌─────────────────────────────────────┐
│ SQLite: notes.db                    │
│ users, notes, tags                  │
└─────────────────────────────────────┘

After a note insert commits:
┌─────────────────────────────────────┐
│ Flask: create_note()                │
└─────────────────────────────────────┘
        │ 3. POST note ID (sync)
        ▼
┌─────────────────────────────────────┐
│ External notification webhook       │
│ hooks.example.test/notify           │
└─────────────────────────────────────┘
        │ 4. Call returns; Flask sends client 201
```

There are no separate controller, service, or repository layers: each route handles HTTP input, database access, and output directly. A single database connection is created when the module loads and shared by the handlers. There is no queue, worker, or cache in the supplied implementation. ([app.py](/tmp/archwright-eval-S-15-bypl_6s4/app.py:6))

The data model has three tables:

- `users`: an ID and name.
- `notes`: an ID, owner ID, title, and body.
- `tags`: a note ID and tag text.

Ownership and tag relationships are implied by the columns; the schema does not declare foreign keys or additional indexes. ([schema.sql](/tmp/archwright-eval-S-15-bypl_6s4/schema.sql:1))

The API surface is small:

| Route | Behavior |
|---|---|
| `POST /login` | Looks up a name and returns a token-shaped string |
| `GET /notes` | Lists the claimed user’s notes, querying tags separately for each |
| `GET /notes/<id>` | Fetches a note by ID |
| `DELETE /notes/<id>` | Deletes a note by ID and commits |
| `POST /notes` | Inserts a note, commits, then calls the webhook |

**One request, end to end**

Consider `POST /notes` with `Authorization: 7:anything` and JSON containing `title` and `body`.

1. Flask dispatches to `create_note()`.
2. `current_user()` takes the header’s text before `:` and converts it to an integer. This produces owner `7`; it does **not** validate the rest of the token.
3. The handler reads the JSON and executes a parameterized `INSERT` into `notes`.
4. `db.commit()` commits the note **before** contacting the notification system.
5. `requests.post()` sends `{"note": <new ID>}` to the webhook. This happens synchronously, with no explicit timeout.
6. If that call returns normally, Flask sends `201` with `{"id": <new ID>}`. The webhook’s HTTP status is not checked.

These steps are directly visible in [create_note()](/tmp/archwright-eval-S-15-bypl_6s4/app.py:45) and [current_user()](/tmp/archwright-eval-S-15-bypl_6s4/app.py:19).

The transaction boundary matters: if the webhook raises an exception, the note remains committed even though the request fails. A client retry can therefore create another note. If the webhook returns an error status without raising, the API still returns `201`.

**Why it was probably built this way**

The motivations below are inferred; the repository contains no architectural decision records.

```text
D1  One application containing all layers
    Context   : F1: README describes roughly 40 internal users.
    Options   : (a) direct route handlers  (b) separated modules/services
    Chosen    : (a), observed
    Because   : F1 likely favored a short implementation and simple deployment.
    Gave up   : Clear boundaries for testing and changing business logic.
    Revisit if: Changes repeatedly affect several handlers; split modules first.

D2  SQLite in a local file
    Context   : F2: README describes one process on one VM.
    Options   : (a) SQLite  (b) a separate database server
    Chosen    : (a), observed
    Because   : F2 allows persistence without operating another service.
    Gave up   : Easy multi-host deployment and independent database scaling.
    Revisit if: Multiple app hosts or measured write contention become necessary.

D3  Inline notification after commit
    Context   : F3: Note creation sends one webhook.
    Options   : (a) synchronous call  (b) durable outbox and worker
    Chosen    : (a), observed
    Because   : F3 can be implemented with one call and no worker infrastructure.
    Gave up   : Fast, independent responses and reliable notification retries.
    Revisit if: Webhook delays or delivery failures affect users.
```

The small deployment explains the simplicity. It does not establish capacity: 40 users alone tells us neither request rate nor concurrent writes.

**Where this structure becomes risky**

| Priority | Evidence and consequence |
|---|---|
| Critical | Identity is merely parsed; individual-note reads and deletes do not check ownership. Callers can claim another user or access notes by ID. |
| High | Login interpolates user input into SQL and has no password verification. |
| High | The webhook can delay or fail an already-committed creation request. |
| Medium | Listing `N` notes performs `1 + N` SQL queries because tags are fetched individually. |
| Medium | The documented startup enables debug mode on all interfaces; deployment hardening and recovery procedures are not supplied. |

Evidence: [login and identity](/tmp/archwright-eval-S-15-bypl_6s4/app.py:12), [listing](/tmp/archwright-eval-S-15-bypl_6s4/app.py:24), [individual-note access](/tmp/archwright-eval-S-15-bypl_6s4/app.py:35), [startup](/tmp/archwright-eval-S-15-bypl_6s4/app.py:56).

Given the README’s planned public launch, the first changes should be real authentication, ownership checks, parameterized login SQL, and production serving configuration. Next, define notification failure behavior and add bounded calls or durable delivery. Optimize tag fetching and reconsider the database when measurements justify it; the supplied code provides no reason to introduce microservices.
