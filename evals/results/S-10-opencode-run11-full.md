# AppCore backend: architecture for 10M users

Mode: greenfield. Depth: standard. Scale tier: large (about 10^7 users or more).
Platform: not named; neutral design first, compact AWS / Azure / Google Cloud mapping in section 9.
All numbers are assumptions with shown arithmetic unless marked (given); verify vendor facts.
The app domain is not specified; a canonical consumer app archetype is assumed and labeled (A0).
Nothing here is a measured fact about your system; it is a starting design to falsify with real numbers.

SUMMARY
- Read-heavy consumer app at large scale: one stateless modular monolith (Twelve-Factor) behind a CDN
  and load balancer, a sharded multi-zone relational database with read replicas, cache-aside cache,
  object storage for media, and an async event pipeline (transactional outbox -> stream -> workers)
  for notifications, search indexing, counters, and media processing. No microservices without a
  trigger (D1).
- The two decisions that matter most: datastore and consistency model (D2, D8), and eventing vs
  synchronous fan-out (D5). Everything else follows from the arithmetic in section 2.
- Survives: instance loss, zone loss, cache loss, worker crashes, duplicate/out-of-order messages,
  database failover; a region loss is an accepted residual risk at v1 (D13, section 7).

Follows: C4 model, ADR/MADR decision records, arc42 section order, Twelve-Factor App, REST over
HTTPS with RFC 9110 semantics and RFC 9457 errors, OpenAPI contract, OAuth 2.0 / OpenID Connect
(RFC 6749) with per-object authorization, OWASP Top 10 / ASVS, STRIDE, idempotency keys, Idempotent
Consumer, Transactional Outbox, Cache-Aside, CQRS read models (feed/search/counters rebuilt from
source), Queue-Based Load Leveling, Circuit Breaker / Bulkhead / Timeout + bounded retry, keyset
pagination, expand-and-contract migrations, Semantic Versioning, OpenTelemetry, SLI/SLO + error
budgets, 3-2-1 backups with immutable offsite copy, modular monolith with ports and adapters.

## 1. REQUIREMENTS AND NFRS

```text
 ID  Type    Requirement                                              Target or measure
 A0  scope   app domain unspecified; assume canonical consumer app    see "Assumed archetype"
 F1  func    sign up, log in, log out, session; password reset        p95 < 300 ms; MFA optional
 F2  func    read and update own profile; read public profile         p95 < 200 ms; read-your-writes
 F3  func    create / read / update / delete own content item   p95 write < 500 ms; read < 200 ms
             list own items and items by author; keyset pagination    eventually-consistent caches
 F4  func    attach images to content; upload, process, serve         upload direct to store; async
                                                                       processing; CDN delivery
 F5  func    in-app notifications for relevant events                 eventually consistent; <= 60 s
 F6  func    keyword search over visible content                 eventually consistent; <=60 s lag
```

Assumed archetype (A0): "AppCore", a read-heavy consumer web + mobile app. Users own and share
content items; content can carry images. Not a payments app, not a chat app, not hard real-time.
Names like "content item" / "post" are placeholders; swap in your real entities. Features F4-F6 are
included but each can be cut without changing the core shape (section 12).

```text
 ID  Type    Non-functional requirement                               Target or measure
 N1  avail   core reads stay up                                  99.95% per month (about 22 min)
 N2  avail   acknowledged writes are not lost                    RPO <= 5 min; RPO 0 for commits
 N3  perf    read latency                                             p95 < 200 ms; p99 < 500 ms
 N4  perf    write latency (own content)                              p95 < 500 ms; p99 < 1 s
 N5  scale   10,000,000 registered users (given); multi-zone          no single point of failure
 N6  secur   encryption in transit + at rest; secrets managed         TLS 1.2+; least privilege
 N7  secur   authn + authz on every object; rate limits; abuse controls
 N8  durab   backups 3-2-1 + immutable offsite; tested restore        RPO/RTO in section 9
 N9  oper    observability: rate, errors, duration, saturation        OpenTelemetry; SLOs in sec 10
 N10  data    honor deletion; retention; data residency ready     purge across stores in sec 9
 N11  compat  backward-compatible API; expand-and-contract schema /v1; versioned contracts
```

Constraints: team size unknown (assume a small-to-mid team without a large platform group -> prefer
managed services and few moving parts); budget unknown (cost drivers in section 9, no prices);
compliance unknown (design encrypts + can residency-partition); platform unknown (neutral + mapping);
stack unknown for code skeleton (TypeScript chosen per output contract).

Non-goals (v1): payments / billing; real-time chat; hard real-time presence; video transcoding at
scale; ML ranking; multi-region active-active; on-prem; per-tenant isolation model (revisit D13).

Assumptions (labeled; replace with measured values; arithmetic in section 2):
```text
 ID   Assumption
 A1   10,000,000 registered users (given). MAU ~= 8,000,000; DAU ~= 3,000,000 (30%).
 A2   per active user per day: ~= 40 read requests, ~= 1 write. Read:write ~= 40:1 before cache.
 A3   peak factor 3x average for traffic (spikes higher; see E-edge cases + rate limits).
 A4   sizes: content item ~= 1 KB; user row ~= 1 KB; profile ~= 1 KB; event ~= 1 KB. Payload caps.
 A5   retention: content kept 5 years unless user deletes; sessions short; logs 30-90 days; backups
      retained per policy in section 9. Honor deletion (N10).
 A6   media: ~= 5% of active users upload 1 image/day, avg ~= 500 KB; serve resized variants + CDN;
      originals kept; object storage counts separate from DB.
 A7   replication factor 3; multi-zone in one region; read replicas; single region at v1 (D13).
 A8   cache-aside hit rate ~= 90% for hot reads; cached entries small; cold-start refills from DB.
 A9   per-instance safe read capacity ~= 500 reads/s (load-test to confirm); headroom 30%; 3 zones.
 A10  API instance is stateless; any instance serves any request; sessions + data in shared stores.
 A11  a write to own resource is read-your-writes; public reads may be slightly stale (cache TTL).
 A12  no hard real-time; notifications and search have seconds-scale freshness, not sub-second.
 A13  outbound events are at-least-once; consumers are idempotent; ordering only per entity key.
 A14  no payments / no money movement in scope (removes saga + ledger requirements; see section 12).
```

## 2. NAPKIN MATH

Inputs from section 1 (A1-A9). Day ~= 86,400 s. Numbers rounded; show arithmetic; "this forces...".

```text
 reads   : A1 x DAU-part x A2                                       (inputs)
         DAU reads/day = 3,000,000 x 40 = 120,000,000 reads/day
         avg reads/s   = 120,000,000 / 86,400 = about 1,389 reads/s
         peak reads/s  = about 1,389 x 3 (A3)   = about 4,200 reads/s
         -> this forces a cache + read replicas; one DB node is not a safe sole read path (N1, N3)

 writes  : DAU writes/day = 3,000,000 x 1 = 3,000,000 writes/day
         avg writes/s  = 3,000,000 / 86,400 = about 35 writes/s
         peak writes/s = about 35 x 3 (A3)      = about 105 writes/s
         -> writes are light at v1; a single sharded leader + replicas has ample headroom; the real
            write amplification is async fan-out (notifications, search, counters), not user writes

 DB reads after cache (A8, N3):
         peak 4,200/s; ~= 90% hot reads cached -> DB reads/s ~= 4,200 x 0.10 = about 420/s + misses
         cache avg latency = 0.9 x 1 ms + 0.1 x 20 ms = 2.9 ms (cache-aside, D3)
         -> this forces cache-aside (D3) in front of DB; DB sees ~= 1/10 of read load

 concurrency (Little's Law, concurrent = rate x time in system):
         ~= 4,200/s x ~= 0.05 s read ~= ~= 210 in flight + write path ~= +20
 -> size connection pools per instance; total pool < DB max connections; need a pooler (sec 9)

 API fleet (A9, A10; peak reads + writes ~= 4,300/s):
         servers = ceil(4,300 / (500 x (1 - 0.30))) + 1 spare = about 13 -> round up across 3 zones
         -> about 15 stateless instances (5 per zone); autoscale on CPU + p99 + queue depth (sec 10)

 storage (A4, A5, A7; content only, DB not object store):
         writes/day 3,000,000 x 1 KB = ~= 3 GB/day -> ~= 1.1 TB/yr raw
 5 yr retention -> ~= 5.5 TB raw; indexes + overhead ~= x1.5 -> ~= 8 TB; x3 replicas -> ~=24 TB
         users + profiles: 10,000,000 x ~= 2 KB -> ~= 20 GB
         -> too big for one comfortable node; shard + partition by key (D10); object store for media

 media (A6; object storage, not DB):
         3,000,000 x 0.05 = ~= 150,000 uploads/day x 500 KB = ~= 75 GB/day -> ~= 27 TB/yr raw
         + derived variants ~= x2 -> ~= 54 TB/yr; CDN offloads egress; lifecycle to cheaper tiers
         -> object storage with CDN (D4); not a database concern; orphan cleanup job

 egress (N3; reads ~= 4,200/s x ~= 1 KB + pagination; media via CDN, not origin):
         API egress ~= ~= 4.2 MB/s + headroom; media egress served by CDN -> origin bandwidth low
         -> bandwidth is not a design driver; keep responses small; CDN for media + cached public

 availability (N1; multi-zone; independent-failure assumption; single region accepted D13):
         target 99.95%/month -> budget ~= 21.6 min/month
 estimate chain ~= 99.99 (DNS) x 99.999 x2 (LB) x 99.99 (app multi-zone) x 99.995 (DB multi-AZ)
         ~= 99.97% -> meets 99.95% with ~= 10.8 min/month headroom; weakest = app/DB; see SPOF table
         -> cache + workers are NOT on the hard serial path: cache miss falls back to DB; async
            workers degrade features (notifications/search lag), not core reads (section 7)
```

Cache sizing: hot set (most-read content + hot profiles + session-free auth caches) ~= tens of GB;
cluster sized for working set + headroom; cold start refills from DB (stampede protection, section 7).

## 3. ARCHITECTURE

