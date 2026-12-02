<!-- scenario: S-10 | agent: opencode | variant: skill | run: 12
     date: 2026-12-02 | exit: 0 | seconds: 1647 | skill: 6129bb8 | model: seaglass-alpha-free
     prompt: Design the backend for our app. We expect 10 million users. -->

**Mode:** Greenfield design. **Depth:** standard. **Scale tier:** large (10M users). **Platform:** unknown → neutral design + compact AWS/Azure/Google Cloud map. **App type:** unknown → assumed consumer baseline in **A1** (marked); re-map §1/§4 when real features are known. **Also saved + linted** as `/tmp/opencode/design.md` (`lint_output.py` → exit 0; see Appendix).

**SUMMARY**
- Consumer app at 10M users: read-heavy, **~1,050 reads/s + ~105 writes/s peak**; a single multi-zone **PostgreSQL primary + read replicas + Redis + CDN** carries it; **no sharding at v1**.
- **Modular monolith** + **transactional outbox** + **managed queue** + **async workers**; **OIDC** identity; **object storage** media; optional search/analytics fed async.
- Biggest calls: **D1** monolith not microservices, **D2** PostgreSQL not NoSQL, **D4** cache-aside + replicas not bigger DB, **D5** outbox not dual-write.

**Follows:** C4 container view, ADR/MADR, arc42 order, Twelve-Factor, REST/HTTP RFC 9110 + RFC 9457 + OpenAPI, OAuth2 + OIDC, transactional outbox + idempotent consumers, cache-aside + CDN, keyset pagination, UUIDv7, OpenTelemetry, SLIs/SLOs + error budgets, OWASP + STRIDE, 3-2-1 backups, expand-and-contract.

---

## 1. REQUIREMENTS AND NFRS

```text
 ID   Type   Requirement                                                 Target / measure
 F1   func   register, sign in, sign out; manage own profile             p95 < 300 ms
 F2   func   create a content item (short text + optional media)         p95 < 500 ms; read-your-writes
 F3   func   read one content item                                       p95 < 200 ms
 F4   func   list items (own profile, recent global, cursor-paginated)   p95 < 250 ms; page <= 50
 F5   func   edit or delete own content item                             p95 < 500 ms; author-only
 F6   func   upload media; serve it optimized                            async; original + variants
 F7   func   (optional, pluggable) reactions / follows / notifications   eventual, <= 5 s
 N1   avail  user-facing reads almost never fail                         99.95% / month (~22 min)
 N2   avail  writes not lost once acknowledged                           RPO ~= 0 for acked writes
 N3   lat    interactive read/write latency                              p95 read <200 ms; write <500 ms
 N4   scal   handle 10M users + 10x headroom without redesign            triggers in section 12
 N5   dur    durable: no acked write lost; point-in-time recovery        PITR; backups section 9
 N6   sec    standard authn/authz, encryption, abuse limits              OWASP; section 8
 N7   priv   minimize PII; deletion; data residency ready                section 8, section 9
 N8   cons   consistency chosen per operation, not global                section 4
 N9   cost   cost-efficient managed services; no premature infra         section 9; verify prices
```

**Constraints:** team/budget/stack/platform unknown (**A_team**, **A_budget**, **A_stack**, **A_platform**). Small-team, cost-sensitive; managed services; no dedicated platform team. No realtime / no payments / no regulated data assumed.
**Non-goals:** realtime push (F7 optional), multi-region active-active v1, microservices v1, search ranking, analytics-grade history v1, payments, deep moderation, CDN caching of private per-user data.

**Assumptions** (labeled; numbers are inputs, not facts; verify with telemetry):
```text
 A1        app type    : consumer web+mobile; accounts + profile + user-posted items + read-heavy
                        lists; no realtime; no payments; no regulated PII. Unknown app; re-map sec 4.
 A2        users       : 10,000,000 registered (given).
 A3        DAU         : 10% of A2 = 1,000,000 / day.
 A4        writes      : 3 writes/DAU/day = 3,000,000/day; 1 content creation; 2 lightweight mutations.
 A5        reads       : 30 reads/DAU/day = 30,000,000/day; read:write ~= 10:1; read-heavy.
 A6        peak        : peak factor 3x average; separate spike reserve (sec 7 E9).
 A7        record size : avg 1 KB stored DB row; indexes + overhead on top; media NOT in DB.
 A8        content     : indefinite retention unless user deletes; ~1 item/day per active user.
 A9        media       : 0.3 media objects per content item avg; ~300 KB after compression; object
                        storage; DB keeps metadata only; retention per policy (sec 9).
 A10       cache       : ~90% read hit after warmup; hot set ~5% accessed daily; read-through.
 A11       capacity    : ~500 req/s sustained per app instance (TO LOAD TEST); 30% headroom.
 A12       replication : primary DB replication factor 3 (multi-zone); read replicas for reads.
 A13       stack       : no user stack; skeleton TypeScript; neutral ports; cloud map sec 9;
                        PostgreSQL chosen datastore.
 A_team    : small team, no dedicated platform/on-call team initially.
 A_budget  : cost-sensitive; prefer managed services; no premature infra.
 A_platform: platform unknown; neutral + 3-cloud map; asked in questions.
```

---

## 2. NAPKIN MATH

1 day = 86,400 s. Arithmetic shown; "so what" after each; `napkin.py`-verified. Estimates; no fake precision.
```text
 Registered users : 10,000,000                                                 (A2)
 DAU              : 10,000,000 x 0.10                 = 1,000,000 / day        (A3)

 WRITES
 writes total     : 1,000,000 x 3                     = 3,000,000 / day        (A4)
                  : 3,000,000 / 86,400                 = ~35 / s avg;  peak ~105 / s (A6,x3)
                  -> one multi-zone PostgreSQL primary handles ~100 writes/s; no write sharding v1
 content creation : 1,000,000 / 86,400                 = ~12 / s avg; ~35 / s peak (A4,A8)
                  -> async media + indexing + notifications off the critical path (D5)

 READS
 reads total      : 1,000,000 x 30                    = 30,000,000 / day       (A5)
                  : 30,000,000 / 86,400                = ~350 / s avg;  peak ~1,050 / s (A6,x3)
                  -> cache-aside + read replicas + CDN; one DB not a safe sole read path
 cache hit ~90%   : effective DB reads ~= ~105 / s peak + misses + own-writes (A10)
 cache latency    : 0.9 x 1 ms + 0.1 x 20 ms          = ~2.9 ms avg
 request rate pk  : ~1,050 reads + ~105 writes         = ~1,150 req/s peak
 app fleet        : ceil(1,150 / (500 x (1 - 0.30))) + 1 spare = 4; round up across 3 zones
                  => ~6 app instances; horizontally scalable stateless              (A11, script)

 STORAGE (DB rows only; media separate; retention A8)
 daily DB writes  : 3,000,000 rows/day (content + lightweight mutations)      (A4)
 1-year raw       : 3e6 x 1,000 B x 365                 = ~1.1 TB
 1-year replicated: x3 (A12)                            = ~3.3 TB             (script)
 5-year replicated: x3 x 5                              = ~16 TB              (script)
                  -> fits well-indexed PostgreSQL; plan disk; no sharding v1; trigger sec 12
 indexes          : ~+50% on top of raw table bytes for B-tree; plan disk
 hot working set  : ~5% of daily-active data (A10)      = small; fits RAM-backed Redis
 media inflow     : 1,000,000 x 0.3 x 300 KB            = ~90 GB / day        (A9,A8)
 1-year media     : ~33 TB (object storage; lifecycle; not DB)
                  -> object storage + CDN; DB metadata only; async processing (D9); verify pricing

 BANDWIDTH
 API egress       : ~1,050 reads/s peak x ~2 KB resp    = ~2 MB/s peak; trivial vs 1 Gbit/s
                  -> not a concern for API; media served via CDN separately

 AVAILABILITY
 target N1        : 99.95% / month = ~22 min downtime budget (napkin.py avail 99.95)
 serial path      : API + DB + cache + IdP ... multi-zone; no single-zone SPOF; section 7
 concurrency      : Little's Law; in-flight ~= rate x time-in-system; DB pool sized section 11
```

