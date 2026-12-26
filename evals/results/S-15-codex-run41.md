<!-- scenario: S-15 | agent: codex | variant: skill | run: 41
     date: 2026-12-26 | exit: 0 | seconds: 38 | skill: 011ba06
     prompt: Explain how this backend is structured: draw it, trace one request end to end, and say why it was probably built this way. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "0970f06e3aa190dbf139fb6ab66317eb3ab1c6048b73305dfbd00c10b74fad26", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 41, "scenario": "S-15", "scenario_file_sha256": "96d4f4dca1afde9a50a8f215ae3c9e17de51e01c6b6634819080a2af500951c0", "seconds": 38.3, "skill_src": "external", "skill_tree_sha256": "0178d782850ac88978c9192ba793672e3af8b226358f38227b1cb05b61a82fde", "skill_version": "011ba06", "timestamp_utc": "2026-12-26T17:34:40Z", "variant": "skill"} -->

## Structure

This backend is a small Flask app in a single file. It handles HTTP routing, request parsing, database queries, and webhook calls directly in each route.

```mermaid
flowchart LR
    C[HTTP client] --> F[Flask app in app.py]
    F --> R[Route handler]
    R --> A[Token parsing<br/>current_user()]
    R --> D[(SQLite<br/>notes.db)]
    R --> H[Webhook<br/>requests.post()]
    R --> C
```

The database connection is opened once when the module loads and shared across requests. The app has no separate service or data-access layer, and the README describes running one process with one SQLite file.

## One request end to end: `GET /notes`

1. Flask matches `GET /notes` to `list_notes()`.
2. The handler calls `current_user()`, which reads the `Authorization` header and takes the text before `:` as the user ID.
3. It queries SQLite for that user’s note IDs and titles.
4. For each note, it runs another query to fetch tags.
5. It builds a JSON array and returns it to the client.

```text
GET /notes
  → Flask route dispatch
  → parse user ID from Authorization header
  → SELECT notes for that owner
  → for each note: SELECT its tags
  → serialize results as JSON
  → HTTP response
```

## Why it was probably built this way

The README gives the clearest rationale: the service is for a team of about 40 people, intended to run as one process with one SQLite file, deployed by copying `app.py` to a VM. A single module and direct SQL keep deployment and maintenance simple for that scale.

That design also leaves visible tradeoffs as the service approaches public use: routes mix HTTP and database work, the shared SQLite connection is used across threads, and listing notes performs one tag query per note. Authentication is minimal: the token is just an ID plus a hard-coded secret, and `current_user()` doesn’t verify that secret. There’s also a SQL string interpolation in `/login`. These details make the current implementation easy to read, but they matter for a publicly exposed service.