C4 container view. Neutral (no vendor names); cloud mapping in section 9. Two diagrams then a
communication map. Numbered arrows match communication IDs (C-ids) and sequence diagrams in section 5.

Context (level 1):
```text
 ┌──────────────┐        sync HTTPS        ┌──────────────────────────┐
 │ Web / mobile │ ───────────────────────▶ │                          │
 │ end users    │                          │      AppCore backend     │
 └──────────────┘                          │   (this system; see      │
                                           │    container view below) │
 ┌──────────────┐        sync HTTPS        │                          │
 │ Ops / admin  │ ───────────────────────▶ │                          │
 │ staff        │                          └──────┬─────────────┬─────┘
 └──────────────┘                                 │ async event │ valet key / sync
                                                  │ (C11,C16)   │ (C8-C10)
                                                  ▼             ▼
                                        ┌──────────────────┐ ┌──────────────────┐
                                        │ Email / SMS      │ │ Object storage   │
                                        │ provider         │ │ (media)          │
                                        └──────────────────┘ └──────────────────┘
```

Container (level 2). Style: modular monolith + async event-driven edges + CQRS-lite read models
(D1). Compute is stateless (A10); data lives in shared stores. Cache/workers are not hard serial
points. Box names match section 11 modules.
```text
┌────────────────────────────────────────────────────────────────────────────────────────────┐
│ Client (web/mobile) · Ops console                                                          │
│ sync HTTPS (C1,C2,C3,C9)                                                                   │
└────────────────────────────────────────────────────────────────────────────────────────────┘
┌────────────────────────────────────────────────────────────────────────────────────────────┐
│ Edge: DNS · CDN · WAF · TLS · rate limit                                                   │
│ multi-zone; no-store private (C1,C3,C4)                                                    │
└────────────────────────────────────────────────────────────────────────────────────────────┘
┌────────────────────────────────────────────────────────────────────────────────────────────┐
│ L7 Load balancer                                                                           │
│ multi-zone; health checks; sync HTTPS (C4)                                                 │
└────────────────────────────────────────────────────────────────────────────────────────────┘
┌────────────────────────────────────────────────────────────────────────────────────────────┐
│ API: stateless modular monolith (A10)                                                      │
│ N instances, 3 zones, autoscaled                                                           │
└────────────────────────────────────────────────────────────────────────────────────────────┘
┌────────────────────────────────────────────────────────────────────────────────────────────┐
│ modules: auth · users · content · media · social · notifications · search · outbox · admin │
└────────────────────────────────────────────────────────────────────────────────────────────┘
┌────────────────────────────────────────────────────────────────────────────────────────────┐
│ Primary DB (sharded, multi-AZ, PITR) D2                                                    │
│ sync write (C5); shard key user_id (D10)                                                   │
└────────────────────────────────────────────────────────────────────────────────────────────┘
┌────────────────────────────────────────────────────────────────────────────────────────────┐
│ Read replicas (multi-AZ)                                                                   │
│ sync read (C6); lag; own writes to leader                                                  │
└────────────────────────────────────────────────────────────────────────────────────────────┘
┌────────────────────────────────────────────────────────────────────────────────────────────┐
│ Cache (clustered; fail-open) D3                                                            │
│ cache-aside (C7); not source of truth                                                      │
└────────────────────────────────────────────────────────────────────────────────────────────┘
┌────────────────────────────────────────────────────────────────────────────────────────────┐
│ Event stream (ordered/key; DLQ; retained) D5                                               │
│ async outbox (C11) -> workers (C12)                                                        │
└────────────────────────────────────────────────────────────────────────────────────────────┘
┌────────────────────────────────────────────────────────────────────────────────────────────┐
│ Search index (event-fed; rebuildable) D9                                                   │
│ fed (C15); queried (C18)                                                                   │
└────────────────────────────────────────────────────────────────────────────────────────────┘
┌────────────────────────────────────────────────────────────────────────────────────────────┐
│ Object storage (media; versioned) D4                                                       │
│ presigned (C8,C9); events (C10); variants (C17)                                            │
└────────────────────────────────────────────────────────────────────────────────────────────┘
┌────────────────────────────────────────────────────────────────────────────────────────────┐
│ Notification store + Email/SMS provider F5                                                 │
│ async (C16)                                                                                │
└────────────────────────────────────────────────────────────────────────────────────────────┘
┌────────────────────────────────────────────────────────────────────────────────────────────┐
│ Background workers (idempotent)                                                            │
│ notifications · media · counters · feeder · sweepers                                       │
└────────────────────────────────────────────────────────────────────────────────────────────┘
```

Communication map (one row per edge in the diagrams; every arrow is a row; every row an arrow).
Style sync = caller waits; async = queued/event. Timeout shorter than caller's. Retries only on
idempotent calls, backoff + jitter, capped, at one layer. Cross-process calls never inside a DB tx.
```text
 #   From -> To                 Style  Proto    Timeout  Retry        Idempotent by     On failure
 C1  Client -> Edge/CDN         sync   HTTPS    10 s     client 1x    n/a               show error
 C2  Client -> API              sync   HTTPS JS 10 s     1x idem      Idempotency-Key   503 + Retry
 C3  CDN -> API                 sync   HTTPS    3 s      none         GET safe          serve stale/
 bypass cache
 C4 Edge -> API (LB) sync HTTPS 10 s none per C2 503; fail open
 C5 API -> Primary DB (write) sync SQL pool 2 s none tx + unique + 503; no retry
                                                                      idempotency       on write
 C6 API -> Read replica sync SQL pool 2 s 1x (reads) n/a; stale-read fallback leader
 C7 API -> Cache sync - 50 ms 1x n/a fail open to DB
 C8  API -> Object storage      sync   HTTPS    5 s      1x           presigned key     retry signed
 C9  Client -> Object storage   async  HTTPS    -        provider     object key        then commit
 C10 Object storage -> stream   async  -        -        relay        object key        retry; DLQ
 C11 API -> stream (outbox)     async  -        -        relay        event id          retry; DLQ
 C12 stream -> workers          async  -        -        3x backoff   event id + claim  DLQ + alert
 C13 workers -> DB              sync   SQL pool 2 s      1x (idem)    claim key + tx    retry; DLQ
 C14 workers -> Cache           async  -        50 ms    1x           invalidate key    best-effort;
 TTL backstop
 C15 workers -> Search index    async  HTTPS    5 s      3x backoff   doc version       rebuildable
 C16 workers -> Notif + provider async HTTPS 5 s 3x backoff provider key + DLQ; suppress;
                                                                      claim in DB       alert
 C17 workers -> Object storage async HTTPS 5 s 1x object key retry; cleanup
 C18 API -> Search index sync HTTPS 1 s none GET degrade empty
 C19 API -> Identity provider   sync   HTTPS/JWKS 3 s    1x           token subject     cache keys;
                                                                                         503 auth
```

Sequence numbering (1-9) in the container diagram points at C-ids; section 5 shows message order.

## 4. DATA MODEL AND API

Model from access patterns first, then store (not the reverse). Relational core (PostgreSQL-style
semantics; sharded + multi-AZ; read replicas; PITR; expand-and-contract migrations; D2, D10). One
owner per datum; caches/indexes are projections with a staleness bound; no module reads another's
tables. Parameterized queries only; no N+1; keyset pagination; reads-that-decide-a-write inside the
same transaction with a lock or conditional update; no network calls inside a transaction; outbox
for "write + notify"; honor deletion (N10). IDs: time-ordered UUIDv7 (RFC 9562), not sequential
public ids (D6). Money not in scope (A14). Instants in UTC; zone kept separately; no locale floats.

Core entities + keys + indexes + access patterns + consistency:
```text
 users
 keys       id PK (uuidv7); email UNIQUE; status; created_at; updated_at; deleted_at (soft) + purge
 indexes    email UNIQUE; (status); partial on deleted_at IS NULL
 access     point read by id; lookup by email at login; own-record reads/writes
 consist    strongly consistent; read-your-writes for own; password_hash never returned

 profiles
 keys       user_id PK FK->users; display_name; bio; avatar_media_id; updated_at
 indexes    PK; trigram/gin on display_name for search feeder (not auth path)
 access     point read by user_id; update own (optimistic version); public read cached
 consist    read-your-writes own; public cached (TTL); eventually-consistent search

 sessions / tokens  (or delegate to identity provider D7)
 keys       id PK; user_id; token_hash (never store raw); expires_at; created_at; revoked_at
 indexes    token_hash UNIQUE; (user_id); expires_at for sweeper
 access     point read by token_hash per request; revoke; sweep expired
 consist    strongly consistent; short TTL; permission rechecked on sensitive actions

 content
 keys       id PK (uuidv7); author_id FK->users; title; body; visibility; version; created_at;
            updated_at; deleted_at (soft) + purge; status
 indexes    (author_id, created_at DESC, id DESC) keyset own list; (visibility, created_at DESC)
            public list; partial deleted_at IS NULL; full-text / feeder for F6; NO huge text index
            on write path
 access     point read by id (cache-aside, public cached; private no-store); keyset lists by author;
            create/update/delete own in tx; optimistic version on update; soft-delete then purge
 consist    strongly consistent write + read-your-writes own; public reads may be slightly stale
            (cache TTL + invalidation on write); search/counters eventually consistent

 content_media
 keys       content_id FK; media_id FK; position; PK(content_id, media_id)
 indexes    PK; (media_id) reverse for cleanup
 access     attach/detach in same tx as content change; read with content; no network in tx
 consist    transactional with content

 media
 keys       id PK; owner_id FK; storage_key; content_type; bytes; width; height; checksum; status
            (pending -> ready | rejected); variants(json); created_at
 indexes    PK; (owner_id); (status, created_at) for orphan sweeper; storage_key UNIQUE
 access     create pending + presigned PUT; commit -> ready; serve CDN + signed URL; private check
 consist    eventually consistent for processing; own metadata read-your-writes; cleanup orphans

 notifications
 keys       id PK; user_id; type; payload; actor_id; read_at; created_at; dedup_key UNIQUE
 indexes    (user_id, created_at DESC) keyset; (user_id, read_at); dedup_key UNIQUE
 access     write by worker (idempotent claim); list own keyset; mark read; sweep old
 consist    eventually consistent; at-least-once producer + idempotent consumer -> effectively-once

 outbox
 keys       id PK (monotonic); aggregate; type; payload; created_at; published_at
 indexes    partial on published_at IS NULL (unpublished); ordered by id per aggregate
 access     inserted in same tx as change; relay claims + marks; rebuildable
 consist    transactional with change; at-least-once delivery; idempotent consumer

 idempotency_keys
 keys       key + user_id + endpoint PK; request_hash; response; status; created_at (TTL sweep)
 indexes    PK; expires sweeper
 access     lookup + store response in same tx as the action; retry returns stored response
 consist    strongly consistent within the action tx

 search index / feed / counters (read models; NOT source of truth; D9)
 keys       per-entity doc id + version; rebuildable from source; event-fed
 consist    eventually consistent; rebuild on loss; never sole copy
```