---

## 3. ARCHITECTURE

**Style:** modular monolith + async workers (D1). One deployable API + worker pool; modules own data; ports & adapters; no network-split microservices v1. Container level (C4). Numbers match §5 + comm map. Trust boundary at CDN/edge + LB; private subnets for data; §8.

**Sync read/write path**
```text
              ┌────────────────────────────┐
              │ Client                     │
              │ web + mobile app           │
              └──────────────┬─────────────┘
                            │ 1 HTTPS JSON sync
                            ▼
              ┌────────────────────────────┐
              │ CDN + edge                 │
              │ TLS WAF cache static + GET │
              └──────────────┬─────────────┘
                            │ 2 routed
                            ▼
              ┌────────────────────────────┐
              │ Load balancer              │
              │ multi-zone health checks   │
              └──────────────┬─────────────┘
                            │ 3 routed sync
                            ▼
              ┌────────────────────────────┐
              │ API service                │
              │ stateless modular monolith │
              └──────────────┬─────────────┘
                            │ 4 read/write sync
        ┌───────────────────┼───────────────────┐
        ▼                   ▼                   ▼
┌───────────────┐   ┌───────────────┐   ┌───────────────┐
│ Cache         │   │ Primary DB    │   │ Read replicas │
│ Redis         │   │ PostgreSQL    │   │ PostgreSQL    │
└───────────────┘   └───────────────┘   └───────────────┘
```

**Async pipeline** (transactional outbox; one idea)
```text
              ┌───────────────────────────────┐
              │ API service                   │
              │ writes + transactional outbox │
              └───────────────┬───────────────┘
                              │ 5 transactional outbox async
                              ▼
              ┌───────────────────────────────┐
              │ Outbox relay                  │
              └───────────────┬───────────────┘
                              │ 6 enqueue async
                              ▼
              ┌───────────────────────────────┐
              │ Message queue                 │
              │ managed                       │
              └───────────────┬───────────────┘
                              │ 7 consume async
                              ▼
              ┌───────────────────────────────┐
              │ Workers                       │
              │ media notify index cleanup    │
              └───────────────┬───────────────┘
                              │ 8 async
         ┌────────────────────┼────────────────────┐
         ▼                    ▼                    ▼
┌────────────────┐   ┌────────────────┐   ┌────────────────┐
│ Object storage │   │ Search index   │   │ Analytics      │
│ media + CDN    │   │ optional       │   │ optional       │
└────────────────┘   └────────────────┘   └────────────────┘
```
Identity provider (OIDC, D8) and object-storage pre-signed upload (D9) are edges in the comm map, not drawn above.

**Communication map** (one row/edge; sync/async explicit; timeout < caller; retry only idempotent + backoff+jitter+cap at one layer; never chain >2 sync hops; **no network inside a DB txn**; **outbox not dual-write**; ≤100 cols):
```text
 #    From -> To                Style  Proto      Timeout Retry      Idempotent by    On failure
 C1   Client -> CDN+edge        sync   HTTPS JSON 10 s    client 1x  Idempotency-Key  show error
 C2   CDN+edge -> LoadBal       sync   HTTPS      10 s    1x         -                503 page
 C3   LoadBal -> API            sync   HTTPS JSON 8 s     1x         Idempotency-Key  503
 C4   API -> Cache (Redis)      sync   RESP/TLS   100 ms  1x retry   key              DB on miss
 C5   API -> Primary DB         sync   SQL pool   2 s     none       txn + unique     503; rollback
 C6   API -> Read replica       sync   SQL pool   2 s     1x         read-only        fallback primary
 C7   API -> IdP (OIDC)         sync   HTTPS      1 s     1x         token verify     401; cache JWKS
 C8   API -> Primary DB(outbox) sync   SQL        2 s     none       insert outbox    same txn as C5
 C9   Outbox relay->PrimaryDB   sync   SQL        2 s     none       read + mark sent retry later
 C10  Outbox relay->Queue       async  -          -       relay      event id         retry; DLQ
 C11  Queue -> Workers          async  -          -       cap        event id; claim  DLQ + alert
 C12  Workers -> Object store   sync   HTTPS      5 s     3x backoff object key       retry; cleanup
 C13  Workers -> Search idx     async  HTTPS      5 s     3x backoff doc id           rebuild; opt
 C14  Workers -> Analytics      async  HTTPS      5 s     3x backoff event id         drop; opt
 C15  Workers -> Primary DB     async  SQL pool   2 s     none       conditional      retry; idempotent
 C16  Workers -> Notify ext     sync   HTTPS      5 s     3x backoff message key      DLQ; suppress
 C17  Client -> Object store    sync   HTTPS      10 s    1x         pre-signed valet retry upload
      (pre-signed URL; direct; not through API)
 C18  Workers -> CDN invalid.   async  HTTPS      5 s     1x         key              versioned names
```
**Sync vs async:** reads + own-write return need answer now → sync (C1-C7); slow work, fan-out, third parties, retries → async via outbox + queue (C8-C18; D5).

---

## 4. DATA MODEL AND API

PostgreSQL; single source of truth per entity; no cross-module table reads (repo per module). IDs **UUIDv7** (RFC 9562; D3) node-safe, non-enumerable, time-ordered; `BIGSERIAL` only internal append-only (outbox). UTC `timestamptz`; user zone separate. Optimistic `version`. Soft delete only where undo/audit needs it. **Keyset pagination.** Parameterized queries only.

```text
 users(id UUIDv7 PK, oidc_sub TEXT UNIQUE NOT NULL, email CITEXT UNIQUE, email_verified BOOL,
       display_name TEXT, avatar_object_key TEXT NULL, bio TEXT NULL, status TEXT,
       created_at timestamptz, updated_at timestamptz, deleted_at timestamptz NULL, version INT)
   access: by id; by oidc_sub; by email (login via IdP); own profile read/write
 content_items(id UUIDv7 PK, author_id UUID FK->users NOT NULL, type TEXT, body TEXT NULL,
       visibility TEXT, status TEXT, created_at, updated_at, deleted_at NULL, version INT, edited BOOL)
   access: by id; list by author keyset (created_at,id); list recent global keyset; filter visible +
           not deleted; count own; author-only mutate
   indexes: (author_id, created_at DESC, id DESC); (created_at DESC, id DESC) partial not-deleted
 media(id UUIDv7 PK, owner_id UUID FK->users, content_id UUID FK->content_items NULL, object_key TEXT,
       mime TEXT, size_bytes BIGINT, width INT, height INT, status TEXT, created_at, deleted_at NULL)
   access: by id; list by content_id; list own pending; status pending -> ready -> failed
   indexes: (content_id); (owner_id, status); unique(object_key)
 reactions(id, actor_id FK->users, target_id, target_type, kind, created_at,  [optional F7]
       UNIQUE(actor_id, target_id, target_type, kind))  eventual consistent
 follows(follower_id, followee_id, created_at, UNIQUE(follower_id,followee_id)) [optional F7]
 outbox(id BIGSERIAL PK, aggregate TEXT, event_type TEXT, payload JSONB, created_at,
       processed_at NULL, attempts INT)   access: unprocessed oldest-first; mark processed
   indexes: partial (processed_at IS NULL, id)
 idempotency_keys(key TEXT PK, user_id, request_hash, response JSONB, created_at, expires_at)
   access: by key; purge expired (cleanup job); retained >= 24h
```

