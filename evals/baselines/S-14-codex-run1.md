<!-- scenario: S-14 | agent: codex | variant: baseline | run: 1
     date: 2026-12-02 | exit: 0 | seconds: 60
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->

**This backend is not ready for public access. Fix authentication and authorization first.** Its small size and use of SQLite are secondary; the critical problem is that it trusts callers and mixes request handling, persistence, and external delivery without reliable boundaries.

1. **Critical — anyone can impersonate users or access their notes.**  
   Login requires only a name, interpolates it into SQL, and returns a token containing a hardcoded secret. `current_user()` accepts the numeric prefix without verifying anything ([app.py:12](/tmp/archwright-eval-S-14-yml437vo/app.py:12)). Worse, individual-note GET and DELETE never authenticate or check ownership ([app.py:35](/tmp/archwright-eval-S-14-yml437vo/app.py:35)).  
   **Fix first:** use established authentication, require a verified identity on every notes endpoint, and scope every read/delete to that identity. Parameterize the login query. Add tests proving anonymous and cross-user requests cannot read, create, or delete notes.

2. **High — database writes and webhook delivery have inconsistent failure semantics.**  
   Creation commits the note, then calls the webhook synchronously without a timeout or checking its response ([app.py:45](/tmp/archwright-eval-S-14-yml437vo/app.py:45)). A connection failure can return an error after saving the note; retries can create duplicates. A stalled webhook ties up request capacity.  
   **Fix next:** save a delivery job alongside the note in one transaction, then deliver asynchronously with bounded timeouts, retries, and deduplication. Define idempotency for creation.

3. **High — database ownership and integrity are poorly controlled.**  
   All requests share one global SQLite connection with thread checking disabled ([app.py:9](/tmp/archwright-eval-S-14-yml437vo/app.py:9)). Concurrent requests can share transaction state. The schema permits ownerless notes and orphaned tags, with no foreign keys or required-field constraints ([schema.sql:1](/tmp/archwright-eval-S-14-yml437vo/schema.sql:1)).  
   **Fix:** use request-scoped connections and explicit transaction/rollback handling; add constraints and migrations. SQLite may remain suitable initially—choose PostgreSQL based on expected write concurrency and deployment needs.

4. **High — the documented deployment exposes development behavior.**  
   The README launches the application directly, which enables debug mode on all interfaces ([README.md:3](/tmp/archwright-eval-S-14-yml437vo/README.md:3), [app.py:56](/tmp/archwright-eval-S-14-yml437vo/app.py:56)). Inputs and authorization headers also lack validation, so malformed requests can produce unhandled exceptions.  
   **Before launch:** disable debug, use a production server, validate inputs, bound request sizes, and add rate limits. Establish reproducible dependencies/deployment, monitoring, and tested backup restoration; none are provided here.

5. **Medium — listing cost grows without bounds.**  
   Listing loads every note and performs another query for each note’s tags; neither lookup has a supporting schema index ([app.py:24](/tmp/archwright-eval-S-14-yml437vo/app.py:24)).  
   **Fix:** paginate, fetch tags in bulk, and index `notes.owner` and `tags.note_id`.

Keep this a **modular monolith**: separate HTTP/authentication, note operations, database access, and background delivery. Microservices would add complexity without fixing these defects.

I inspected all three project files and confirmed SQL injection and acceptance of ownerless notes using an in-memory database. I did not run the service or assess external infrastructure. The first launch gate should be demonstrated authentication and owner isolation across every endpoint.