Consistency summary (per operation, not per system): strong for auth/account/content-own +
transactional invariants (uniqueness, version, idempotency, own reads); eventually consistent for
public cached reads, notifications, search, counters, media processing. Chosen in D8.

API: REST + JSON over HTTPS; versioned `/v1`; OpenAPI contract; RFC 9110 semantics; RFC 9457 problem
details; cursor (keyset) pagination; `Idempotency-Key` on all mutating endpoints; optimistic
`version`/`If-Match`; 429 + `Retry-After`; 401 vs 403; never reveal other users' data (404 not 403
for cross-user); no mass assignment (bind allowed fields); strict input validation; bounded bodies.
Cache headers: public cacheable GETs `public, max-age` + ETag; private/auth `no-store`. No secrets
in URLs. Long-running work: 202 + status resource (async).

Feature sheets (most important; system-blueprint). Remaining features listed after.

Feature F1: Accounts & authentication
```text
 Actors     : end user; ops (disable/unblock)
 Rules      : email unique; password policy; verify email before sensitive actions; sessions short;
              refresh rotation + reuse detection; per-IP + per-account rate limits; no enumeration;
              per-object authorization always rechecked server-side; MFA optional; N7, D7
 Data       : users, profiles, sessions/tokens (+ hashed), outbox; audit_log
 States : invited -> active -> disabled -> deleted(soft->purged); session active -> revoked/expired
 Endpoints  : POST /v1/auth/signup (Idempotency-Key) -> 201; POST /v1/auth/login -> 200 {tokens};
              POST /v1/auth/logout; POST /v1/auth/refresh; POST /v1/auth/password-reset/request;
              POST /v1/auth/password-reset/confirm; GET /v1/me; PATCH /v1/me (version)
 Events     : user.created, user.updated, user.deleted (via outbox) -> search/notifications/cleanup
 Jobs       : expired-session sweeper; purge soft-deleted + PII; refresh-reuse alert
 Edge cases : E4 duplicate signup email; E5 reset token replay; E6 removed member token still valid;
              E7 clock skew; E8 account merge/delete with references
 Tests      : login throttling; no user enumeration; reset replay; revocation; cross-user 404
```

Feature F3: Content item (most important)
```text
 Actors     : author (CRUD own); reader (read public); ops (moderate); N/A other users cannot write
 Rules : own-only writes; visibility public/private; optimistic version; soft-delete then purge;
              keyset pagination; profanity/abuse hooks async; size caps; no mass assignment; F3
 Data       : content, content_media, media, outbox; cache key content:{id}; index for F6
 States     : draft -> published -> edited -> deleted(soft->purged); media pending->ready|rejected
 Endpoints : POST /v1/content (Idempotency-Key) -> 201; GET /v1/content/{id}; PATCH /v1/content/{id}
              (If-Match version) -> 200|409; DELETE /v1/content/{id} (version) -> 204;
              GET /v1/content?author=&cursor=&limit=; GET /v1/me/content?cursor=&limit=
 Events     : content.created, content.updated, content.deleted, content.published (via outbox)
 Jobs       : cache invalidate; search reindex; counter update; notification fan-out; orphan purge;
              retention purge
 Edge cases : E1 retry-after-timeout double submit; E2 concurrent edit lost update; E3 cache refill
              race; E9 hot key/celebrity; E10 pagination with changing data; E11 oversized payload;
              E12 delete vs concurrent read
 Tests      : idempotent retry; concurrent edit one wins; own-only write; stale cache; keyset edges
```

Endpoint card: POST /v1/content  (feature F3; decisions D5, D8; transaction boundary shown)
```text
 Auth       : access token; author = token subject (never client-supplied); rate limited
 Input      : header Idempotency-Key (required); body {title, body, visibility, media_ids?}; caps;
              validated + sanitized; unknown fields rejected (no mass assignment)
 Limits     : per-user rate + per-IP; 429 + Retry-After; body size cap
 Steps      : 1 validate + authorize                -> 400 / 401 / 403 / 429
              2 check idempotency key in tx; hit -> return stored response
              3 BEGIN (isolation: read committed; short tx; no network in tx)
              4 insert content (id uuidv7, version=1, status); insert content_media rows;
                 attach owned ready media only    -> 404 media / 403 not owner
              5 insert outbox event content.created (same tx)
              6 store idempotency key + response (same tx); 7 COMMIT
              8 after commit: invalidate cache (async, C14); workers consume (C12)
 Response   : 201 {id, version, created_at, ...}; safe to retry with same key
 Side effects after commit only, via outbox: cache invalidate; search; notifications; counters
 Errors     : 400 invalid; 401; 403; 404; 409 version/unique; 413 too large; 429; 503 on DB timeout
 Retry safe : yes, by Idempotency-Key (kept TTL); retry without key may create duplicate -> use key
 Budget     : p95 < 500 ms; DB time < 100 ms; tx < 50 ms
 Observe    : content_id, author_id, outcome; metric content_create{outcome}; trace span per step;
              log fields exclude PII/secrets
```

Endpoint card: GET /v1/content/{id}  (feature F3; decisions D3, D8)
```text
 Auth       : public item: no token needed but rate-limited; private item: token + ownership recheck
 Steps      : 1 validate id (uuidv7)              -> 400
              2 authorize (public OR owner OR allowed) else 404 (not 403; no info leak)
              3 cache-aside read public key        -> hit return; miss read DB; negative-cache 404;
                 private + authorized reads bypass shared cache (no-store); stale-while-revalidate
              4 strip non-public fields; return version + updated_at
 Response   : 200 + ETag + cache headers; 304 on If-None-Match; 404 unknown/deleted/cross-user
 Retry safe : yes (idempotent read); timeouts; 1x retry on transient 5xx with backoff
 Budget     : p95 < 200 ms; cache hit ~= 1 ms; DB fallback ~= 20 ms; negative cache protects misses
 Observe    : cache hit/miss; p95; outcome; no PII in logs
```

Other features (name + endpoints; full sheets on request):
```text
 F2 profiles      GET /v1/users/{id}/profile; PATCH /v1/me/profile (version); avatar via F4
 F4 media POST /v1/media/presign -> {url,key}; PUT direct to store; POST /v1/media/{id}/commit;
 GET /v1/media/{id} (signed CDN URL); DELETE /v1/media/{id}; worker processes variants
 F5 notifications GET /v1/notifications (keyset); POST /v1/notifications/{id}/read;
                  GET /v1/notifications/unread-count (cached); preferences in profile
 F6 search        GET /v1/search?q=&cursor=&limit= (eventually consistent; degrades; rate-limited;
                  visibility filtered; never source of truth; rebuildable)
 admin/ops        (N7) disable user; moderate content; view audit; rate-limit; takedown; DLQ replay;
                  GDPR-style deletion + retention controls; least-privilege separate role
```

Background job / event handler card (pattern; one example; others in section 5):
```text
 Handler: notification fan-out (consumes content.created / content.updated)   feature F5; D5, D12
 Trigger    : stream message; any worker; partition by recipient/key
 Steps      : 1 parse + verify schema; ignore unknown types (forward-compatible)
              2 claim: insert dedup_key UNIQUE in notifications; skip on conflict (idempotent)
              3 resolve recipients + preferences; skip self; cap fan-out; batch
              4 write in-app notification; enqueue provider email/SMS with provider key
              5 mark done; on 5xx/timeout retry with backoff+jitter; on 4xx no retry
 Retries    : 3 + backoff + jitter; then dead-letter queue + alert; poison message quarantine
 Ordering   : not required across users; per-recipient order not guaranteed; idempotent
 Concurrency: any number of workers; correctness from unique claim + event id
 Late work  : stale events skipped if superseded (version check); no duplicate send
```

## 5. REQUEST FLOWS

Main read path (GET /v1/content/{id}); numbers match communication map. Sync arrows `->`, async `~`.
```text
 Client            Edge/CDN        API          Cache          Primary DB      Replica
   │─1 GET id ───────▶│             │             │                │               │
   │                  │─2 (miss) ─3 GET──────────▶│                │               │
   │                  │             │──4 get ────▶│                │               │
   │                  │             │◀─ hit ──────│                │               │
   │                  │             │──5 on miss read ──────────────────────────▶│
   │                  │             │◀────────────────────────────────────────────│
   │                  │             │──6 set ────▶│                │               │
   │◀─7 200 + ETag ───│◀────────────│             │                │               │
   │  (private: skip cache; recheck authz; no-store)                              │
```
1 client request; 2 CDN cache miss (public); 3 edge->API; 4 cache-aside check; 5 replica read on
miss; 6 cache fill (TTL + stale-while-revalidate; negative cache 404; stampede protection); 7
response. Public cached at CDN + cache; private always no-store + authz recheck (sec 8).