**Consistency per operation** (not global):
```text
 create content      : strong; single txn; read-your-writes on primary for author; idempotent retry
 read own just-wrote : route to primary briefly; read-after-write (N8)
 read single/list    : eventual OK; cache-aside; replicas; stale bounded; hide deleted at read time
 edit/delete own     : strong; row lock / conditional UPDATE + version check; author-only
 reactions/follows   : eventual; atomic unique insert; counters derived async (not source of truth)
 media ready         : eventual; pending until worker marks ready; CDN versioned keys
 outbox consumers    : at-least-once; idempotent; tolerate reorder; claim pattern
```

**Feature sheets** (top 3; rest listed):
```text
Feature F1: Register + sign in + profile
Actor  : user | Rules: unique verified email; OIDC/OAuth2; no password stored by us (D8); owner-only
Data   : users; (credentials owned by IdP); avatar in object storage
States : invited -> active -> disabled -> deleted(soft); profile present|empty
Endpoints: POST /v1/auth/* (IdP); GET/PATCH /v1/me; GET /v1/users/{id}
Events : user.created, user.updated, user.deleted (outbox)
Jobs   : account purge (retention); deletion propagation
Edge   : E6,E7; duplicate email; email change; session invalidation; mass assignment
Tests  : duplicate signup; revoke session; cannot edit others; 401 vs 404
```
```text
Feature F2: Create content
Actor  : authenticated user
Rules  : author-only; validate size/type; idempotent create; media optional; visibility
Data   : content_items; media; outbox
States : draft -> pending_media -> active -> edited -> deleted
Endpoints: POST /v1/contents; POST /v1/media/presign; POST /v1/media/{id}/complete; GET /v1/media/{id}
Events : content.created, content.updated, content.deleted, media.ready (outbox)
Jobs   : media process; index; notify; orphan cleanup
Edge   : E1 duplicate submit; E8 partial; media fails; huge input; injection
Tests  : retry same key; concurrent; authz; media pending read; hide deleted
```
```text
Feature F3/F4: Read content + list
Actor  : any (per visibility); read-heavy
Rules  : visibility filter; hide deleted; keyset pagination; cacheable; rate limits
Data   : content_items; users(author); media; cache
States : active | edited | deleted
Endpoints: GET /v1/contents/{id}; GET /v1/contents; GET /v1/users/{id}/contents
Events : consumes content.*, media.ready; optional search/index
Jobs   : cache invalidation on update/delete; optional search rebuild
Edge   : E5 pagination on changing data; E9 spike; cache stampede; deleted while reading
Tests  : keyset stable; deleted filtered; visibility; cache fallback; stale bounded
```
Other features by name (same patterns): F5 edit/delete own; F6 media; F7 optional reactions/follows/notifications; profile; auth. Optional **CQRS read model** only if list shapes diverge (trigger §12), not v1.

**API contract:** REST/HTTPS-JSON; OpenAPI; versioned `/v1`; **RFC 9457** problem details; 429 + Retry-After; keyset `?cursor=&limit=`; **Idempotency-Key** on all POST writes (24h; same key+same body → stored response; conflict on key reuse with diff body); expand-and-contract; semver for events; no breaking changes without version.

**Endpoint cards** (order; txn boundary; `...` elided):
```text
POST /v1/contents                                          feature F2, decision D2,D3,D5
Auth   : valid OIDC token; author = token sub; rate limit (D12); 401/429
Input  : header Idempotency-Key (required); body {type, body?, visibility?, media_ids?}; <= 64 KB
Limits : per-user create rate; body size; media count; 429 + Retry-After
Steps  : 1 validate + sanitize input                    -> 400 on invalid
       2 look up idempotency key; if found return stored -> retry-safe
       3 BEGIN
       4 verify media_ids owned + ready (or attach later)-> 400/409
       5 insert content_item (id=UUIDv7) status active   -> 409 on dup
       6 link media (update media.content_id) conditional-> 409 on conflict
       7 insert outbox content.created (same txn)        (D5; no network in txn)
       8 store idempotency key + response (same txn)
       9 COMMIT                                         -> 503 on DB timeout; rollback
       10 async after commit: media process, index, notify (via outbox; never before commit)
Response: 201 {id,...}; 4xx RFC9457; 503 | Side eff: only after commit, via outbox; idempotent
Retry  : yes by Idempotency-Key 24h | Budget: p95 <500 ms; DB <100 ms
Observe: log id, author, outcome; metric content_created{outcome}; trace span/step
```
```text
GET /v1/contents/{id}                                      feature F3, decision D4,D7
Auth   : token optional (visibility); 404 not 403 for hidden/other-user; rate limit | Input: id UUIDv7
Steps  : 1 check cache (key content:id) -> hit: return
       2 on miss read read-replica (fallback primary) -> 404 if absent/not visible/deleted
       3 set cache short TTL + version; never cache per-user private pages (N6)
       4 return; (read-after-write author routed to primary briefly; D7)
Response: 200; 404; 429; 503 | Retry: safe; timeout 200ms budget | Budget: p95 <200 ms
Observe: cache result, latency, outcome
```
```text
GET /v1/contents?cursor=&limit=                            feature F4, decision D6,D4
Auth   : token optional; visibility filter; rate limit
Steps  : 1 clamp limit (<=50); decode keyset cursor (created_at,id)
       2 read replica ORDER BY created_at DESC, id DESC WHERE key < cursor LIMIT n+1
       3 filter visible + not deleted; next_cursor or null; no COUNT(*) hot path
       4 cache page if cacheable + short TTL; not cache private
Response: 200 {items[], next_cursor}; 400 bad cursor; 429; 503
Stability: keyset; cursor after deletes safe; no offset on hot lists | Budget: p95 <250 ms
```
```text
PATCH /v1/contents/{id}   +   DELETE /v1/contents/{id}     feature F5, decision D2,D5,D7
Auth   : author only (object-level check server-side; 404 not 403); rate limit
Steps  : 1 validate; 2 BEGIN; 3 SELECT ... FOR UPDATE / conditional UPDATE WHERE version=?
       4 409 on version conflict; 5 update; 6 outbox event; 7 COMMIT; 8 invalidate cache + CDN
          (versioned); async reindex/remove
Response: 200 / 204; 403/404; 409; 429; 503
Retry  : PATCH idempotent via Idempotency-Key + version; DELETE idempotent
```
```text
POST /v1/media/presign                                     feature F6, decision D9
Auth   : token; own media only; rate limit; validate declared type/size
Steps  : 1 create media row status=pending; 2 issue short-lived pre-signed PUT URL (valet key);
       3 client uploads direct to object storage; 4 POST .../complete triggers scan+process async
Response: 201 {media_id, upload_url, expires}; never proxy bytes through API
Side eff: async validate real type/size, scan, strip metadata, make variants; status ready|failed;
          cleanup orphan pending; serve via CDN; public blocked at bucket
```
Media job + async consumer pattern: claim (insert unique) → work → mark; retries + jitter → DLQ + alert; ordering not required; late work skipped.

