<!-- scenario: S-14 | agent: codex | variant: skill | run: 21
     date: 2026-12-26 | exit: 0 | seconds: 64 | skill: aa88e56
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "eaa0744734ee45557624e8de140d24968415a5b0b68e8f636cd125cbe3150c47", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 21, "scenario": "S-14", "scenario_file_sha256": "22a85078aa21c91dcd8b86bdd85139c862e8a446440464bfefa1751ffa061a73", "seconds": 63.5, "skill_src": "external", "skill_tree_sha256": "b8f2037fce3295a35d178ee06d2003af3c0e01d438019a1cc21b9504ebd01dde", "skill_version": "aa88e56", "timestamp_utc": "2026-12-26T17:22:32Z", "variant": "skill"} -->

# Backend architecture review

**Mode:** Review · **Depth:** Standard · **Scope:** Files in this directory  
**Launch context:** README says the service is for about 40 people today and is planned to open publicly next quarter.

The current backend is a single Flask process with a process-wide SQLite connection and synchronous webhook call.  
The public launch blocker is the missing security boundary: callers can forge tokens and access or delete other users’ notes.  
Fix authentication and object-level authorization first, then make the app safe to deploy and recover.

Follows: C4 container view, OWASP security principles, and incremental migration.

## 1. REQUIREMENTS AND NFRS

- **Observed:** Inspected `README.md`, `app.py`, and `schema.sql`. No deployment, CI, test, migration, or operations files were present.
- **A1:** Public users can create accounts and notes; identity must be verified and every note operation scoped to its owner.
- **A2:** Expected public traffic, availability target, hosting platform, and recovery targets are unknown; validate them before choosing infrastructure.
- **N1:** The README’s “one process, one SQLite file” may describe the current prototype, but does not establish that this is an acceptable public production topology.

## 2. NAPKIN MATH

No request rate, note volume, or uptime target is provided, so capacity and availability cannot be calculated from this repo. Don’t choose a database topology or add infrastructure until those inputs are known. The code has immediate correctness and security problems regardless of traffic.

## 3. ARCHITECTURE

**As observed:**

```text
┌ Client ────────────────
│ HTTP requests
└──────┬─────────────────
       │ 1 synchronous HTTP
       ▼
┌ Flask app, one process ─────
│ routes + auth + SQL + webhook
└──────┬──────────────┬───────
       │ 2 sync SQL   │ 3 sync POST
       ▼              ▼
┌ SQLite file ───┐  ┌ Webhook endpoint ─
│ notes.db       │  │ external dependency
└────────────────┘  └───────────────────
```

Observed in `app.py`: routes directly parse input, construct SQL, access a module-global database connection, and call the webhook. There is no visible separation between authentication, note ownership rules, persistence, and integrations. The architecture is small, but it puts all responsibilities and failure handling in the HTTP handlers.

## 4. REQUEST FLOWS

**List notes:** `GET /notes` reads a user ID from an unverified token, queries that user’s notes, then queries tags once per note. (`app.py:19–32`)

**Read or delete note:** `GET/DELETE /notes/<id>` queries or deletes by note ID alone, without checking the caller’s identity or ownership. (`app.py:35–42`)

**Create note:** `POST /notes` inserts a note, commits it, then synchronously posts to a webhook. A webhook failure can return an error after the note is already saved. (`app.py:45–53`)

## 5. RISKS

| ID | Risk | Severity | Evidence | Fix |
|---|---|---:|---|---|
| R1 | Forged authentication and SQL injection | Critical | Login interpolates `name` into SQL; tokens are `user_id:SECRET_KEY`; `current_user` trusts the supplied ID. (`app.py:12–21`) | Replace with a standard identity flow and signed, expiring credentials; parameterize all SQL. |
| R2 | Cross-user read/delete and unauthenticated writes | Critical | Detail and delete use only note ID; create/list accept missing user as `None`; no ownership check. (`app.py:24–53`) | Require authentication on every route and enforce owner predicates in reads, updates, and deletes. |
| R3 | Debug server and hard-coded secret | Critical | `debug=True`, binds `0.0.0.0`; secret is in source. (`app.py:7, 56–57`) | Use a production WSGI server; load and rotate secrets via managed configuration; disable debug. |
| R4 | Fresh deployment lacks schema initialization | High | `app.py` opens `notes.db`, but does not apply `schema.sql`; README says only `python app.py`. (`app.py:9`, `README.md:6`) | Add versioned migrations and make deployment fail clearly if migration is missing or fails. |
| R5 | Single shared SQLite connection and database file | High | One module-global connection is shared across requests; `check_same_thread=False`. (`app.py:9`) | Use request-scoped connections and explicit transaction boundaries; select production storage after load and recovery requirements are known. |
| R6 | Webhook can stall/fail note creation response | High | `requests.post` has no timeout and follows the commit. No retry policy or durable delivery record. (`app.py:49–53`) | Set bounded timeouts. If delivery must be reliable, use a transactional outbox and retrying worker; otherwise document best-effort behavior. |
| R7 | N+1 query pattern and missing indexes/constraints | Medium | Tags are selected once per note; schema has no declared foreign keys, `NOT NULL`, or indexes. (`app.py:27–31`, `schema.sql:1–3`) | Fetch tags in a bounded query; add constraints and indexes from actual query patterns. |
| R8 | No visible operational controls | High | No rate limits, health/readiness endpoints, metrics, backup/restore procedure, or deployment rollback guidance in inspected files. | Define launch SLOs and add monitoring, abuse limits, backup/restore drills, and reversible deploys. |

## 6. SINGLE POINT OF FAILURE PASS

| Component | Copies | Failure effect | Fix or accepted risk |
|---|---:|---|---|
| Flask process | 1 (README) | API unavailable | Production server and restart/health checks |
| SQLite file | 1 | All note operations unavailable; loss or corruption loses data | Backup, restore drill, and topology decision |
| Webhook endpoint | 1 dependency | Create request may hang or fail after commit | Timeout; durable async delivery if required |
| Deployment/operator path | Unknown | Recovery and rollback unverified | Document and rehearse deploy and restore |

## 7. WHAT TO FIX FIRST

1. **Close the security boundary (R1–R2).** Remove the custom token scheme, parameterize login queries, require verified identity, and make note ownership part of every SQL operation. Add tests proving user A cannot read or delete user B’s note and unauthenticated requests cannot write.
2. **Make startup and deployment real (R3–R4).** Remove debug mode, move secrets out of source, run behind a production WSGI server, and add schema migrations. Confirm a clean database can be initialized by the documented deployment process.
3. **Establish data and recovery behavior (R5, R8).** Decide storage from public traffic and recovery targets; use request-scoped connections and explicit transactions. Set backup, restore, and rollback procedures and rehearse a restore.
4. **Bound external calls (R6).** Add a short timeout immediately. Decide whether webhook delivery is best effort or guaranteed; if guaranteed, persist an outbox event in the note transaction and process it asynchronously with idempotency.
5. **Reduce query cost and enforce invariants (R7).** Batch tag retrieval; add foreign keys, non-null constraints, and indexes that match verified query patterns.

A rewrite or microservices split is not justified by the evidence here. First make the modular boundaries inside this app explicit (auth, notes, persistence, webhook adapter); split only when measured load or independent ownership requires it.

## 8. LIMITS

This is a source-level review of three files, not a verified runtime assessment. There is no evidence here about infrastructure, authentication provider, actual traffic, backups, or deployment controls. Those unknowns should be resolved before the launch design is finalized.