Main write path (POST /v1/content); transaction boundary; outbox; async fan-out. Sync `->`, async `~`.
```text
 Client            API            Primary DB        outbox        stream       workers
   │─1 POST ────────▶│              │                 │              │            │
   │  Idempotency-Key│              │                 │              │            │
   │                 │──2 validate+authz               │              │            │
   │                 │──3 check idem key (in tx)        │              │            │
   │                 │──4 BEGIN; insert content + media + outbox + idem; COMMIT─▶│ │
   │                 │                                 (single atomic tx; no network in tx)
   │◀─5 201 ─────────│              │                 │              │            │
   │                 │              │                 │──6 relay ~publish~──────▶│
   │                 │              │                 │  (C11; event id; at-least-once; DLQ)
   │                 │              │                 │              │──7 ~async~─▶│
   │                 │              │                 │              │   cache invalidate (C14)
   │                 │              │                 │              │   search upsert (C15)
   │                 │              │                 │              │   counters update
   │                 │              │                 │              │   notify fan-out (F5,C16)
   │                 │              │                 │              │   (idempotent; retries; DLQ)
   │ (duplicate retry with same key -> step 3 returns stored response; no second effect)        │
```
1 validated+authorized; 3 idempotency inside tx; 4 atomic write (content + media + outbox + idem
key); 5 ack AFTER commit; 6 outbox relay publishes (not dual-write); 7 consumers idempotent; side
effects only after commit. Retry-safe. Consistency: read-your-writes own; public eventually fresh.

Async media flow (F4); presigned valet; async processing. Sync `->`, async `~`.
```text
 Client           API           Object store      stream        media worker     CDN
   │─1 POST presign ▶│             │                │               │              │
   │◀─2 {url,key} ───│             │                │               │              │
   │─3 PUT bytes ~────────────────▶│                │               │              │
   │                 │             │──4 object-created ~───────────▶│              │
   │─5 POST commit ─▶│─6 mark ready (tx)           │               │              │
   │                 │             │                │◀─────7 read original ───────│
   │                 │             │◀───────────────8 write variants ~───────────│
   │                 │             │                │               │─9 update DB │
   │                 │             │                │               │ (status+var)│
   │◀─10 GET signed CDN URL ───────│                │               │────────────▶│
```
App never proxies bytes; client uploads direct; processing async; orphan cleanup if commit never
comes; serve via CDN + signed URL; private media no-store; scan/validate type+size (sec 8).

Async notification flow (F5); event -> worker -> provider. Sync `->`, async `~`.
```text
 (content event from outbox) ~ stream ~ notification worker ~ in-app store (unique claim)
                                              │ ~ retry + provider key ~ Email/SMS provider
                                              │ on failure -> dead-letter + alert; suppress bounces
 client polls GET /v1/notifications or receives push (SSE/WebSocket if later; reconnect replays)
```

## 6. DECISIONS

Six-field blocks; Because cites requirement/assumption IDs or numbers; Gave up names real cost.
```text
D1  Architecture style: modular monolith + async events + read models; not microservices
    Context   : N1,N5,N11; team size unknown; domain still changing; one app core; no trigger (A14)
    Options   : (a) modular monolith, one deploy, internal module boundaries  (b) microservices
    Chosen    : (a)
    Because   : triggers for (b) absent: no many-teams, no independent scale/runtime per module
                (section 2 load is handled by stateless scaling + data sharding, not service split);
                operational simplicity wins at N1; A10 stateless; async edges give decoupling (D5)
    Gave up   : cannot scale one module independently; shared codebase discipline; single deploy
    Revisit if: a module needs different runtime/scaling AND a separate team owns it -> extract it;
                or operational load outgrows one repo -> split along F-boundaries (section 12)

D2  Primary datastore: sharded multi-zone relational DB + read replicas; not a single NoSQL store
    Context   : N1,N2,N3,N4,N8; transactional invariants (uniqueness, version, own-only, outbox);
                ~= 24 TB replicated at 5 yr (section 2); access patterns known (section 4)
    Options   : (a) single sharded relational DB + replicas  (b) single managed NoSQL/document
                (c) polyglot per module
    Chosen    : (a)
    Because   : need transactions + unique constraints + read-your-writes + outbox-in-same-tx
                (D5); strong consistency for money-free core still needed for correctness (D8);
                ~= 420 DB reads/s + ~= 105 writes/s peak fits a sharded relational cluster (sec 2);
                24 TB -> shard + partition (D10); open Postgres-style semantics -> low lock-in
    Gave up   : operational complexity of sharding; cross-shard transactions hard (design around it:
                shard by user; co-locate); not a single writer node
    Revisit if: single-shard hot key saturates -> re-shard key; need global distribution/latency ->
 regional reads or distributed SQL (section 12); transactions across shards -> remodel

D3  Cache-aside cache + CDN; cache is not source of truth; fail open
    Context   : reads >> writes (A2, section 2: ~= 4,200/s peak); N3; public vs private (N7, sec 8)
    Options   : (a) no cache  (b) cache-aside app cache + CDN for public/media  (c) read-through
    Chosen    : (b)
    Because   : A8 ~= 90% hot-read hit; cache avg ~= 2.9 ms vs ~= 20 ms DB; cuts DB reads to ~= 1/10
                (section 2); public GETs + media offloaded to CDN; failure falls back to DB (C7)
    Gave up   : invalidation complexity; staleness; cold-start stampede (mitigate; section 7);
                private data never shared-cached (no-store) + authz recheck (sec 8)
    Revisit if: hit rate < 80% sustained -> re-evaluate TTL/size; private-data leakage -> tighten

D4  Object storage for media + presigned upload + CDN; async processing; not DB blobs
    Context   : F4; ~= 27 TB/yr raw media (A6, section 2); N3,N7,N8; large file transfer; valet key
    Options   : (a) store blobs in DB  (b) object storage + presigned + CDN + async processing
    Chosen    : (b)
    Because   : keeps DB small + fast (section 2 DB ~= 24 TB not media); app doesn't proxy bytes
                (C9); object-created event -> worker variants (C10,C17); CDN offloads egress; orphan
                cleanup + versioning + lifecycle (sec 9); private served via signed URL (sec 8)
    Gave up   : two stores to back up + consistency between row + file (pending->ready + sweeper);
                eventual processing (not instant variants)
    Revisit if: tiny rare files only -> DB column; need strong row+file atomicity -> reconsider

D5  Eventing: transactional outbox -> event stream -> idempotent workers; no dual writes
    Context   : F5,F6; write + notify reliably (C11-C16); async fan-out; N1,N2; A13
    Options   : (a) synchronous side effects in request  (b) transactional outbox + stream +
                idempotent consumers  (c) plain queue without outbox
    Chosen    : (b)
    Because   : avoids dual-write inconsistency; core write stays fast + safe (N4); async decouples
                notifications/search/counters/media from request (queue-based load leveling);
                at-least-once + idempotent = effectively-once (A13); search/counters rebuildable;
 single outbox-in-same-tx (D2). (a) would couple core to slow deps; (c) can lose event
    Gave up   : eventual consistency for derived data; operational stream + DLQ; ordering per key
                only; consumers must be idempotent
    Revisit if: a feature needs synchronous effect -> keep it in tx or accept 2PC carefully;
                ordering across keys needed -> partition key design

D6  IDs: time-ordered UUIDv7 (RFC 9562); not sequential public; no central bottleneck
    Context   : N5 scale; IDs created on many shards (D10); not guessable for private (N7); index
    Options   : (a) DB auto-increment  (b) UUIDv4 random  (c) time-ordered UUIDv7 / ULID
    Chosen    : (c)
    Because   : no central ID bottleneck at ~= 105 writes/s + sharding; sequential public ids let
                outsiders count/enumerate (N7); time-ordered keeps B-tree inserts friendly vs random
                UUIDv4; k-sortable; (a) breaks under sharding. (b) fragments index + enumerable-ish
    Gave up   : 16-byte ids; not human-friendly; not strictly sequential
    Revisit if: internal-only never-exposed single DB -> (a) simpler; strict ordering needs -> seq

D7  AuthN/AuthZ: OAuth2/OIDC + own session; hashed tokens; per-object authz; least privilege
    Context   : N6,N7; F1; 10M users; cross-user object access; secrets; mass assignment; sec 8
    Options   : (a) home-grown token scheme  (b) standard OAuth 2.0 / OIDC + per-object authz checks
                + session revocation
    Chosen    : (b)
 Because : never invent token schemes (standards); per-object authz server-side always rechecked
                (N7); hashed token storage; short TTL + refresh rotation + reuse detection; 404 not
                403 cross-user; MFA optional; secrets in secrets manager; no secrets in code/logs
    Gave up   : dependency on identity provider or runs own IdP; complexity; revocation latency
                (short TTL + revocation list + recheck sensitive actions)
    Revisit if: need enterprise SSO/SCIM -> federate OIDC; high revocation needs -> shorter TTL

D8  Consistency per operation; not one model for the whole system
    Context   : N1,N2,N3,N4,F1,F3,F5,F6; distributed store; caches + read models (D3,D9)
    Options   : (a) strong everywhere  (b) eventual everywhere  (c) per-operation choice
    Chosen    : (c)
    Because   : strong for auth, account, own content, uniqueness, version, idempotency, own reads
                (N2,N4 correctness; section 4); eventual for public cached reads, notifications,
                search, counters, media processing (A11,A12,F5,F6; section 2) -> meets N3,N1; avoids
                global serializability cost
    Gave up   : must reason per operation; staleness windows must be stated; read-your-writes routed
                to leader for own; cross-shard strong reads avoided by shard key
    Revisit if: an operation needs strict read-your-writes across nodes -> route to leader / add
                fence; or product needs stronger guarantee for F6 -> synchronous index (cost)

D9  Search + counters + notifications as event-fed read models (CQRS-lite); rebuildable; not truth
    Context   : F5,F6; read/write shape divergence; N3; eventual ok (A12); source = DB + stream
    Options   : (a) query primary for search + counts  (b) separate event-fed read model/index
    Chosen    : (b)
    Because   : keeps primary read path fast (N3); search + counters don't slow writes (N4);
                eventually consistent acceptable (A12); rebuildable from source + stream; fed by
                outbox (D5); F6 can degrade (C18) without breaking core (N1)
    Gave up   : extra stores; eventual lag; rebuild cost; consistency must be tolerated by UX
    Revisit if: search needs real-time -> synchronous update; counters need exact -> strong counter

D10  Sharding + partitioning: shard by key; co-locate; no central bottleneck
    Context   : N5; ~= 24 TB replicated (sec 2); write ~= 105/s peak but storage large; hot keys
 Options : (a) vertical scale one node (b) read replicas only (c) horizontal shard + partition
    Chosen    : (c) after (a)+(b) for reads; shard key = user_id; partition by time for events
    Because   : storage + total throughput exceeds one node (section 2); read replicas alone don't
                split writes/storage; shard by high-cardinality key spreads load; co-locate content
                with author to avoid cross-shard tx; cheaper fixes tried first (D2); hot key handled
                separately (E9, sec 7); IDs not central (D6)
    Gave up   : cross-shard queries/joins hard; re-sharding cost; rebalancing; operational burden
    Revisit if: hot shard saturates -> re-key/salting; cross-shard needs -> remodel; smaller -> drop

D11  Rate limiting + abuse + load shedding; per-user; circuit breakers; bulkheads
    Context   : N7; 10M users; untrusted users; spikes; hot keys; third-party limits; sec 8
    Options   : (a) no limits  (b) per-user + per-IP token bucket + WAF + shedding + breakers
    Chosen    : (b)
    Because   : protect capacity + fairness + cost; 429 + Retry-After; shed low-priority first;
                breaker isolates slow deps (C-edges); abuse limits on auth/write/search/upload;
                WAF at edge; cache negative lookups; no unbounded queues
    Gave up   : false positives; shared-IP (NAT) fairness care; limit tuning; state store for counts
    Revisit if: legit users hit limits -> tune; need distributed accurate -> shared counter store

D12  Notifications + side effects async + idempotent; separate store; provider-keyed; DLQ
    Context   : F5; not core-critical (N1); slow/flaky third party (email/SMS); fan-out; sec 7
    Options   : (a) synchronous notify in request  (b) async worker + unique claim + provider key +
                DLQ + preferences + suppression
    Chosen    : (b)
    Because   : don't couple core write to slow third party (N4); at-least-once -> no duplicate send
                (unique claim + provider key; section 4 job card); retries + backoff; suppress
                bounces; preferences; lag acceptable (A12); via outbox (D5)
    Gave up   : eventual delivery; operational worker + DLQ; ordering not guaranteed
    Revisit if: real-time in-app push needed -> add SSE/WebSocket + pub/sub fan-out (reconnect)

D13  Multi-zone single region v1; accepted single-region residual; DR restore for region
    Context   : N1 99.95%; N2; N8; cost; section 2 chain ~= 99.97%; section 7 SPOF
    Options   : (a) single zone  (b) multi-zone single region  (c) multi-region active-active
    Chosen    : (b)
    Because   : multi-zone removes zone SPOF; meets N1 (section 2); region-loss not required at v1;
 3-2-1 + cross-region immutable backup + restore drill gives RTO without active-active
                cost/complexity; (c) adds consistency + routing cost without trigger
    Gave up   : single-region latency for far users; region-loss outage risk (accepted R1, sec 7);
                DR is restore-based not hot standby at v1
    Revisit if: N1 > 99.99 OR region-level survival required OR latency SLO for global users ->
                multi-region reads then active-active with explicit RPO/RTO + conflict handling
```