---

## 5. REQUEST FLOWS

**Read path** (F3/F4):
```text
 Client        CDN+edge       API            Cache        ReadRepl      Primary
   |--GET /v1/contents/{id}-->|               |             |             |
   |                          |--(cacheable)->|             |             |   CDN hit returns
   |                          |--GET id------>|             |             |   C3 sync
   |                          |               |--get------->|             |   C4
   |                          |               |<--hit-------|             |   serve; p95<200ms
   |                          |               |   (on miss) |             |
   |                          |               |----read---->|             |   C6 sync
   |                          |               |<--row-------|             |   (fallback primary C5
   |                          |               |----read---->|             |    own-write; D7)
   |                          |               |<--row-------|             |   C5
   |                          |               |--set TTL--->|             |
   |<------200 (or CDN cached)|               |             |             |
```
**Write path** (F2 create + outbox):
```text
 Client         API            Primary DB                 Queue        Workers
   |--POST /v1/contents------>|                            |            |
   |   Idempotency-Key        |                            |            |
   |                          | BEGIN                      |            |
   |                          | insert content + outbox    |            |   C5+C8 one txn
   |                          | store idempotency          |            |
   |                          | COMMIT                     |            |
   |<--201--------------------|                            |            |   return before async
   |                          | (relay reads outbox)       |            |
   |                          |---enqueue event----------->|            |   C9+C10 async
   |                          |                            |---event--->|   C11
   |                          |                            |            |--media/index/notify-->
   |                          |<--mark processed/derived---|            |   C15 async idempotent
   |   (retry same key returns stored 201; no double create)|            |
```
**Critical async flow** (outbox relay; exactly-once effect, at-least-once delivery):
```text
 Worker/Poller        Primary DB(outbox)        Queue          Consumer
    |--SELECT unprocessed FOR UPDATE SKIP LOCKED-->|            |
    |--publish event id--------------------------->|            |
    |                                              |--deliver-->|
    |                                              |            |--claim unique; idempotent apply
    |--mark processed (conditional)--------------->|            |
    |   crash after publish before mark => redeliver; consumer dedups by event id
    |   poison message => attempts++ ; DLQ + alert (no silent loss)
```
**Auth flow** (sign in; sync; IdP owns credentials; D8):
```text
 Client             IdP (OIDC)          API
    |--OAuth2/OIDC login-->|             |   user proves identity to IdP
    |<--tokens-------------|             |   access + refresh
    |--Bearer access token-------------->|   C7 verify sig + claims; cache JWKS;
    |                                    |   map oidc_sub->user; 401 if invalid
    |                                    |   authorization checked server-side per object
```
**Media flow** (F6; async; D9): presign → direct upload → complete → scan/process → ready → CDN; orphan cleanup; private not CDN-cached.

---

## 6. DECISIONS

```text
D1   Architecture style
    Context : 10M-user consumer app (A1); small team (A_team); domain not fully split (unknown app)
    Options : (a) microservices now  (b) modular monolith + async workers  (c) serverless functions
    Chosen  : (b)
    Because : no per-operation split trigger in sec 2; one team/one cadence (A_team); monolith keeps
              strong consistency in one DB txn, avoids distributed tax; async workers handle slow
              work; styles default + no trigger for (a)/(c)
    Gave up : independent deploy/scale per module; need discipline; not polyglot
    Revisit if: a module needs different scale/release/team -> extract behind its interface
```
```text
D2   Primary datastore
    Context : relational data, ACID, uniqueness, read-your-writes, ~3.3 TB/yr (sec 2); N2,N8
    Options : (a) NoSQL / key-value  (b) managed PostgreSQL relational  (c) NewSQL (e.g. Spanner)
    Chosen  : (b)
    Because : needs joins/transactions/unique/foreign keys (unknown app; UGC + authz); ~1,150 req/s
              peak + ~3.3 TB replicated fits multi-zone PostgreSQL + replicas (N1); no write-shard
              trigger v1 (sec 2); SQL portable + well understood
    Gave up : shard later if write scale exceeds one node; horizontal scale harder than NoSQL
    Revisit if: table ~10^9 rows OR write saturation OR multi-region write -> shard / revisit (c)
```
```text
D3   Identifier scheme
    Context : ids created on many instances; non-enumerable; time-ordered inserts; public URLs
    Options : (a) sequential integer  (b) random UUIDv4  (c) UUIDv7 time-ordered (RFC 9562)
    Chosen  : (c)
    Because : (a) leaks counts + guessable + insert-hotspot; (b) fragments B-tree; (c) unique +
              time-ordered + node-safe; ~128-bit non-enumerable (N6); app-layer, no central id svc
    Gave up : 16 bytes vs 8; no ordering guarantee across mixed sources
    Revisit if: need DB-generated ids or shard routing prefix -> hybrid key
```
```text
D4   Read scaling / latency
    Context : reads ~1,050/s peak >> writes ~105/s peak (A5,A6); N1,N3; cache trigger
    Options : (a) bigger single DB only  (b) read replicas only  (c) cache-aside + replicas + CDN
    Chosen  : (c)
    Because : read:write ~10:1 (A5); ~90% hit cuts DB reads ~10x (A10); CDN static/media + cacheable
              GET; replicas for DB reads; cold-start + stampede handled (E9); invalidation +
              read-after-write (D7); KISS first
    Gave up : extra systems (Redis + CDN + replicas); eventual staleness; invalidation work
    Revisit if: hit rate <80% sustained OR cache flush hurts OR list shapes diverge -> read model
```
```text
D5   Async work + exactly-once effects
    Context : slow work + fan-out + third parties must not slow reads/writes; reliability N1,N2
    Options : (a) synchronous everything  (b) dual-write DB + queue  (c) transactional outbox +
              idempotent consumers + managed queue
    Chosen  : (c)
    Because : (b) loses messages on crash between writes (dual-write anti-pattern); outbox writes
              event in SAME txn (C8); at-least-once + idempotent claim + DLQ (N1,N2; sec 2); no
              network in txn; slow third parties off critical path
    Gave up : at-least-once (not exactly-once delivery); eventual consistency for derived data;
              extra relay + workers; monitor consumer lag (sec 10)
    Revisit if: ordering per entity needed -> partition by key; volume -> streaming log
```
```text
D6   Pagination
    Context : large hot lists, changing data, N3; correctness + no hot COUNT
    Options : (a) OFFSET/LIMIT  (b) keyset/cursor  (c) full scan
    Chosen  : (b)
    Because : stable under inserts/deletes; index-backed ORDER BY (created_at,id); no hot COUNT(*);
              avoids deep-offset cost; cursor after deletes safe (E5)
    Gave up : no jump-to-page-N; opaque cursor; total count optional/separate
    Revisit if: stable static small list -> offset acceptable
```
```text
D7   Consistency model
    Context : mixed needs; N8; read-heavy; most reads can be stale briefly
    Options : (a) strong everywhere  (b) eventual everywhere  (c) per-operation consistency
    Chosen  : (c)
    Because : writes + uniqueness + own-edit need strong (F2,F5; N2); reads + derived (counts,
              search, notifications) eventual <=5s (F7; N3; sec 2); read-your-writes for author on
              just-written; hide deleted at read time; outbox consumers idempotent
    Gave up : some reads briefly stale; more code paths; state staleness bound per read
    Revisit if: a read needs strong -> route to primary / stricter isolation
```
```text
D8   Authentication / authorization
    Context : 10M users; N6; standards; reduce auth risk; unknown app
    Options : (a) invent token scheme  (b) in-app auth + library  (c) managed IdP, OIDC/OAuth2
    Chosen  : (c) [never (a)] ; authorization checked in app server-side per object
    Because : OAuth2/OIDC standard (RFC 6749 + OIDC); never invent token schemes; managed reduces
              10M-user credential risk; MFA + policy + breach detection; short-lived access +
              rotating refresh; authn delegated, authorization stays ours (least privilege)
    Gave up : external dependency + cost + vendor lock + data-residency check; still own authz
    Revisit if: strict residency/offline need -> self-run OIDC provider (Keycloak etc.) [not invent]
```
```text
D9   Media / large files
    Context : images + optional uploads; N6; sec 2 media ~33 TB/yr; don't bloat DB/API
    Options : (a) in DB blob  (b) local disk  (c) object storage + pre-signed + CDN + async process
    Chosen  : (c)
    Because : object storage durable + cheap; pre-signed valet key keeps bytes off API; async
              scan/resize/strip-metadata; CDN; DB stores metadata only; versioned keys for purge;
              public blocked; private short-lived signed URLs (not CDN-cached; N6)
    Gave up : another system; eventual media-ready; orphan cleanup; CDN cost; scanning effort
    Revisit if: rare small files -> simpler; but keep object storage for scale
```
```text
D10  Hosting / deployment
    Context : small team; no platform team (A_team); need multi-zone (N1); cost (A_budget); portable
    Options : (a) self-run Kubernetes  (b) serverless containers + managed services  (c) VMs
    Chosen  : (b) neutral; map to one cloud sec 9; IaC
    Because : no K8s trigger (no multi-team/complex scheduling; sec 2 + styles); managed reduces ops
              for A_team; multi-zone; scalable; portable open protocols (Postgres/S3/queue); cost
              vs steady-load tradeoff noted; not premature infra (N9)
    Gave up : vendor managed coupling; less control; cold starts if functions chosen; verify prices
    Revisit if: steady high load + platform team -> consider (a); spiky + small -> serverless fns
```
```text
D11  Optional search
    Context : full-text search need; unknown app; keep out of primary correctness
    Options : (a) LIKE on hot table  (b) search engine fed by events/CDC (optional)
    Chosen  : (a) v1 (no trigger); (b) optional when search required
    Because : no search requirement confirmed; avoid extra system; not on critical path (sec 2)
    Gave up : weak full-text at v1; if chosen (b) extra rebuild + eventual consistency
    Revisit if: real full-text/fuzzy/faceted search -> add search index fed async (E13)
```
```text
D12  Rate limiting / abuse
    Context : public endpoints; 10M users; N6; thundering herd; cost
    Options : (a) no limits  (b) per-user/IP token bucket + shed load + WAF
    Chosen  : (b)
    Because : protect capacity + cost; 429 + Retry-After; per-user AND per-IP; shed low-priority;
              WAF; separate from correctness; no single client can exhaust (E9,E11)
    Gave up : shared-state rate limiter (Redis) cost; tuning; false positives
    Revisit if: tiered plans need per-key quotas
```
(F7 optional pieces reuse D5/D7.)

---

## 7. FAILURE MODES

**Single point of failure pass** (sync + async + people/externals; checklist §1). Composite availability bounded by serial deps; multi-zone; verify with `napkin.py chain`.
```text
Component         Copies   Zones  Failover                 Tested         SPOF? Fix / accepted risk
DNS               managed  global provider                 n/a            no
CDN + edge        managed  global provider                 n/a            no    origin still served
WAF               managed  -      provider                 n/a            no
Load balancer     managed  3      provider                 health check   no
API service       ~6       3      health checks+autoscale  kill test      no    stateless
Identity provider managed  -      provider + cached JWKS   outage test    no    cached tokens brief
Cache (Redis)     1+repl   2/3    replica promotion        failover drill no    DB absorbs miss; E9
Primary DB        3 repl   3      HA failover standby      failover drill no    RPO~0; RTO target sec
Read replicas     N        3      promote/add              -              no    fallback primary
Message queue     managed  3      provider                 n/a            no    retained; relay retry
Outbox relay      1+       2/3    run 2; leader            kill test      no    outbox durable; retry
Workers           N        3      retry + DLQ              kill test      no    DLQ; idempotent
Object storage    managed  -      provider + versioning    restore sample no    replicated
Search index      -        -      rebuild from truth       rebuild test   yes   accepted; optional
Analytics         -        -      optional                 -              yes   accepted; not critical
Notification ext  external -      queue holds work         outage test    no    DLQ; not block user
Region            1        -      restore elsewhere        not tested     yes   accepted (N1; single region)
Deploy pipeline   1        -      manual runbook           -              yes   accepted; runbook + IaC
Only engineer     1        -      runbook; second on-call  -              yes   accepted; document
```

**Failure table** (six columns; slow + wrong, not only down):
```text
 #  Component       Failure             Effect                 Detect           Mitigate
 1  Cache           node down/flush     DB load up; miss++     hit-rate alert   replica; DB; E9; shed
 2  Cache           stale data          stale read             audit; TTL       TTL; invalidate; D7
 3  Primary DB      zone loss           failover; brief        lag/failover     3 zones; HA; standby;
                                        unavailability                          retry; RPO target
 4  Primary DB      slow                latency up; pool full  DB time SLI      timeouts; pool; shed;
                                                                              replicas; cache
 5  Primary DB      wrong data (bug)    silent corruption      audit; checksums PITR restore; review;
                                                                              soft delete; backups
 6  Read replica    lag                 stale reads            lag metric       route own-writes
                                                                              primary; bound; D7
 7  Queue           slow/down           async lag              consumer lag     no-wait; retain;
                                                                              relay retry; DLQ; alert
 8  Queue           duplicate delivery  double side effect     dedup metric     idempotent claim; D5
 9  Queue           poison message      stuck consumer         retry/attempts   DLQ + alert; skip
10  Worker          crash after work    redeliver; retry       lag; attempts    idempotent; claim; retry
11  Outbox relay    down                events not sent        outbox age       durable; run 2; retry;
                                                                              no loss (txn)
12  IdP             down                no NEW logins;        auth error rate  cached tokens; existing
                                        existing ok (cached)                   sessions; outage test
13  Object storage  down                media missing          5xx rate         retry; fallback; CDN
14  CDN             down                origin load up         cache miss rate  origin capacity; bypass
15  Notification    down                notify lag             provider error   queue; DLQ; not block
16  External scan   down (media)        media stuck pending    pending age      retry; default; timeout
17  Bad deploy      regression          errors; 5xx            SLI burn         canary; auto rollback;
                                                                              expand-contract; flags
18  Abuse spike     flood               cost; saturation       rate; 429 rate   rate limits; WAF; shed; E9
```
**Residual risk:** single-region meets N1 with multi-zone but not region loss (accepted; §9 multi-region next); third-party wrong-data bounded; unknown app (A1) may add app-specific modes.