## 7. FAILURE MODES

Single point of failure (SPOF) pass: walk every user + background path to data and back; each
component checked down + slow + wrong + overloaded. No unaccepted SPOF; every "yes" fixed or
written down. Redundancy never exercised does not count; name the test. (design-review-checklist.)
```text
 Component        Copies   Zones  Failover               Tested              SPOF?  Fix or accepted
 DNS              managed  global provider               n/a                 no     -
 CDN              managed  global provider               n/a                 no     -
 WAF / edge       managed  multi  provider               n/a                 no     -
 Load balancer    2+       3      provider health        failover drill      no     -
 API instances    ~=15     3      health checks; zones   kill-test + zone    no     stateless (A10)
                                                         kill                rebuild
 Primary DB       3 repl   3      multi-AZ promotion;    failover drill      no     RPO<=5m;RTO<=1h
                                  PITR
 Read replicas    per zone 3      drop replica; route    lag alert; promote  no     reads fall back
                                  leader                                             to leader
 Cache            cluster  3      replica promotion;     failover drill      no     fail open to DB;
 fail open cold-start drill stampede guard
 Event stream     managed  3      provider HA; retained  replay test; DLQ    no     outbox replay;
                                  log; replay                                       rebuild read
 Background worker scaled 3      re-claim; retry; DLQ   kill + replay       no     idempotent; no
 workers                                                                            loss
 Search index     rebuild  -      rebuild from source    rebuild drill       no     degrade F6 (C18)
 Notif store      with DB  3      with DB failover       with DB drill       no     retry; suppress
 Object storage   versioned multi provider durability;   restore drill       no     pending sweeper;
 +repl 3+region replication cross-region copy
 Identity prov.   managed  multi  provider HA            n/a                 no*    session in DB;
                                                                            accepted recheck cache;
                                                                            short TTL
 Email/SMS        external -      n/a; queue holds work  outage test         yes    async; delay OK;
 provider                                                                    accepted (F5 not core)
 Secrets store    managed  multi  provider HA            rotation test       no*    keys in vault;
                                                                            accepted deploy blocks
 Deploy pipeline - - manual fallback no yes accepted; runbook
 On-call / owner people - bus factor no yes accepted; runbook
 Region 1 - restore elsewhere restore drill yes accepted R1 (D13);
                                                                            cross-region backup;
                                                                            no active-active v1
```
Residual risk (R1): a region-wide outage stops the service at v1 (D13); core meets N1 multi-zone;
DR is tested restore, not hot standby. Also accepted: F5/F6 lag under failure; email/SMS provider
outage delays notifications (not core); IdP outage blocks new logins but cached sessions + recheck
window mitigate. Availability estimate ~= 99.97% vs N1 99.95% assuming independent failures.

Failure table (component; down + slow + wrong + overloaded; detect; mitigate). One row per comp.
```text
 #  Component       Failure                 Effect                 Detect           Mitigate
 1  CDN/edge        slow/down; bad cache    latency; stale; miss   edge metrics;    bypass; no-store
                                                                    TTL audit       private; origin
 2 Load balancer down; wrong routing 503; uneven load health; LB logs multi-zone; probes
 3  API instance    crash; slow (GC/leak);  p99 up; errors        liveness+ready;  restart; zone
                    wrong deploy                                   RED metrics      spread; canary;
                                                                                    rollback
 4  Primary DB      down; slow; corrupt;    503; lag; bad data     DB metrics;      failover; PITR;
 disk full; hot shard replication sharding; capacity
                                                                   lag; audit       alerts; backups
 5  Read replica    lag; down; stale        stale reads; 503      lag alert        route leader;
                                                                                    drop; fallback
 6  Cache           down; stale; stampede;  DB load up; stale;     hit rate;        fail open; TTL;
                    poison                  memory                 latency; keys    negative cache;
 single-flight;flush
 7  Event stream    down; slow; dup; reorder lag; dup; order       consumer lag;    outbox replay;
                                                                   DLQ depth        DLQ; idempotent;
                                                                                    per-key order
 8  Worker          crash; poison; dup;     stalled jobs; lag;    job age; DLQ;    re-claim; retry;
                    slow third party        dup effects            retry count     backoff; DLQ;
 idempotent; breaker
 9  Object storage  down; slow; corrupt;    upload fail; serve     error rate;      retry; pending
                    orphan                  fail; dangling         checksum;        sweep; cleanup;
                                                                   orphan scan      versioning; CDN
 10 Search index down; slow; stale; F6 down/empty; lag query error; degrade F6; rebuild;
                    rebuild                                         lag            fallback; cap
 11 Notif provider  down; slow; bounce;     no notif; dup; spam    provider;        retry; suppress;
                    spam complaint                                 DLQ; bounce      cap; monitor
 12 Identity down; slow; key rotate; login fail; token auth error; cache JWKS; short
 provider           bad token                                       latency        TTL; session DB;
                                                                                    recheck
 13 Secrets store down; rotate badly can't decrypt; deploy fail; alert key backup; rotate
 safe; block deploy
 14 Network/NAT/DNS cutoff; TLS expiry partial outage; 5xx synthetics; multi-zone; renew;
                                                                   cert alerts      retries+jitter;
                                                                                    timeouts
 15 External third down; slow; wrong data; feature degrade; error; schema breaker; fallback;
 party (email etc.) rate-limited            lag                    change alert     timeout; DLQ
```

Edge cases (E-ids; correct component, unusual input/timing/state; complement failure table). Top
listed; rest tracked. Numbered; handled; test.
```text
 #   Edge case                                        Handling                         Test
 E1 Retry after timeout double-submits create/edit Idempotency-Key + unique; tx retry same key
 E2 Two concurrent edits same content (lost update) optimistic version; 409 concurrent edit
 E3 Cache refill races with update; stale cached invalidate on write + TTL + invalidate race
     read after write                                 stale-while-revalidate + own
                                                     reads routed to leader; D8
 E4 Duplicate signup / email race email UNIQUE; 409 parallel signup
 E5  Password-reset token replay / expiry             single-use hashed token; TTL;    replay test
                                                     revoke on use
 E6 Removed/disabled member token still valid short TTL + revocation + revoke + recheck
                                                     recheck sensitive; perm on read
 E7  Clock skew; token expiry ordering                UTC; server time; margin;        skew test
                                                     don't trust client time
 E8 Account delete with dangling references soft-delete + purge; FK; delete + purge
                                                     anonymize/retain per policy;     test
                                                     remove from search/cache/notif
 E9  Hot key / celebrity; viral content; thundering   negative cache; single-flight;   hot-key test
     herd after cache flush                           request coalescing; local cache; stampede test
                                                     rate limit; shard hot key
 E10 Pagination while data changes; cursor after      keyset cursor on (created,id);   keyset edge
     delete                                           stable; no offset at scale       test
 E11 Oversized / malformed payload; Unicode; inject strict validation; size caps; fuzz; injection
     (incl. SQL/HTML/log); wrong type behind ext      param queries; sanitize output;  test
                                                     file sniffing; reject
E12 Delete vs concurrent read/edit; orphan media     tx; version; 404 after delete;   race test
                                                     orphan sweeper; tombstone
 E13 Duplicate / out-of-order / never events          idempotent consumer; version;    reorder/dup
                                                     claim; at-least-once -> effect-  test
                                                     ively-once; reconcile; replay
 E14 Message/event schema change; old consumer reads  additive changes; versioned;     forward/back
     new field                                        ignore unknown; defaults         compat test
 E15 Partial write after crash; outbox not published  atomic tx; outbox relay;         kill test
     or processed                                     retry; reconcile; no dual write
 E16 Rate-limit / spike / launch / marketing burst    token bucket; shedding; 429;     spike test
                                                     queue leveling; autoscale;       retry-after
                                                     cache warm
 E17 Bad migration; locks big table; rollback after   expand-contract; online index;   rehearse on
 schema moved backup first; restore point; staging; canary
                                                     2nd reviewer; backward compat
 E18 Secret rotation while running; cert expiry       vault; overlap; no downtime      rotation test
                                                     rotation; renew; alerts
 E19 Data residency / deletion request across stores  region-partition; purge all      deletion test
     (primary, replica, cache, search, backups, logs) stores; backup expiry policy;    across stores
                                                     audit; keep no PII in logs
 E20 Scheduled job runs twice / overlaps itself leader election / lock; claim; double-run test
                                                     idempotent; no overlap flag
```