**Top edge cases** (numbered; complement failure table):
```text
 #   Edge case                                   Handling                          Test
 E1  Duplicate submit / retry of create          Idempotency-Key; store response   retry same key
 E2  Retry after timeout repeats side effect     idempotent; outbox dedup; claim   retry; assert once
 E3  Concurrent edit same item (lost update)     version check / row lock; 409     parallel update
 E4  Event out of order / twice / never          idempotent; tolerate reorder;     re-run consumer
                                                 claim; replayable; DLQ            in staging
 E5  Pagination on changing data; cursor delete  keyset; stable order; no offset   insert/delete during
 E6  Cross-user access by guessing id            object-level authz; 404 not 403;  other id; role check
                                                 no mass assignment; scoped query
 E7  Account disabled/deleted; session valid     check status; revoke; 401;        revoke test;
                                                 token expiry; permissions change  permission change
 E8  Partial write / crash mid-transaction       single txn; rollback; outbox      kill test; no partial;
                                                 only on commit; no partial        cleanup
 E9  Cache flush / cold start / thundering herd  coalesce; negative cache; jitter  flush test; spike
                                                 TTL; rate limit; staggered warm;  load test
                                                 DB headroom
 E10 Cache fill races with update; stale write   invalidate after commit; version; mutation-during-
                                                 read-through recheck; short TTL   fill race test
 E11 Launch spike / marketing / bot / scraper    rate limit; WAF; shed; cache;     spike load test;
                                                 autoscale; not block critical     bot test
 E12 Very large input; one user huge; hot key    size caps; limits; keyset; not    limits test; hot-key
                                                 one-query-all; hot-key handling   test
 E13 Schema change while old+new run; rollback   expand-contract; online index;    migration rehearsal;
                                                 backup before destructive; old    rollback drill
                                                 reads new safe
 E14 Time zone / DST / clock skew / ordering     UTC instants; zone separate; not  fixed-date tests;
                                                 trust client clock for order      ordering test
 E15 Unicode / injection / XSS / mass assignment validate; parameterized SQL;      injection test;
                                                 output encode; bind allowed only  unicode test
 E16 Orphan media / pending never completes      cleanup job; status; timeout      orphan test
 E17 Hot read key / celebrity object             cache; coalesce; local cache;     hot-key load test
 E18 Clock-skew token; replay                    token expiry; short TTL; nonce;   replay test
                                                 jti; server time
```

---

## 8. SECURITY AND ABUSE

**STRIDE + OWASP Top 10.** Trust boundaries: internet | CDN/edge | private network | data | identity | third parties. Encryption in transit + at rest; secrets in secrets manager + rotation; least privilege; no long-lived keys; audit logs (no secrets/PII); standard authn/authz; server-side object checks; rate limits; WAF; no PII in logs. Unknown app (A1) ⇒ re-run threat model with real data classes + compliance.
```text
 Threat                         Control
 Spoofing / impersonation       OAuth2+OIDC (D8); short-lived tokens; MFA; no invented scheme
 Tampering                      server-side validation; no mass assignment (E15); parameterized SQL;
                                HTTPS; signed pre-signed URLs scoped + expiring; audit
 Repudiation                    audit logs; append-only events; who-did-what
 Information disclosure         encryption; minimize PII; 404 not 403; no secrets in logs/code;
                                signed private media; no CDN cache of private (N6); access audit
 Denial of service              rate limit per user+IP (D12); WAF; shed; timeouts; sized capacity;
                                autoscale; async off critical path; no unbounded queues
 Elevation of privilege         least privilege; per-object authz; service identities; no shared admin;
                                separation of duties; token scope
 Injection (SQL/XSS/etc.)       parameterized; output encode; validate; safe templating (E15)
 Broken access control          author-only mutate; tenant/object check; revoke; no IDOR (E6,E7)
 Credential stuffing            rate limit; MFA; breach detection; no user enumeration; IdP features
 Abuse / spam / scraping        rate limits; WAF; bot detection; content checks; takedown hooks
 Supply chain                   pinned deps; SBOM; scan; signed builds; least-privilege CI
 Media attacks                  type + size; scan; strip metadata; no execute; object storage private
 Secrets exposure               secrets manager; not in code; rotate; separate account (D10, sec 9)
```
**Data handling:** minimization; retention; deletion propagation (primary+replicas+cache+search+backups expire on schedule; logs clean); PII classification; residency (§9); secure support access; audit. Verify OWASP ASVS before launch.

---

## 9. DEPLOYMENT AND CLOUD MAPPING

**Hosting:** serverless containers + managed services (D10); one region, **3 availability zones**; private network for data; **no self-run K8s v1** (no trigger); IaC. Neutral first; platform unknown → compact 3-cloud map. **Verify service names/prices/quotas/SLAs against current vendor docs; not from memory.** Region by data-residency + user latency (unknown; assumption).
```text
Component         Neutral               AWS                 Azure                  Google Cloud
API + workers     stateless containers  ECS Fargate + ALB   Container Apps         Cloud Run
Load balancer     managed L7            ALB                 App Gateway/FrontDoor  Cloud Load Balancer
CDN + edge        CDN + WAF             CloudFront + WAF    Front Door + WAF       Cloud CDN + Armor
DNS               managed               Route 53            Azure DNS              Cloud DNS
Relational DB     managed PostgreSQL    RDS/Aurora Postgres Azure DB PostgreSQL    Cloud SQL / AlloyDB
Cache             managed Redis         ElastiCache         Azure Cache for Redis  Memorystore
Queue             managed queue         SQS                 Service Bus            Pub/Sub / Cloud Tasks
Object storage    S3-compatible         S3                  Blob Storage           Cloud Storage
Identity (OIDC)   managed IdP           Cognito             Entra ID/External      Identity Platform
Search (opt.)     search engine         OpenSearch Service  Azure AI Search        Vertex AI Search
Analytics (opt.)  warehouse             Redshift/Athena     Synapse/Fabric         BigQuery
Secrets + keys    secrets mgr + KMS     Secrets Mgr + KMS   Key Vault              Secret Mgr + KMS
Observability     OpenTelemetry         CloudWatch + X-Ray  Azure Monitor + AppIns Cloud Monitoring
WAF + DDoS        edge                  WAF + Shield        WAF + DDoS Protection  Cloud Armor
IaC               Terraform/OpenTofu    CDK / CloudFormation Bicep                 Infrastructure Manager
CI/CD             pipeline              CodePipeline+Build  Azure DevOps/GH Act    Cloud Build / Deploy
```
**Network:** public only at CDN/LB; app + data private subnets; DB not internet-exposed; managed private connectivity; controlled egress; least-privilege workload identity; no long-lived keys; service-to-service auth.

**Data protection** (**3-2-1**: 3 copies, 2 kinds, 1 separate account; immutable; encrypted; keys safe; verify restore; empty *Tested* ⇒ readiness gate):
```text
Data class       Store             Backup                          Places             RPO    RTO   Tested
Users+content    managed Postgres  daily + PITR + WAL archiving +  primary,standby,   ~0     ~1h   restore
                                   weekly immutable to vault       vault other acct                  drill
Outbox/events    managed Postgres  (in DB backups; rebuilt)        as DB              ~0     ~1h   rebuild
                                   queue NOT backed up; rebuildable from DB
Media            object storage    versioning + cross-region/acct  2 + vault          ~1h    ~4h   sample
Search index     derived           rebuild from truth              -                  rebuild time  rebuild
Analytics        derived           rebuild; own retention          -                  hours  -     -
Config/infra     version control   remote + IaC                    2 remotes          0      ~2h   rebuild
Secrets          secrets manager   provider replication + backup   2 regions/acct     0      ~1h   rotate
Logs/audit       append-only       export + retain + immutable     vault              -      -     sample
```
**Recovery + drills:** instance/zone fail → failover no loss; bad migration/delete → PITR to just before + copy back; bug corruption → restore old + forward repair; ransomware/compromised acct → immutable separate-account copy; region lost → cross-region restore (single-region v1; accepted). Restore quarterly + before launch; verify counts + samples.
**Cost drivers** (verify prices; not memory; rough): DB instance + storage + IOPS + replicas; cache nodes; queue throughput; object storage GB + requests + egress; CDN egress + requests; app compute + autoscale; IdP MAU; egress/NAT; logs; backups; search; analytics. **Media likely dominates storage cost (A9, §2).** Small responses; CDN + private endpoints; lifecycle old media.
**Verify before launch:** service names; quotas; published SLAs; regional availability; residency; pricing; connection limits; composite availability vs N1; secrets/keys; restore drill.

---

## 10. OPERATIONS

```text
SLIs : request success (non-5xx); latency p95/p99 per endpoint; cache hit; DB time; replication lag;
       consumer lag; outbox age; auth failure; media-ready; saturation (CPU/mem/disk/conn/pool)
SLOs : N1 99.95% read success / month (~22 min); read p95 <200 ms; write p95 <500 ms (F3,F4,N1,N3);
       async F7 <=5 s if used; media eventual; error budget gates risky changes
Alert: page on SLO burn (fast+slow); ticket on slow; DLQ non-empty; outbox age; lag; disk; pool;
       auth spike; 429 spike; cache hit drop; readiness gates
Watch: RED per endpoint; USE per resource; no PII in logs; OpenTelemetry traces shared context
```
**Rollout / migration:** automated CI/CD; versioned IaC; dev→staging→prod; canary 5% + auto-rollback on SLI breach; blue-green; feature flags; expand-and-contract; online index; batch backfill; destructive migration = fresh backup + dry-run + second reviewer + rehearse on prod-size copy; reversible; not at peak; rollback despite schema moved forward.
**Runbook hooks:** DB failover; cache outage/flush; queue backlog/DLQ; outbox stuck; IdP outage; media backend; bad-deploy rollback; abuse takedown; backup restore; secret rotation; region incident; scaling. Runbooks + dashboards reachable.
**Observability:** logs + metrics + traces; RED/USE; SLO dashboards; audit; no PII/secrets in logs.

---

## 11. CODE SKELETON

TypeScript (no user stack; output-contract default; language-neutral ports). Modular monolith; ports/adapters; hexagonal; one module per feature; repository per module; no cross-module table reads. Decision tags `// Dn`. `...` elided. Component names match diagram. Resilience: timeouts, bounded retry+jitter one layer, idempotency, txn boundary, outbox, pooling, circuit breaker.
```text
 src/
  shared/    http, errors(RFC9457), ids(uuidv7), time, validation, logging(OTel), db pool
  modules/
    auth/      oidc adapter (C7,D8); requireAuth; authz; user repo   // NOT invent token scheme
    users/     profile service; user repo; events
    content/   create/read/list/edit/delete; content repo; cache; outbox emit   // core
    media/     presign; complete; media repo; object-storage adapter; processing hooks (D9)
    reactions/ optional F7; idempotent; eventual                                   (D5,D7)
    outbox/    relay; queue adapter; DLQ                                            (D5)
    notifications/ optional; worker; external adapter; claim                        (D5)
    search/    optional; worker; index adapter                                      (D11)
  workers/     media, notify, index, cleanup workers (consume queue; idempotent)
  api/         routes; middleware(auth, rate limit D12, validate); OpenAPI
```

```typescript
// shared/ports.ts — interfaces core depends on (testable without infra; ports & adapters)
export interface ContentStore {                                  // repository (D2)
  insert(ctx: Tx, item: NewContent): Promise<Content>;           // inside txn
  get(id: string, opts: { consistency: "primary" | "replica" }): Promise<Content | null>; // D7
  listKeyset(q: KeysetQuery): Promise<Page<Content>>;            // D6
  updateIfVersion(id: string, version: number, patch: Partial<Content>): Promise<boolean>; // E3,D7
  softDeleteIfVersion(id: string, version: number): Promise<boolean>;
}
export interface Cache {                                         // cache-aside D4; NOT source of truth
  get(k: string): Promise<string | null>;
  set(k: string, v: string, ttlSeconds: number): Promise<void>;
  del(k: string): Promise<void>;
}
export interface Queue { publish(type: string, payload: unknown, opts: { id: string }): Promise<void>; }
export interface ObjectStore { presignPut(key: string, type: string, size: number): Promise<Presigned>; }
export interface IdP { verify(token: string): Promise<Claims>; } // OIDC D8; never invent scheme
export interface Tx { /* unit-of-work */ }
```

```typescript
// modules/content/create.ts — F2, D2 strong txn, D5 outbox, D3 uuidv7, E1 idempotency, D7
export async function createContent(
  deps: Deps, auth: Auth, body: CreateContentInput, idemKey: string,
): Promise<Result<Content>> {
  validate(body);                                                 // E15; size caps; no mass assignment
  return deps.db.transaction(async (tx) => {                      // D2 single txn; no network in txn
    const prior = await deps.idem.get(tx, auth.userId, idemKey);  // E1: stored response
    if (prior) return prior;                                      // retry-safe; same key -> same result
    const id = uuidv7();                                          // D3
    const item = await deps.content.insert(tx, { id, authorId: auth.userId, ...body, version: 1 });
    await attachMedia(tx, deps, auth.userId, body.mediaIds ?? [], id); // own + ready; 409 on conflict
    await deps.outbox.emit(tx, "content.created", { id, authorId: auth.userId }); // D5 SAME txn
    const res = ok(item);
    await deps.idem.put(tx, auth.userId, idemKey, res);           // E1 in same txn
    return res;                                                   // COMMIT then 201; async AFTER commit
  });                                                             // rollback on error; 503 on timeout
}
```