## 8. SECURITY AND ABUSE

Threat model STRIDE + OWASP Top 10 + ASVS; trust boundaries: client untrusted; edge; API; data;
third parties; admin; async consumers (messages untrusted but schema-checked; signed if external).
Encryption in transit (TLS 1.2+; re-encrypt internally) + at rest; secrets in secrets manager +
rotation; no secrets in code/images/logs/URLs; least privilege per service identity; no long-lived
keys; audit logging; input validation; output encoding; safe defaults; defense in depth.
```text
 Threat (STRIDE+)                 Control (tied to boundary)
 Spoofing / weak auth             standard OAuth2/OIDC; strong passwords; MFA optional; no enum;
                                  rate-limit auth; hashed tokens; session revocation; D7
 Session theft / replay           short TTL; refresh rotation + reuse detection; secure/httpOnly
                                  cookies or token store; no token in URL; recheck
 Tampering / mass assignment bind allowed fields; server-owned fields; version; signed payloads;
                                  no client-set role/owner; D8
 Cross-user access (IDOR)         per-object authz server-side always; 404 not 403; no sequential
                                  public ids (D6); no data in URLs; test cross-user
 Privilege escalation             RBAC + own-only; recheck sensitive; least privilege; admin sep;
                                  perm change effective immediately; no confused deputy
 Injection (SQL/HTML/log/cmd)     parameterized; no string SQL; output encode; sanitize; allowlists;
                                  no PII/secrets in logs; no shell with user input
 SSRF / unsafe URL fetch if any outbound fetch: allowlist; block private ranges; no redirect
                                  to internal; timeout (n/a core; media URLs validated)
 Sensitive data exposure          minimize; no PII in logs/URLs; encryption; no-store for private;
                                  private media signed URLs; no-store CDN for private; tokenization
 CSRF                             SameSite; CSRF token for cookie auth; origin check; SOP/CORS
 DoS / abuse / spam               WAF; per-user + per-IP rate limits; 429; shedding; payload caps;
                                  auth throttling; upload limits + scan; no unbounded work; D11
 Cache poisoning no private in shared cache; key includes auth scope; no-store; Vary;
                                  negative cache safe
 Webhook / event forgery          verify signature; event id dedup; store before ack; async; DLQ
 Dependency confusion / supply    pinned deps; SBOM; signed artifacts; scanning; least-privilege CI;
 chain                            protected pipeline; no secrets in repo
 Admin / support misuse separate role; audit; break-glass logged; read-only default; no PII
                                  dumps; dual control for destructive
 Data residency / deletion        region-aware; honor erasure across stores + backups policy; N10;
                                  retention; access audit; minimize
 Repudiation                      audit log (who/what/when); append-only; no PII/secrets; retain
 Message/event injection          schema validate; ignore unknown; no eval; trusted producer ids;
                                  idempotent; consumer sandbox
```

Abuse limits (examples; tune): auth attempts; signup; writes; search; upload; presigned issuance;
notification triggers; per-user + per-IP + per-asset. Input rules: size caps; type sniffing;
scan user files; strip location metadata; Unicode-safe; keyset pagination bounds; no open redirect.
Privacy: no secrets/PII in logs; deletion + retention; access control on admin; least data; N6,N7.

## 9. DEPLOYMENT AND CLOUD MAPPING

Hosting model: stateless containers on a managed platform (serverless containers or managed
Kubernetes; pick by team maturity), multi-zone, autoscaled; managed data services; no self-run
database/cache/queue/search at this scale unless a hard requirement; infrastructure as code; CI/CD
with canary + rollback. Neutral design first; platform not named -> compact mapping; verify against
vendor docs; service names change; no prices from memory. One region, 3 zones at v1; cross-region
backup; DR restore; optional second region later (D13). Container registry; secrets; workload
identity; no static keys.

Scaling behavior: API horizontally scaled stateless; DB scaled read replicas + sharding (D10); cache
cluster scaled; stream partitions scaled; workers scaled by lag; object storage unbounded; CDN
offload. Autoscale on CPU + p99 + saturation + queue depth with headroom; protect DB connection
pool (pooler; total < max; C-connections). See section 2 + section 10.

Network + identity: public edge only; app + data in private network; least-privilege per-service
identity; no public data stores; TLS; WAF; DDoS; egress controls; private connectivity to data;
secrets vault; audit. DNS + cert renewal; renew before expiry. 

Cloud mapping (neutral component -> provider service; verify names/limits; self-run alternative).
```text
 Component          AWS                    Azure                     Google Cloud
 Edge CDN+WAF       CloudFront + WAF+Shield Front Door + WAF         Cloud CDN + Cloud Armor
 DNS                Route 53               Azure DNS                 Cloud DNS
 L7 load balancer   ALB                    Application Gateway/      Cloud Load Balancing
                                           Front Door                (global/regional)
 TLS + WAF          WAF, Shield            WAF (Front Door)          Cloud Armor
 Stateless API      ECS/EKS Fargate OR     Container Apps OR AKS     Cloud Run OR GKE
                    App Runner; OR Lambda  App Service               Autopilot
 Primary DB         Aurora PostgreSQL /    Azure Database for        Cloud SQL / AlloyDB /
                    RDS; OR sharded;       PostgreSQL Flexible;      Spanner (verify); sharded;
                    self-run Postgres      Cosmos; self-run          self-run Postgres
 Sharding/partition Partitioning; Citus;   sharding; partitioning    partitioning; Spanner; shard
 Read replicas      Aurora replicas; RDS   read replicas; ORM read   read replicas; AlloyDB
 Cache              ElastiCache/Valkey;    Azure Cache for Redis/    Memorystore; OR self-run
                    MemoryDB(verify)       Azure Managed Redis       Redis/Valkey
 Object storage     S3                     Blob Storage              Cloud Storage
 Media processing   Lambda + S3 events;    Functions + Event Grid;   Cloud Run functions +
                    Elemental (video)      Media Services            transcoding; verify
 CDN for media      CloudFront             Front Door/Azure CDN      Cloud CDN
 Event stream       Kinesis; MSK(verify);  Event Hubs; Service Bus;  Pub/Sub; Managed Kafka
                    SQS + SNS; EventBridge Service Bus topics        (verify); OR self-run Kafka
 Queue/workers      SQS + Lambda/workers   Service Bus + Functions/  Pub/Sub + Cloud Run
                                           AKS                       functions
 Search             OpenSearch(verify);    Azure AI Search;          Vertex AI Search (verify);
                    self-run               self-run                  self-run OpenSearch
 Notifications      SNS + SQS + SES;       Service Bus +             Pub/Sub + workers; email/
                    pinpoint/3p            Communication Services    SMS provider
 Identity (OIDC)    Cognito; OR own IdP;   Entra ID / Entra          Identity Platform; OR own
                    Keycloak               External ID; Keycloak     IdP; Keycloak
 Secrets + keys     Secrets Manager + KMS  Key Vault                 Secret Manager + Cloud KMS
 Observability      CloudWatch + X-Ray +   Azure Monitor +           Cloud Monitoring + Logging +
                    OpenTelemetry          App Insights + OTel       Trace + OTel
 CI/CD + IaC        CodePipeline/CodeBuild Azure DevOps + Bicep/ARM  Cloud Build/Deploy +
                    + CDK/Terraform        + Terraform               Infrastructure Manager/Tofu
 Container registry ECR                    ACR                       Artifact Registry
 Self-run alt.      Postgres, Valkey,      Postgres, Valkey, Kafka,  Postgres, Valkey, Kafka,
                    Kafka, MinIO,          MinIO, OpenSearch,        MinIO, OpenSearch, Keycloak
                    OpenSearch, Keycloak   Keycloak                  (all self-run; more ops)
```
Notes: verify each service exists + current name + limits + pricing + regional availability; portable
open protocols (Postgres, S3-compatible, Kafka API, OIDC, OTel) lower exit cost. Some names need
verification per provider comparison pages. Self-run offered where a managed service may not fit.

Zones/region: 1 region, 3 zones; app + DB + cache across zones; LB multi-zone; no single-zone SPOF;
replicas across zones; cross-region immutable backup; optional DR region.