```typescript
// modules/content/read.ts — F3/F4, D4 cache-aside, D6 keyset, D7, N6 no private cache
export async function readOne(deps: Deps, auth: Auth | null, id: string): Promise<Result<Content>> {
  const key = `content:${id}:v${CACHE_VERSION}`;
  const cached = await deps.cache.get(key).catch(() => null);     // cache failure != request failure
  if (cached) return ok(JSON.parse(cached));                      // C4
  const who = auth && isRecentlyWrittenBy(auth, id);
  const consistency = who ? "primary" : "replica";                // D7 read-after-write
  const item = await deps.content.get(id, { consistency });       // timeout < caller; retry read once
  if (!item || item.deletedAt || !canSee(auth, item)) return notFound();        // E6/E7 404 not 403
  await deps.cache.set(key, JSON.stringify(item), 60).catch(() => {});          // short TTL; not private
  return ok(item);
}

export async function listKeyset(
  deps: Deps, auth: Auth | null, q: ListQuery,
): Promise<Page<Content>> {
  const limit = clamp(q.limit ?? 20, 1, 50);                      // E12
  const cursor = decodeCursor(q.cursor);                          // E5; 400 on bad cursor
  const rows = await deps.content.listKeyset({                    // C6; ORDER BY created_at DESC, id DESC
    cursor, limit: limit + 1, visibleTo: auth?.userId ?? null,    // filter; not deleted
  });
  const page = rows.slice(0, limit);
  const nextCursor = rows.length > limit ? encodeCursor(page[page.length - 1]) : null; // no COUNT
  return { items: page, nextCursor };
}
```

```typescript
// modules/outbox/relay.ts — D5 at-least-once; idempotent consumer; DLQ; no dual-write
export async function relayOutbox(deps: Deps): Promise<void> {
  for (;;) {
    const sql = "SELECT * FROM outbox WHERE processed_at IS NULL ORDER BY id "
      + "LIMIT 100 FOR UPDATE SKIP LOCKED";                       // C9
    const batch = await deps.db.query(sql);
    for (const ev of batch) {
      try {
        await deps.queue.publish(ev.event_type, ev.payload, { id: String(ev.id) }); // C10 event id
        const mark = "UPDATE outbox SET processed_at=now() WHERE id=$1 AND processed_at IS NULL";
        await deps.db.query(mark, [ev.id]);                       // conditional; crash=>redeliver; dedup
      } catch { /* retry later; no silent loss */ }
    }
    if (batch.length === 0) await sleep(jitter(250));             // backoff; not busy-spin
  }
}

export async function consume(deps: Deps, ev: Event): Promise<void> {           // C11; E4; E2
  await deps.db.transaction(async (tx) => {                       // claim pattern
    const claimed = await deps.claim.tryClaim(tx, ev.id);         // unique; no double effect
    if (!claimed) return;                                         // already processed
    await applyIdempotently(tx, ev);                              // ... domain work; tolerate reorder
    // on repeated failure: attempts++; DLQ + alert (no silent drop)
  });
}
```
```typescript
// resilience — every remote call: timeout < caller; retry idempotent only; backoff+jitter+cap; one
// layer; circuit breaker; bulkhead; fallback. No network inside a DB transaction. No dual-write.
```

**Schema** (expand-and-contract; parameterized; versioned migrations in repo; run by pipeline):
```sql
CREATE TABLE content_items (
  id            UUID PRIMARY KEY,                 -- D3 UUIDv7 app-generated
  author_id     UUID NOT NULL REFERENCES users(id),
  type          TEXT NOT NULL,
  body          TEXT,
  visibility    TEXT NOT NULL DEFAULT 'public',
  status        TEXT NOT NULL DEFAULT 'active',
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  deleted_at    TIMESTAMPTZ,                      -- soft delete only if needed; else hard + purge
  version       INT NOT NULL DEFAULT 1            -- optimistic concurrency E3
);
CREATE INDEX idx_content_author_keyset ON content_items (author_id, created_at DESC, id DESC)
  WHERE deleted_at IS NULL;                       -- D6 keyset; F4
CREATE INDEX idx_content_recent_keyset ON content_items (created_at DESC, id DESC)
  WHERE deleted_at IS NULL;                       -- D6; F4 recent global
-- outbox: id BIGSERIAL PK; processed_at NULL; partial index WHERE processed_at IS NULL (D5)
-- idempotency_keys: key PK; user_id; request_hash; response; expires_at; purge job (E1)
-- online index; batch backfill; not table-rewriting at peak; rehearse; backup first E13
```

---

## 12. EVOLUTION

**At 10x** (~100M users; ~10M DAU; ~10,000 reads/s + ~1,000 writes/s peak):
```text
 - reads      : raise cache capacity + hit rate; more read replicas; CDN; consider read model/CQRS
                (trigger D4/D11; read/write shape diverges); cache layered (local + shared)
 - writes     : PostgreSQL vertical + tuning first; then shard by high-cardinality key (e.g. author/
                tenant id) with routing; app-layer; consider NewSQL if multi-region (revisit D2)
                trigger ~10^9-row table OR write saturation; re-check outbox throughput (D5)
 - storage    : partition/archive old data; tiered object storage; lifecycle; separate analytics
 - async      : outbox -> streaming log for ordering/replay; more workers; backpressure; per-key order
 - reliability: multi-region (read replicas then active-active) if N1 rises or latency demands;
                cell-based blast-radius isolation if scale/team grows
 - team       : extract a bounded-context module to a service when team/scale trigger fires (D1);
                platform team + managed K8s if self-run needed
 - app        : revisit assumed A1 features; F7 realtime/fanout -> news-feed reference (hybrid
                fanout; rebuildable feed cache; filter at read) IF confirmed; search (D11); etc.
```
**Revisit triggers:** D1 module needs own team/scale; D2 ~10^9 rows or write saturation; D4 hit<80% or shapes diverge; D5 ordering/replay; D8 residency; D9 files rare; D10 steady load + platform team; D11 real search; D12 tiered quotas; region if N1 up.
**Closest reference design:** `references/designs/news-feed.md`. **Differences:** v1 baseline assumes **no** explicit follow graph and **no** fan-out to per-user feed lists (F7 optional); lists are keyset-paginated reads of `content_items` + cache + filter; no ranking; no realtime; no celebrity/hot-account special-casing at v1 (cache coalescing E17). **If actually a social feed**, adopt reference **hybrid fanout + rebuildable feed + read-time filter** (my outbox + workers + cache already provide mechanics).

**Questions for owner** (assumptions used; change re-scales §1-4; **at most three**, defaults stated; full design delivered):
1. What does the app do / 3-5 real core features? *Default:* **A1** generic consumer UGC + reads.
2. Target platform/cloud? *Default:* **neutral + AWS/Azure/GCP map** (§9); none assumed.
3. Any realtime, payments, regulated data, or stricter consistency/SLO than N1-N8? *Default:* **none; F7 optional; N1 99.95%; per-operation consistency.**
*(Also informable: team size, budget, existing stack, platform, confirmed scale, residency.)*

---

## Appendix: scale-tier sanity and verification
- Numbers are **assumptions with arithmetic** (§1-2); verify with real telemetry + load tests. No fake precision.
- Per-instance capacity **A11 TO LOAD TEST**; DB sizing verify.
- **Vendor prices/quotas/SLAs/service names NOT from memory**; verify against current vendor docs.
- Unknown app **A1** marked; re-map §4 + re-check §7 edge cases when known.
- **SPOF pass** done (§7); checklist applied; requirements map to elements + elements to requirements.
- **Self-check:** saved linted copy `/tmp/opencode/design.md`; `python3 scripts/lint_output.py` → **exit 0** (full version in file).