Data protection (3-2-1: 3 copies, 2 kinds, 1 separate account + immutable; verify; restore drills;
honor deletion N10). RPO/RTO per class; "Tested" empty -> readiness gate before launch.
```text
 Data class       Store             Backup                   Places               RPO    RTO  Tested
 Users+profiles sharded DB continuous log + PITR; primary, standby, 5 min 1 h restore
                                    daily + weekly snap;     cross-region                      drill
                                    immutable vault          immutable vault;
                                                             sep account
 Content sharded DB PITR + snapshots + primary, standby, 5 min 1 h restore
                                    immutable vault          cross-region                      drill
                                                             vault
 Outbox/events    DB + stream       DB backup; stream        DB + stream +        5 min  4 h  replay
                                    retained log; replay     cross-region                      test
 Notifications DB with DB backups; with DB; cross- 5 min 1 h with DB
                                    rebuild from events;     region                           drill
                                    dedup keys
 Media (originals object storage    versioning + cross-      3 zones + cross-     1 h    4 h  sample
 + variants) region replication; region; immutable restore
                                    immutable; lifecycle     vault; sep account
 Search/feed/     read model        rebuild from source +    rebuildable; snap    0*   4 h  rebuild
 counters                           stream; snapshot if                                       drill
                                    slow
 Sessions/cache   cache/session     not backed up; rebuild   rebuild              0*   min  rebuild
 Config + IaC     version control   remote + IaC; 2 remotes  2 remotes + vault    0     2 h  rebuild
 Secrets + keys   secrets manager   provider replication +   2 regions + backup   0     1 h  rotate;
                                    backup; key deletion                                  key safe
                                    protected
 Audit/logs       log store         retained; immutable      cross-region         0     4 h  verify
 append-only; archive archive; sep retention
                                                             account
```
* Rebuildable / not durable source; durable copies are the source of truth above. Backups encrypted;
keys stored where they survive losing main account; retention per policy; deletion honored across
primary, replicas, cache, search, backups policy, logs. Restore drill at least quarterly + before
launch; verify counts + sample; time vs RTO; record runbook. Schema version backed up. 

Cost drivers (no prices; verify + cost-engineer; not a cost estimate): compute (instances + autoscale
+ workers + idle); managed DB (size + replicas + sharding + IOPS + backup + cross-region); cache
nodes + memory; stream partitions/throughput + retention; object storage (GB-month + requests +
retrieval + cross-region + versioning); CDN egress + requests + invalidations; search nodes + GB +
queries; data transfer egress + cross-AZ + NAT; secrets + KMS ops; observability volume; DR second
region; support; idle headroom. Levers: cache + CDN; compress; small responses; right-size; tiered
retention; lifecycle cold storage; spot for workers (with safe draining); reserved/savings; kill
unused; keyset not offset; async not synchronous. 

Verify before launch: provider current service names + limits + SLA + region availability + quotas;
pricing with calculator; composite availability vs N1; secrets + KMS; IAM least privilege; encryption;
backups + restore drill; DNS + TLS; WAF + DDoS; data residency; deletion; logs no PII; capacity
load test; connection pool < DB max; disaster recovery test. 

## 10. OPERATIONS

SLI/SLO + error budgets; observability; rollout; migration; runbooks; cost note. Telemetry
OpenTelemetry (traces + metrics + logs, shared context); no PII/secrets in logs.
```text
 SLIs (measured at edge + app + DB)
  core read success rate (non-5xx); core read p95/p99; write success; write p95/p99; cache hit;
  DB latency + saturation + replication lag + connections; queue lag + DLQ depth; consumer lag;
  notification delivery; search freshness + error; upload success + processing time; auth error rate
 SLOs (align N1-N4; verify + tune)
  N1 core reads 99.95%/month (~=21.6 min); writes 99.9%; N3 read p95<200ms p99<500ms; N4 write
  p95<500ms p99<1s; notifications/search lag <=60s target not SLO-core; media processing async
 Alerts (symptoms tied to SLO; page vs ticket; error-budget burn)
  page on 2% monthly error budget in 1 h + fast burn; ticket slow burn; DB failover + lag + conn
  saturation + disk; cache hit drop + stampede; queue/DLQ growth + consumer stuck; 5xx + timeouts;
  auth spike + rate-limit surge (abuse); disk + storage; cert + DNS + dependency down; no data in
  logs; on-call can reach dashboards; alert on SPOF recovery untested
 Watch
  RED per endpoint + module; USE per resource; outbox unpublished; idempotency replays; version
  conflicts; soft-delete purge; orphan media; log volume; cost trends
 Rollout / release
  automated CI; gradual canary (small %) + auto-rollback on SLI breach; blue-green; feature flags;
  separate migration deploys from code; no deploy at peak without review; rollback runbook
 Migration / schema
  versioned files in repo; run by pipeline never by hand; expand-and-contract; online/non-blocking
  index; backfill in batches + pauses; avoid table-rewrite at peak; fresh backup + restore point +
  dry-run on copy + 2nd reviewer for destructive; backward-compat old+new; rehearse on staging
  copy; rollback plan; sequence in section 9
 Runbook hooks
  instance restart; zone loss; DB failover + PITR restore; replica lag; cache flush + stampede;
  stream replay + DLQ drain; poison message; worker stuck; object orphan cleanup; notification
  DLQ; identity/JWKS rotate; secret rotate; cert renew; rate-limit surge; abuse takedown; deletion
  request; region DR restore; incident comms + postmortem
 Cost note
  watch cost trends in section 9 drivers; budget alerts; unit cost per active user; not a SLO-core
```

## 11. CODE SKELETON

TypeScript (chosen; user stack unknown). Modular monolith; ports & adapters; module per feature;
domain code has no vendor imports; adapters at edge. No boilerplate; "..." marks omissions. Tags
reference section 6 decisions. Resilience: per-call timeout shorter than caller; bounded retry +
jitter only on idempotent; circuit breaker + bulkhead; idempotency; tx boundary; no network in tx;
no secrets in code; structured logs; trace span per endpoint; RFC 9457 errors.

Module layout:
```text
 src/
   shared/        ids (uuidv7) · errors · result · time · logging · telemetry · config(env, secrets)
   http/          server · router /v1 · middleware(authn, authz, rate-limit, idem, validation,
                  error->RFC9457, request-id, timeout) · pagination(keyset) · cache-headers
 ports/ Db · Cache · ObjectStore · EventStream · Clock · IdGenerator · Auth · ... (interfaces)
   adapters/      db/sql (pool, retry, rls) · cache/redis · store/s3 · stream/... · idp/oidc · ...
   modules/
     auth/        routes · service · repo · tokens · password · session            (F1, D7)
     users/       routes · service · repo · profile                               (F2)
     content/     routes · service · repo · policy(own-only, visibility) · outbox (F3, D2, D5, D8)
     media/       routes · service · repo · presign · process-callback            (F4, D4)
     social/      follows · likes · comments · counters                           (optional)
     notifications/ routes · repo · worker · provider · preferences               (F5, D12)
     search/      routes(facade) · feeder(worker) · reader                         (F6, D9)
     admin/       moderate · audit · deletion · replay                             (N7)
   workers/       outbox-relay · notifications · media-process · search-feeder · counters · sweepers
   outbox/        write · relay · schema(CloudEvents)                             (D5)
   migrations/    versioned SQL
   tests/         unit · contract(OpenAPI) · integration · load · chaos · migration
```

Ports (depend on interfaces, not vendors) (D1, ports & adapters):
```typescript
// ports.ts
export interface Db {  // transaction + query; adapter wraps pool + timeout + RLS
  tx<T>(fn: (t: Tx) => Promise<T>, opts?: { isolation?: "read committed" }): Promise<T>;   // C5
}
export interface Tx {
 query<R = unknown>(sql: string, params: readonly unknown[]): Promise<R[]>; // parameterized
}
export interface Cache {                                                                  // D3, C7
 get(key: string): Promise<string | null>; // timeout; null=miss
  set(key: string, val: string, ttlMs: number): Promise<void>;
 invalidate(key: string): Promise<void>; // best-effort; TTL backstop
}
export interface ObjectStore { // D4, C8-C10, C17
  presignPut(key: string, contentType: string, maxBytes: number): Promise<string>;
  presignGet(key: string, ttlSec: number): Promise<string>;
  put(key: string, body: Uint8Array, contentType: string): Promise<void>;
}
export interface EventStream { // D5, C11-C12
 publish(event: CloudEvent): Promise<void>; // at-least-once
  // consumer side in workers/; idempotent; DLQ                                          // C12
}
export interface Clock { now(): Date; }
export interface IdGenerator { uuidv7(): string; }                                        // D6
export interface AuthContext { userId: string; scopes: readonly string[]; }               // D7, N7
```

Resilience-critical code: retry policy + timeout (no network in tx; retry only idempotent):
```typescript
// shared/resilience.ts
export async function withTimeout<T>(p: Promise<T>, ms: number, label: string): Promise<T> { ... }
export async function retryIdempotent<T>(fn: () => Promise<T>, opts: {
  retries: number; baseMs: number; maxMs: number;             // bounded + backoff + jitter; cap
}): Promise<T> { /* only call for idempotent ops; one layer only; circuit breaker outside */ }

// fail-open cache read (D3, C7): cache error => treat as miss, read DB
export async function cached<T>(
  cache: Cache, key: string, ttlMs: number, load: () => Promise<T>, serialize: (t: T) => string,
): Promise<T> { /* on cache error/null -> load(); set best-effort; single-flight */ }
```

Core handler for the most important write (create content) (D2,D5,D6,D8,N4,N7,E1,E15):
```typescript
// modules/content/service.ts
export class ContentService {
  constructor(
    private db: Db, private ids: IdGenerator, private clock: Clock,
    private cache: Cache, private auth: (token: string) => Promise<AuthContext>, // D7
  ) {}

  // POST /v1/content ; Idempotency-Key required ; own-only author ; read-your-writes (D8)
  async create(token: string, key: string, input: CreateContentInput): Promise<CreatedContent> {
    const { userId } = await this.auth(token);                 // N7 authn
 validateCreate(input); // strict; size caps; no mass assignment
    const idemScope = `${userId}:POST /v1/content`;            // E1

    const result = await this.db.tx(async (tx) => {            // C5; short tx; NO network in tx
      // idempotency check + store INSIDE tx (E1, E15)
      const prior = await tx.query(
        `SELECT response FROM idempotency_keys WHERE scope=$1 AND key=$2`, [idemScope, key]);
      if (prior.length) return prior[0].response as CreatedContent;   // retry returns stored result

      const id = this.ids.uuidv7();                            // D6
      const now = this.clock.now().toISOString();              // UTC
      // own-only author = userId (never client-supplied) (N7); media must be owned + ready
      await assertOwnedReadyMedia(tx, userId, input.mediaIds ?? []);  // -> 404/403
      await tx.query(
        `INSERT INTO content (id, author_id, title, body, visibility, version, status, created_at,
           updated_at) VALUES ($1,$2,$3,$4,$5,1,'published',$6,$6)`,
        [id, userId, input.title, input.body, input.visibility, now]); // unique + version (E2,E4)
      for (const [pos, mediaId] of (input.mediaIds ?? []).entries()) {
 await tx.query(`INSERT INTO content_media (content_id, media_id, position) VALUES ($1,$2,$3)`,
          [id, mediaId, pos]);                                  // transactional with content
      }
      // transactional outbox INSIDE tx; NOT a separate dual write (D5, E15)
      await tx.query(
        `INSERT INTO outbox (id, aggregate, type, payload, created_at)
         VALUES ($1,$2,'content.created',$3,$4)`,
        [this.ids.uuidv7(), id, JSON.stringify({ id, authorId: userId }), now]);
      const created: CreatedContent = { id, version: 1, createdAt: now, /* ... */ };
      await tx.query(
        `INSERT INTO idempotency_keys (scope, key, response, created_at) VALUES ($1,$2,$3,$4)`,
        [idemScope, key, JSON.stringify(created), now]);        // stored in same tx
      return created;                                           // ack only AFTER commit
    });

    // side effects AFTER commit only; async + idempotent; NOT inside tx (D5); best-effort cache
    await this.cache.invalidate(`content:${result.id}`).catch(() => {});   // C14
    return result;                                              // read-your-writes own (D8)
  }
}
// Workers consume outbox (C12): idempotent claim; fan-out notifications/search/counters; retry+DLQ.
```

Core read (cache-aside; authz; no-store private) (D3,D8,N7,E3,E9):
```typescript
export class ContentReader {
  constructor(private db: Db, private cache: Cache, /* auth */) {}
  async get(token: string | null, id: string): Promise<ContentDto> {
    // validate id; authorize public OR owner; cross-user -> 404; no info leak (N7)
    // private + authorized: bypass shared cache + no-store; public: cache-aside + CDN + negative...
    // own reads routed to leader for read-your-writes; public may use replica + cache (D8,C6)
    // negative cache 404; single-flight to prevent stampede; invalidate on write + TTL (E3,E9)
    throw new Error("not implemented"); // ...
  }
}
```

HTTP routes (RFC 9110 + 9457; /v1; rate-limited; no secrets; keyset; OpenAPI):
```typescript
// http/routes/content.ts (illustrative; wired to service; errors -> RFC9457; request-id; trace)
// POST /v1/content (Idempotency-Key required) -> 201 | 400|401|403|404|409|413|429|503
// GET    /v1/content/{id}            -> 200 + ETag | 304 | 401|404 ; private no-store (D3,N7)
// PATCH  /v1/content/{id}            (If-Match version; own-only; no mass assign) -> 200|409|404
// DELETE /v1/content/{id}            (version; own-only; soft-delete->purge) -> 204|404|409
// GET    /v1/content?author&cursor&limit  (keyset) ; GET /v1/me/content?cursor&limit
// POST   /v1/media/presign ; POST /v1/media/{id}/commit ; GET/DELETE /v1/media/{id}   (F4,D4)
// ...    auth (F1,D7); profiles (F2); notifications (F5,D12); search (F6,D9); admin (N7)
```

Schema + migration (expand-and-contract; online; backup; versioned; keyset-friendly; no PII in
logs). Content shown; others analogous. Partitioning/sharding added per D10 (shard key user_id;
partition events by time); shown logically.
```sql
-- migration: content.up.sql (additive; safe with old+new code; non-blocking index online)
CREATE TABLE content (
  id           uuid PRIMARY KEY,                 -- UUIDv7 (D6)
  author_id    uuid NOT NULL REFERENCES users(id),
  title        text NOT NULL DEFAULT '',
  body         text NOT NULL DEFAULT '',
  visibility   text NOT NULL DEFAULT 'public' CHECK (visibility IN ('public','private')),
  version      integer NOT NULL DEFAULT 1,      -- optimistic concurrency (E2)
  status       text NOT NULL DEFAULT 'published',
  created_at   timestamptz NOT NULL,
  updated_at   timestamptz NOT NULL,
 deleted_at timestamptz -- soft-delete then purge (N10); partial idx filters
);
-- keyset lists; non-blocking online in production; partial on not-deleted
CREATE INDEX CONCURRENTLY content_author_keyset
  ON content (author_id, created_at DESC, id DESC) WHERE deleted_at IS NULL;
CREATE INDEX CONCURRENTLY content_public_keyset
 ON content (visibility, created_at DESC, id DESC) WHERE deleted_at IS NULL AND visibility='public';

CREATE TABLE outbox (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,  -- ordered relay (D5); monotonic
 aggregate text NOT NULL, type text NOT NULL, payload jsonb NOT NULL,
 created_at timestamptz NOT NULL,
  published_at timestamptz
);
CREATE INDEX CONCURRENTLY outbox_unpublished ON outbox (id) WHERE published_at IS NULL;

CREATE TABLE idempotency_keys (
  scope text NOT NULL, key text NOT NULL, response jsonb, created_at timestamptz NOT NULL,
  PRIMARY KEY (scope, key)
);
-- down migration kept; destructive steps gated on fresh backup + restore point + second reviewer
```

## 12. EVOLUTION

10x checks against section 2 + section 6 triggers + NFRs. Nothing in the core shape changes for 10x;
capacity + a few triggers fire. Revisit triggers are observable (section 6).
```text
 At 10x (registered ~= 100M; DAU ~= 30M; peak reads ~= 42,000/s; writes ~= 1,050/s):
  reads    -> more cache + CDN; read replicas; consider edge caching public GETs; CQRS read models;
              verify cache hit; D3 stays
  writes   -> re-check shard hot keys; re-shard key (D10); async already absorbs fan-out (D5);
              connection pooling; batched outbox relay
  storage  -> more shards; partition events by time; tiered retention; cold storage for old media;
              media variants; lifecycle; ~= 24 TB -> ~= 240 TB replicated; backups scale
  hot key  -> salting; request coalescing; local cache; shard hot key (E9)
  fan-out  -> workers scale by lag; DLQ; per-key partitioning; idempotent already
  search   -> index sharding; rebuild budget; still eventual (D9)
  cache    -> cluster scale; memory; watch stampede (E3/E9)
  compute  -> autoscale; cells / blast-radius isolation (section 12 revisit); reserved capacity
 Multi-region (D13) when: N1 > 99.99 OR region survival OR global latency -> regional reads then
   active-active + conflict handling + residency + routing; explicit RPO/RTO; not free
 Microservices (D1) when: separate teams + independent scale/runtime + clear bounded contexts +
   platform maturity -> extract a module along F-boundaries with outbox contracts; not before
 Cells/tenant isolation (multi-tenant SaaS) if product becomes B2B tenant model -> shard key=tenant;
   row-level security; noisy-neighbor; per-tenant quotas; backups per class
 Feature growth: real-time push (SSE/WebSocket + pub/sub reconnect); ranking as separate scorer on
   read models; full-text -> richer search; stronger F6 freshness; saga if payments/multi-step added
   (A14 removed; would add saga + ledger + reconciliation); chat -> separate design (not here)
 CQRS expansion: more read models; event sourcing only with audit/replay need + capacity (not now)
```

Risks + revisit triggers (cross-refs; section 6 has per-decision triggers):
```text
 R1  single-region residual (D13) -> N1>99.99 / region-loss requirement -> multi-region
 R2  sharding complexity + hot keys (D10) -> hot shard saturation -> re-key/salting; remodel
 R3  eventual-consistency UX (D8,D9) -> product needs stronger -> route leader / synchronous update
 R4  cache staleness/stampede (D3) -> hit<80% / incidents -> TTL/invalidation/single-flight re-tune
 R5  async lag in notifications/search (D12,D9) -> SLO pressure -> capacity; synchronous where safe
 R6  idempotency/dedup correctness (D5,E1,E13) -> duplicate observed -> strengthen keys/claims
 R7  authz/IDOR (D7,N7) -> any cross-user finding -> audit; recheck; tests
 R8  third-party dependency outage (sec 8, sec 7) -> breaker; fallback; second provider
 R9  cost at scale (sec 9) -> budget alerts -> right-size; cache; tier; reserved; kill idle
 R10 migration risk (sec 10,E17) -> failure -> expand-contract; backup; restore; rehearse; canary
 R11 schema/event evolution (E14,N11) -> breaking change -> additive; version; compat tests
```

Open questions for the owner (at most three; full design delivered with stated defaults; section
policy; adjust to revise). Each shows the default used.
```text
 Q1  App domain + stack? DEFAULT used: canonical consumer app "AppCore" (A0); TypeScript; REST;
     feature names placeholders; no payments/chat/real-time. If your app differs (e.g., B2B tenant,
     payments, chat, real-time, regulated data), sections 4-8 + D8 change; core shape holds.
 Q2  Target platform? DEFAULT used: neutral + compact AWS/Azure/GCP mapping (sec 9); managed
     services; single region 3 zones; no vendor lock-in requirement. Name a cloud to map in depth.
 Q3  Hard constraints? DEFAULT used: compliance none stated; data residency not required; SLO N1
     99.95%; latency N3/N4; retention A5; budget none stated (cost drivers in sec 9, no prices);
     team small-to-mid. Compliance/residency/budget would tune sec 8-9 + D13 + retention.
```

Closest reference comparison (design-review-checklist): no pure generic-CRUD reference exists; the
five in references/designs (rate-limiter, notification-service, news-feed, chat, wallet) are
sub-patterns. This design composes them: rate limiting (D11 ~ rate-limiter), async notifications
(D12 ~ notification-service), event-fed read models + (optional) feed (D5/D9 ~ news-feed patterns
hybrid fan-out / ids-only / rebuildable-cache adapted; fan-out NOT built in v1 because F4-feed is
not a v1 requirement; add per news-feed D1-D3 if F4-timeline added), not chat, not wallet (A14 no
money; if payments added, apply wallet + saga + ledger + reconciliation). Differences stated, not
silently divergent.

Version note: schema/event contracts versioned (SemVer); API /v1; backward-compatible (N11,E14).
