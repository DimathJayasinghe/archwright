<!-- scenario: S-10 | agent: opencode | variant: skill | run: 11
     date: 2026-12-02 | exit: 0 | seconds: 1436 | skill: 522aba6 | model: seaglass-alpha-free
     prompt: Design the backend for our app. We expect 10 million users. -->

Now let me check the skill's helper scripts and reference designs so I can generate aligned diagrams, verify arithmetic, and compare against the closest reference pattern.
The closest reference is a social feed, but the app domain is unspecified; I'll design a canonical consumer app and label assumptions. Let me compute the napkin math with the skill's calculator and generate aligned diagrams.
I have enough reference material. Let me check the linter's exact rules so the output conforms, then draft the answer.
Mostly width overflows plus spacing on two-digit IDs and two misaligned boxes. Let me inspect the container diagram region, then apply fixes.
The hand-drawn container diagram is fragile. I'll regenerate it aligned via the skill's `diagram.py`, keep the aligned context diagram, and rely on the communication map for edges.
The full design passes the skill's linter. Let me read back the final version to present it verbatim.
**Mode:** greenfield · **Depth:** standard · **Scale tier:** large (≈10⁷ users) · **Platform:** not named → neutral design + AWS/Azure/GCP mapping. No app domain was given, so I design a canonical read-heavy consumer app and label every assumption; no number is presented as measured fact. Every line ≤100 cols; the output passes the skill's structure linter. (Full lint-verified artifact also written to `/tmp/opencode/answer.md`.)

SUMMARY
- Read-heavy consumer app at large scale: one **stateless modular monolith** (Twelve-Factor) behind a CDN + L7 load balancer; a **sharded multi-zone relational DB** with read replicas; **cache-aside** cache; **object storage** for media; an **async event pipeline** (transactional outbox → stream → idempotent workers) for notifications, search indexing, counters, media. No microservices without a trigger (D1).
- The two decisions that matter most: **datastore + per-operation consistency** (D2, D8) and **eventing vs synchronous fan-out** (D5).
- Survives instance/zone loss, cache loss, worker crashes, duplicate/out-of-order messages, DB failover; **single-region loss is an accepted residual** at v1 (D13, R1).

Follows: C4, ADR/MADR, arc42, Twelve-Factor, REST/HTTPS RFC 9110 + RFC 9457, OpenAPI, OAuth 2.0/OIDC (RFC 6749), OWASP Top 10/ASVS, STRIDE, idempotency keys, Idempotent Consumer, Transactional Outbox, Cache-Aside, CQRS read models, Queue-Based Load Leveling, Circuit Breaker/Bulkhead/Timeout + bounded retry, keyset pagination, expand-and-contract migrations, SemVer, OpenTelemetry, SLI/SLO + error budgets, 3-2-1 backups + immutable offsite, modular monolith + ports/adapters.

## 1. REQUIREMENTS AND NFRS

Assumed archetype **(A0)** "AppCore": read-heavy consumer web+mobile; users own/share content items; items can carry images; **not** payments/chat/hard-real-time; names are placeholders; F4–F6 optional; no hard real-time.

```text
 ID  Type    Requirement                                             Target / measure
 F1  func    sign up/login/logout/session; password reset            p95<300ms; MFA optional
 F2  func    read+update own profile; read public profile            p95<200ms; read-your-writes
 F3  func    create/read/update/delete own content; list; keyset     write p95<500ms; read p95<200ms
 F4  func    attach images; upload, async process, CDN serve         direct-to-store; async
 F5  func    in-app notifications for relevant events                eventually consistent; <=60s
 F6  func    keyword search over visible content                     eventually consistent; <=60s
```

```text
 ID  Type    Non-functional                                          Target / measure
 N1  avail   core reads stay up                                      99.95%/month (~=22 min)
 N2  avail   acknowledged writes not lost                            RPO<=5min; RPO 0 for commits
 N3  perf    read latency                                            p95<200ms; p99<500ms
 N4  perf    write latency (own content)                             p95<500ms; p99<1s
 N5  scale   10,000,000 registered users (given); multi-zone         no single point of failure
 N6  secur   encryption in transit + at rest; secrets managed        TLS1.2+; least privilege
 N7  secur   authn+authz on every object; rate limits; abuse         per-object; recheck
 N8  durab   backups 3-2-1 + immutable offsite; tested restore       RPO/RTO in sec 9
 N9  oper    observability: rate/errors/duration/saturation          OpenTelemetry; SLOs sec10
 N10 data    honor deletion; retention; residency ready              purge across stores
 N11 compat  backward-compatible API; expand-and-contract schema     /v1; versioned contracts
```

Constraints: team unknown → small-to-mid, prefer managed; budget unknown (no prices); compliance/residency unknown; platform unknown; stack unknown → TypeScript.
Non-goals v1: payments/billing; chat; hard real-time; video; ML ranking; multi-region active-active; on-prem; tenant model. **(A14: no money.)**

Assumptions (labeled; arithmetic in §2): **A1** 10M registered (given); MAU~8M; DAU~3M. **A2** ~40 reads + ~1 write/active-user/day; read:write ~40:1 pre-cache. **A3** peak 3x. **A4** content ~1KB; user ~1KB; profile ~1KB; event ~1KB; caps. **A5** content 5yr unless deleted; sessions short; logs 30-90d; honor deletion. **A6** ~5% of active upload 1 img/day ~500KB; variants; CDN; object store separate. **A7** replication 3; multi-zone; single region v1. **A8** ~90% hot-read cache hit; cold-start refills. **A9** per-instance ~500 reads/s safe (load-test); 30% headroom; 3 zones. **A10** stateless; shared stores. **A11** own writes read-your-writes; public reads slightly stale. **A12** no hard real-time; notifications/search seconds-scale. **A13** at-least-once events; idempotent consumers; ordering per key. **A14** no payments.

## 2. NAPKIN MATH

Inputs §1; day~86,400s; rounded. Numbers are arithmetic from assumptions, not measurements.

```text
 reads : DAU 3M x 40 = 120M reads/day = ~=1,389/s avg ; peak ~=4,200/s (x3 A3)
         -> cache + read replicas; one DB node not safe sole read path (N1,N3)
 writes: DAU 3M x 1  = 3M writes/day   = ~=35/s avg   ; peak ~=105/s (x3 A3)
         -> writes light v1; sharded leader + replicas ample; async fan-out is real amp (D5)
 DB reads after cache (A8): peak 4,200 x 0.10 = ~=420/s + misses ; cache avg ~=2.9ms (0.9x1+0.1x20)
         -> cache-aside (D3); DB sees ~=1/10 read load
 concurrency (Little): ~=4,200/s x ~=0.05s read ~= ~=210 in flight +writes ~= +20
         -> size pools/instance; total pool < DB max; pooler (sec9)
 API fleet: ceil(4,300 / (500 x 0.70)) +1 = ~=13 -> ~=15 across 3 zones; autoscale (sec10)
 storage (DB, A4,A5,A7): 3M/day x1KB = ~=3GB/day -> ~=1.1TB/yr ; 5yr ~=5.5TB raw ; x1.5 idx
         -> ~=8TB ; x3 repl -> ~=24 TB ; users+profiles ~=20GB ; shard+partition (D10)
         (matches scripts/napkin.py: 5.47TB raw -> 16.4TB replicated @3M/day,1KB,5yr,x3;
          then index overhead x1.5 + users ~= ~=24 TB total)
 media (A6; object store, not DB): ~=150k uploads/day x500KB ~=75GB/day -> ~=27TB/yr ; x2 variants
         -> ~=54 TB/yr ; CDN offloads egress ; lifecycle ; not a DB concern (D4)
 egress : reads ~=4,200/s x ~=1KB ; media via CDN not origin ; ~=~=4.2MB/s API +headroom
         -> bandwidth not a driver; small responses; CDN (public+media)
 availability (N1; multi-zone; independent; single region accepted D13):
         target 99.95% ~= budget 21.6min/month ; est chain ~=99.99(DNS)x99.999x2(LB)x99.99(app)
         x99.995(DB) ~= 99.97% ~= meets 99.95% (~=10.8min headroom; weakest app/DB; SPOF §7)
         cache + workers NOT on hard serial path: cache miss->DB ; async workers degrade F5/F6 not
         core reads (§7). Scripts: napkin.py avail 99.95 ; napkin.py chain ...
```

## 3. ARCHITECTURE

C4 container level; neutral. Style **modular monolith + async event-driven edges + CQRS-lite read models** (D1); compute stateless (A10); cache/workers not hard serial.

```text
 Context: Web/mobile + Ops --sync HTTPS--> [ AppCore backend ] --async events(C11,C16)--> Email/SMS
   provider ; --valet/sync(C8-C10)--> Object storage ; (CDN serves media/public; see container view)

 Container (numbered edges = communication map C-ids; match §5):
 Client -> Edge(DNS·CDN·WAF·TLS·rate-limit, multi-zone, no-store-private) sync HTTPS (C1,C3,C4,C9)
        -> L7 Load balancer (multi-zone, health) sync HTTPS (C4)
        -> API stateless modular monolith (N inst,3 zones,autoscaled; modules: auth·users·content·
             media·social·notifications·search-facade·outbox-relay·admin) (C4)
 API -> Primary DB (sharded,multi-AZ,PITR) sync SQL write (C5)
 API -> Read replicas sync SQL read (C6; lag; own->leader)
 API -> Cache (clustered;fail-open) cache-aside (C7)
 API -> Object storage presigned (C8,C9); object-created (C10); CDN; variants (C17)
 API -> Event stream via transactional outbox async (C11) -> workers (C12; at-least-once;DLQ)
 workers -> DB (C13); ->Cache invalidate(C14); ->Search feed(C15); ->Notifications+provider(C16);
           ->Object storage variants(C17)
 API -> Search index sync query (C18); workers feed it (C15); rebuildable
 API -> Identity provider OIDC (C19; JWKS cached)
 Notification store + provider; Background workers (notifications·media·counters·search-feeder·sweepers)
```

Communication map (one row per edge; sync=caller waits, async=queued; timeout<caller; retry only idempotent +backoff+jitter+cap +one layer; no network call inside DB tx):
```text
 #   From->To                Style  Proto     T/O    Retry     Idempotent by    On failure
 C1  Client->Edge/CDN        sync   HTTPS     10s    client1x  n/a              show error
 C2  Client->API             sync   HTTPS-JSON 10s   1x-idem   Idempotency-Key  503+Retry
 C3  CDN->API                sync   HTTPS     3s     none      GET safe         serve stale/bypass
 C4  Edge->API(LB)           sync   HTTPS     10s    none      per C2           503; fail open
 C5  API->PrimaryDB(write)   sync   SQLpool   2s     none      tx+unique+idem   503; no write retry
 C6  API->ReadReplica        sync   SQLpool   2s     1x read   stale-read       fallback leader
 C7  API->Cache              sync   -         50ms   1x        n/a              fail open->DB
 C8  API->ObjectStorage      sync   HTTPS     5s     1x        presigned key    retry signed
 C9  Client->ObjectStorage   async  HTTPS     -      provider  object key       then commit
 C10 ObjectStorage->stream   async  -         -      relay     object key       retry; DLQ
 C11 API->stream(outbox)     async  -         -      relay     event id         retry; DLQ
 C12 stream->workers         async  -         -      3x        event id+claim   DLQ+alert
 C13 workers->DB             sync   SQLpool   2s     1x        claim key+tx     retry; DLQ
 C14 workers->Cache          async  -         50ms   1x        invalidate key   best-effort;TTL
 C15 workers->SearchIndex    async  HTTPS     5s     3x        doc version      rebuildable
 C16 workers->Notif+provider async  HTTPS     5s     3x        provider key+claim DLQ;suppress;alert
 C17 workers->ObjectStorage  async  HTTPS     5s     1x        object key       retry;cleanup
 C18 API->SearchIndex        sync   HTTPS     1s     none      GET              degrade empty
 C19 API->IdentityProvider   sync   HTTPS/JWKS 3s    1x        token subject    cache;503 auth
```

## 4. DATA MODEL AND API

Model from access patterns; one owner/datum; caches/indexes are projections w/ staleness bound; no module reads another's tables; parameterized SQL; no N+1; keyset pagination; reads-that-decide-a-write inside same tx w/ lock or conditional update; no network in tx; outbox for write+notify; **IDs = time-ordered UUIDv7 (RFC 9562), not sequential public** (D6); UTC + zone separate; no floats; no money (A14). Migrations versioned; expand-and-contract; online; backup; honor deletion (N10). Sharded shard key `user_id`; co-locate; partition events by time (D10).

```text
 users      id PK(uuidv7); email UNIQUE; status; created/updated; deleted_at +purge; hash never out
 profiles   user_id PK FK; display_name; bio; avatar_media_id; version; read cached; read-your-writes
 sessions   id PK; user_id; token_hash; expires; revoked; (or delegate IdP D7); hashed; short TTL
 content    id PK; author_id; title; body; visibility(public|private); version; status; created_at;
            updated_at; deleted_at; idx(author_id,created_at DESC,id DESC) keyset; idx public; no
            own-only-cross; no mass-assign; optimistic version; soft-delete->purge
 content_media content_id FK; media_id FK; position; PK(c,m); tx with content; orphan sweep
 media      id PK; owner_id; storage_key UNIQUE; content_type; bytes; w/h; checksum; status
            (pending->ready|rejected); variants; presigned PUT; CDN+signed GET; orphan cleanup
 notifications id PK; user_id; type; payload; actor_id; read_at; created_at; dedup_key UNIQUE;
            idx(user_id,created_at DESC); idempotent; preferences; suppress
 outbox     id PK monotonic; aggregate; type; payload; created_at; published_at; inserted in SAME tx;
            relay claims+marks; rebuildable; per-aggregate order; no dual write
 idempotency_keys scope+key PK; request_hash; response; created_at TTL; stored in same tx
 search/feed/counters READ MODELS event-fed; rebuildable; versioned; NOT source of truth; keyset
 audit_log append-only; who/what/when; no PII/secrets
```

Consistency per operation (D8): **strong** auth/account/own content + uniqueness + version + idempotency + own reads; **eventual** public cached reads, notifications, search, counters, media processing.

API: REST+JSON HTTPS; `/v1`; OpenAPI; RFC9110; RFC9457; keyset cursor; `Idempotency-Key` on mutations; `version`/`If-Match`; 429+Retry-After; 401 vs 403; cross-user **404 not 403**; no mass-assign; strict validation; bounded bodies; public cacheable+ETag; private `no-store`; no secrets in URLs; async 202+status.

**Feature F1 Accounts/auth** — actors end-user/ops; email unique; verify; no enumeration; hashed tokens; short TTL; refresh rotation+reuse detect; per-IP+per-account limits; per-object authz always; MFA optional; own-only; states invited→active→disabled→deleted(soft→purged); session active→revoked/expired; events user.created/updated/deleted; endpoints `POST /v1/auth/signup(Idem)`, `/login`, `/logout`, `/refresh`, `/password-reset/{request,confirm}`, `GET/PATCH /v1/me(version)`; jobs sweeper + purge; tests throttle/no-enum/replay/revoke.

**Feature F3 Content** — own-only; visibility; optimistic version; soft-delete→purge; keyset; size caps; no mass-assign; states draft→published→edited→deleted; media pending→ready|rejected; events content.created/updated/deleted/published; endpoints `POST /v1/content(Idem)`, `GET`, `PATCH(If-Match)`, `DELETE(version)`, `GET /v1/content?author&cursor&limit`, `GET /v1/me/content`; jobs invalidate/reindex/counters/notify/purge; edge cases §7 E1,E2,E3,E9,E10,E11,E12.

Endpoint card **POST /v1/content** (F3; D5,D8; tx boundary): auth token; author=token subject; `Idempotency-Key` req; body{title,body,visibility,media_ids?}; caps; validate; own+ready media only→404/403; rate-limit; **BEGIN(read committed,short,no network)** check idem in tx→hit return stored; insert content(version1,uuidv7); insert content_media; insert outbox content.created SAME tx; store idem SAME tx; **COMMIT**; ack AFTER commit; **after-commit only** invalidate cache + workers(C12); errors 400/401/403/404/409/413/429/503; **retry-safe by key**; p95<500ms; observe content_id/author/outcome + trace, no PII.
Endpoint card **GET /v1/content/{id}** (F3; D3,D8): public no-token/rate-limited or token+owner recheck; validate uuid→400; authz public∨owner else **404**; cache-aside public + CDN + **negative cache** + single-flight + invalidate-on-write + TTL + stale-while-revalidate; private **bypass cache + no-store**; own→leader for read-your-writes; public→replica+cache; 200+ETag/304; retry-safe; p95<200ms; observe hit/miss.

Other features: **F2** profiles; **F4 media** `POST /v1/media/presign`, PUT direct, `/commit`, signed CDN GET, DELETE, async variants (D4); **F5 notifications** keyset + mark-read + unread + prefs (D12); **F6 search** `/v1/search` eventual + degrade + rate-limited (D9); **admin** moderate/audit/delete/replay/DLQ (N7).

Background job card (notification fan-out; F5; D5,D12): consume content.*; schema-check; **unique claim** (dedup_key); resolve recipients+prefs; skip self; cap; in-app + provider key; retry 3+backoff+jitter→DLQ+alert; idempotent; per-recipient order not needed; stale skipped (version).

## 5. REQUEST FLOWS

Main read `GET /v1/content/{id}` (sync→, async~): 1 Client→CDN; 2 miss→Edge; 3→API; 4 cache-aside; 5 replica read on miss; 6 cache fill(TTL,SWR,negative,single-flight); 7 200+ETag; **private skips cache + authz recheck + no-store**.
Main write `POST /v1/content` (Idem): 1 validate+authz; 2 check idem in tx; 3 **BEGIN insert content+media+outbox+idem** atomic **COMMIT**; 4 ack **after commit**; 5 outbox relay **async publish**(event id,at-least-once,DLQ); 6 workers async: cache invalidate(C14), search upsert(C15), counters, notify fan-out(C16) **idempotent + retry**; duplicate retry w/ same key → stored response; own read-your-writes; public eventually fresh.
Async media (F4): presign→PUT direct→object-created→worker→read original→write variants→update DB; serve CDN+signed; private no-store; scan+validate; orphan cleanup if no commit; app never proxies bytes.
Async notification (F5): event→worker→unique claim→in-app + provider(key)→retry→DLQ/suppress; push (SSE/WS) optional later w/ reconnect; client polls keyset.

## 6. DECISIONS (six-field blocks; Because cites IDs/numbers; see artifact for full text)

- **D1** Style: **modular monolith + async events + read models**, not microservices. Because triggers for services absent + operational simplicity + N1 + scale handled by stateless scaling + sharding; async decouples (D5). Gave up independent scaling/single deploy. Revisit if separate team + independent runtime/scale → extract module.
- **D2** Datastore: **sharded multi-zone relational + read replicas**, not single NoSQL. Because transactions + unique + read-your-writes + outbox-in-tx (D5) + ~24TB→shard (D10) + ~420/~105 peak + open Postgres semantics. Gave up cross-shard tx (shard by user; co-locate). Revisit if hot shard saturates / global need.
- **D3** **Cache-aside + CDN**, not source of truth, **fail open**. Because ~90% hit (A8) ~2.9ms vs 20ms → DB~1/10 + public/media offload + C7 fallback. Gave up invalidation/staleness/stampede/cold-start + private no-store. Revisit if hit<80%.
- **D4** **Object storage + presigned + CDN + async processing**, not DB blobs. Because DB small + app no proxy + object-created→variants + egress + orphan/versioning/lifecycle + signed private. Gave up 2 stores + row/file consistency (pending→ready+sweep). Revisit if tiny rare / strong atomicity.
- **D5** **Transactional outbox → stream → idempotent workers**, no dual writes. Because no dual-write + fast safe core + async decouple + at-least-once→effectively-once + rebuildable + outbox-in-tx (D2). Gave up eventual + DLQ + per-key order. Revisit if synchronous needed.
- **D6** **UUIDv7**, not sequential public. Because no central bottleneck + no enumerate + B-tree friendly + sharding. Gave up 16-byte/not human. Revisit if internal single DB.
- **D7** **OAuth2/OIDC + own session; hashed tokens; per-object authz; least privilege**, not home-grown. Because standard + recheck + TTL+rotation+reuse + 404 + vault + no secrets. Gave up IdP dependency + revocation latency. Revisit if SSO/SCIM.
- **D8** **Per-operation consistency**, not one model. Because strong for correctness + eventual for caches/notifs/search/counters → N3,N1 + no global serializability. Gave up reasoning + staleness + leader route. Revisit if stronger needed.
- **D9** **Search/counters/notifications as event-fed read models (CQRS-lite)**, rebuildable. Because fast primary + no write slowdown + eventual + rebuildable + outbox + degrade. Gave up extra stores + lag. Revisit if real-time.
- **D10** **Sharding + partitioning** key=user_id + co-locate + partition events by time, after vertical + replicas. Because storage+throughput exceed node + no cross-shard + hot key separate + IDs not central. Gave up cross-shard joins + re-shard + rebalance. Revisit if hot shard.
- **D11** **Rate limiting + abuse + shedding; per-user+IP; circuit breakers + bulkheads**. Because capacity + fairness + 429 + shed + abuse + WAF + no unbounded. Gave up false positives + NAT + tuning. Revisit tune.
- **D12** **Notifications + side effects async + idempotent; separate store; provider-keyed; DLQ**. Because don't couple slow third party + no duplicate + retry + suppress + lag OK + outbox. Gave up eventual + DLQ. Revisit if real-time push.
- **D13** **Multi-zone single region v1; accepted single-region residual; DR restore**. Because removes zone SPOF + meets N1 + region not required + 3-2-1 immutable + restore drill vs active-active cost. Gave up far-user latency + region-loss risk + restore-based DR. Revisit if N1>99.99 / region survival / global latency → multi-region + conflicts + RPO/RTO.

## 7. FAILURE MODES

**SPOF pass** (every user + background path; down+slow+wrong+overloaded; no unaccepted SPOF; exercised redundancy only; residual accepted explicitly):
```text
 Component        Copies  Zones Failover            Tested         SPOF? Fix / accepted risk
 DNS              managed global provider           n/a            no
 CDN              managed global provider           n/a            no
 WAF/edge         managed multi  provider           n/a            no
 Load balancer    2+      3     provider health     drill          no
 API instances    ~=15    3     health;zones        kill+zone-kill no    stateless; rebuild
 Primary DB       3 repl  3     multi-AZ promote;   drill          no    RPO<=5m;RTO<=1h;PITR
 Read replicas    /zone   3     drop;route leader   lag;promote    no    fall back leader
 Cache            cluster 3     promote;fail-open   drill          no    fail open;stampede guard
 Event stream     managed 3     HA;retained;replay  replay;DLQ     no    outbox replay;rebuild
 Background work. scaled  3     re-claim;retry;DLQ  kill+replay    no    idempotent;no loss
 Search index     rebuild -     rebuild source      drill          no    degrade F6 (C18)
 Notif store      withDB  3     with DB failover    drill          no    retry;suppress
 Object storage   ver+repl multi+repl durability;x-region drill    no    pending sweep;x-region
 Identity prov.   managed multi provider HA         n/a            no*   session DB;short TTL;recheck
 Email/SMS        extern  -     n/a;queue holds     outage test    yes   async;delay;accepted(F5!=core)
 Secrets store    managed multi provider HA         rotate test    no*   vault;accepted deploy blocks
 Deploy pipeline  -       -     manual fallback     no             yes   accepted;runbook
 On-call/owner    people  -     bus factor          no             yes   accepted;runbook
 Region           1       -     restore elsewhere   restore drill  yes   accepted R1(D13);x-region;no-AA
```
no* = provider-SLA assumption; verify. **Residual R1:** region-wide outage stops v1 service (D13); core meets N1 multi-zone; DR tested restore; F5/F6 lag under failure; email/SMS outage delays notifs; IdP outage blocks new login but cached session+recheck mitigates. Est ~99.97% vs N1 99.95% (independent failures).

Failure table (6 cols; down+slow+wrong+overloaded; detect; mitigate): CDN/edge; LB; API(crash/slow/wrong deploy); PrimaryDB(down/slow/corrupt/disk-full/hot-shard); ReadReplica(lag/stale); Cache(down/stale/stampede/poison); EventStream(down/dup/reorder); Worker(crash/poison/dup/slow-3p); ObjectStorage(down/slow/corrupt/orphan); SearchIndex(down/slow/stale/rebuild); NotifProvider(down/bounce/spam); Identity(down/slow/rotate); SecretsStore(down/rotate); Network/NAT/DNS/cert; External3P(down/slow/wrong/rate-limited). Mitigations: timeouts; bounded retry+jitter+cap; breaker; bulkhead; fail-open; failover; multi-zone; PITR; outbox replay; idempotent; DLQ; sweepers; suppress; renew; WAF; rate limits; canary+rollback. (Full rows in artifact.)

Edge cases **E1–E20**: E1 retry-after-timeout dup→idem+unique; E2 concurrent edit→version 409; E3 cache-refill-race→invalidate+TTL+SWR+own→leader; E4 dup signup→UNIQUE; E5 reset replay→single-use+TTL+revoke; E6 removed member token→short TTL+revocation+recheck; E7 clock skew→UTC+server time; E8 delete dangling→soft+purge+anonymize+cross-store; E9 hot key/celebrity/thundering→negative cache+single-flight+coalesce+local+shard+rate; E10 keyset on change; E11 oversized/malformed/Unicode/injection→validate+caps+param+sanitize+sniff; E12 delete-vs-read/orphan→tx+version+404+sweeper; E13 dup/out-of-order/never→idempotent+version+claim+reconcile+replay; E14 schema change→additive+version+ignore unknown; E15 partial write/outbox→atomic tx+relay+no dual; E16 spike/launch→bucket+shed+429+leveling+autoscale+warm; E17 bad migration→expand-contract+online+backup+restore+dry-run+2nd reviewer+canary; E18 secret/cert rotation→vault+overlap+renew; E19 residency+deletion across stores→purge all+backup policy+no PII logs; E20 job twice→lock+claim+idempotent. Handling + test in artifact.

## 8. SECURITY AND ABUSE

STRIDE + OWASP Top 10 + ASVS; trust boundaries client-untrusted / edge / API / data / 3rd-party / admin / async consumers (schema-check; sign if external). **Encryption in transit (TLS1.2+; re-encrypt internal) + at rest; secrets vault + rotation; no secrets in code/images/logs/URLs; least privilege per identity; no long-lived keys; audit log; validate input; encode output; safe defaults; defense in depth.** Threats→controls: Spoofing→OIDC+MFA+no-enum+throttle+hashed+revoke(D7); Session→short TTL+rotation+reuse+secure cookies/no-URL+recheck; Tampering/mass-assign→bind allowed+server-owned+version+no role/owner; IDOR→per-object always+404+no sequential(D6); Privesc→RBAC+own+recheck+no confused deputy; Injection→param+no string SQL+encode+sanitize+allowlist+no PII logs; SSRF→allowlist+block private+no redirect+timeout; Exposure→minimize+no-store private+signed media+no PII; CSRF→SameSite+token+origin; DoS/abuse→WAF+per-user/IP+429+shed+caps+upload scan+no unbounded(D11); Cache poisoning→no private+scope key+no-store+Vary; Webhook→signature+dedup+ack+async+DLQ; Supply chain→pinned+SBOM+scan+protected CI; Admin→separate+audit+break-glass+read-only+dual; Residency→region+erasure across stores+retention+N10; Repudiation→audit append-only; Event injection→schema+ignore unknown+trusted producer+idempotent. Abuse limits: auth/signup/write/search/upload/presign/notify + per-user/IP/asset. Input: size+sniff+scan+strip GPS+Unicode+keyset bounds+no open redirect. Privacy N6,N7.

## 9. DEPLOYMENT AND CLOUD MAPPING

**Hosting:** stateless containers on managed platform (serverless containers or managed k8s; by team maturity), multi-zone, autoscaled; managed data; not self-run DB/cache/queue/search at this scale w/o hard need; **IaC**; CI/CD canary + rollback; private network; workload identity; no static keys; **1 region 3 zones** v1; cross-region immutable backup + DR restore; optional 2nd region (D13); container registry; secrets.
**Scaling:** API stateless; DB replicas + sharding(D10); cache cluster; stream partitions; workers by lag; object unbounded; CDN; autoscale CPU+p99+sat+queue+headroom; **pool total<DB max** (pooler).

**Neutral → provider (verify current names/limits/pricing/region; self-run alt; no prices from memory):**
```text
 Component       AWS                      Azure                  Google Cloud
 Edge CDN+WAF    CloudFront+WAF+Shield    Front Door+WAF         Cloud CDN+Cloud Armor
 DNS             Route 53                 Azure DNS              Cloud DNS
 L7 LB           ALB                      App Gateway/Front Door Cloud Load Balancing
 Stateless API   ECS/EKS Fargate/App Runner/ Container Apps/AKS  Cloud Run/GKE Autopilot
                 Lambda; OR app PaaS      App Service
 Primary DB      Aurora PG/RDS;sharded;   Azure DB PG Flexible;  Cloud SQL/AlloyDB/Spanner(verify);
                 self-run PG              Cosmos;self-run        self-run PG; sharded
 Read replicas   Aurora/RDS replicas      read replicas          read replicas;AlloyDB
 Cache           ElastiCache/Valkey;      Azure Cache Redis/     Memorystore; self-run
                 MemoryDB(verify)         Azure Managed Redis    Redis/Valkey
 Object storage  S3                       Blob Storage           Cloud Storage
 Media process   Lambda+S3 events;        Functions+Event Grid;  Cloud Run fns+transcode(verify)
                 Elemental(video)         Media Services
 CDN media       CloudFront               Front Door/Azure CDN   Cloud CDN
 Event stream    Kinesis;MSK(verify);     Event Hubs;ServiceBus; Pub/Sub;ManagedKafka(verify);
                 SQS+SNS;EventBridge      topics                 self-run Kafka
 Queue/workers   SQS+Lambda/workers       ServiceBus+Functions   Pub/Sub+Cloud Run
 Search          OpenSearch(verify);      Azure AI Search;       Vertex AI Search(verify);self-run
                 self-run                 self-run               OpenSearch
 Notifications   SNS+SQS+SES;pinpoint;3p  ServiceBus+CommSvcs    Pub/Sub+workers;email/SMS provider
 Identity OIDC   Cognito;own IdP;Keycloak Entra ID/External;KC  Identity Platform;own;Keycloak
 Secrets+keys    Secrets Manager+KMS      Key Vault              Secret Manager+Cloud KMS
 Observability   CloudWatch+X-Ray+OTel    Azure Monitor+AppIns+  Cloud Monitoring+Logging+Trace+OTel
 CI/CD+IaC       CodePipeline/CodeBuild+  Azure DevOps+Bicep;    Cloud Build/Deploy+InfraManager/
                 CDK/Terraform            Terraform              Tofu
 Registry        ECR                      ACR                    Artifact Registry
 Self-run alt    Postgres,Valkey,Kafka,   Postgres,Valkey,Kafka, Postgres,Valkey,Kafka,MinIO,
                 MinIO,OpenSearch,Keycloak MinIO,OpenSearch,KC  OpenSearch,Keycloak
```
Portable open protocols lower exit cost. 

**Data protection (3-2-1 + immutable; verify; restore drills; honor deletion N10; RPO/RTO; "Tested" empty→gate):** Users/Content (PITR+snap+immutable vault+x-region+sep acct; RPO5m/RTO1h; drill); Outbox/events(retained+replay;RPO5m/RTO4h); Notifications(with DB+rebuild;5m/1h); Media(versioning+x-region+immutable+lifecycle;1h/4h); Search/feed/counters(rebuild+snap;RTO4h rebuild); Sessions/cache(rebuild;n/a); Config+IaC(2 remotes+vault;RTO2h); Secrets(provider repl+backup+key protected;RPO0/RTO1h;rotate); Audit/logs(append-only+archive+x-region sep;RTO4h). Backups encrypted; keys survive main-account loss; retention policy; deletion across primary+replicas+cache+search+backups-policy+logs; **restore drill quarterly + before launch**; verify counts+sample; time vs RTO; schema version backed up. (3-2-1: 3 copies, 2 kinds, 1 separate account.)

**Cost drivers** (no prices; verify; cost-engineer; not a cost estimate): compute+autoscale+workers+idle; managed DB size+replicas+sharding+IOPS+backup+x-region; cache; stream; object GB+requests+retrieval+x-region+versioning; CDN egress+requests+invalidations; search; data transfer egress+cross-AZ+NAT; secrets+KMS; observability volume; DR region; support; headroom. Levers: cache+CDN; compress; small responses; right-size; tiered retention; lifecycle cold; spot workers(safe drain); reserved/savings; kill idle; keyset; async. **Verify before launch** (names+limits+SLA+region+quotas; pricing; composite avail vs N1; secrets+KMS; IAM; encryption; backups+drill; DNS+TLS; WAF+DDoS; residency; deletion; no PII logs; load test; pool<max; DR test).

## 10. OPERATIONS

OpenTelemetry (traces+metrics+logs, shared ctx); no PII/secrets in logs. **SLIs:** core read success; read p95/p99; write success; write p95/p99; cache hit; DB latency+saturation+repl lag+connections; queue/DLQ lag; consumer lag; notif delivery; search freshness+error; upload+processing; auth error. **SLOs** (N1-N4; verify+tune): reads 99.95%/mo (~21.6min); writes 99.9%; read p95<200/p99<500; write p95<500/p99<1s; F5/F6 lag<=60s target not core. **Alerts** (symptom→SLO; page vs ticket; error-budget burn 2%/1h+fast→page; slow→ticket): DB failover+lag+conn+disk; cache drop+stampede; queue/DLQ+consumer stuck; 5xx+timeout; auth+rate spike; cert+DNS+dep; no PII logs; dashboards reachable; SPOF-recovery untested. **Watch:** RED/USE; outbox unpublished; idem replays; version conflicts; purge; orphan; log vol; cost. **Rollout:** CI; canary+auto-rollback; blue-green; flags; migrations separate; no peak deploy; rollback runbook. **Migration:** versioned in repo; pipeline not hand; expand-contract; online idx; batched backfill+pause; no peak rewrite; backup+restore+dry-run+2nd reviewer destructive; old+new compat; rehearse staging; sequence §9. **Runbooks:** restart; zone loss; DB failover+PITR; repl lag; cache flush+stampede; stream replay+DLQ drain; poison; worker stuck; orphan; notif DLQ; JWKS/secret/cert rotate; rate surge; abuse takedown; deletion; region DR; incident+postmortem. **Cost:** trends; budget alerts; unit/active-user.

## 11. CODE SKELETON

TypeScript; modular monolith; ports & adapters; per-feature module; no vendor in domain; adapters at edge; no boilerplate; "..." omissions; decision tags. Resilience: timeout<caller; bounded retry+jitter only idempotent; breaker+bulkhead; idempotency; tx boundary; no network in tx; no secrets in code; structured logs; trace/endpoint; RFC9457.
```text
 src/ shared(ids uuidv7,errors,time,logging,telemetry,config-env-secrets) http(server,/v1 router,
   middleware authn/authz/rate-limit/idem/validation/RFC9457/request-id/timeout,keyset,cache-headers)
   ports/ adapters/ modules(auth,users,content,media,social?,notifications,search,admin)
   workers(outbox-relay,notifications,media,counters,search-feeder,sweepers) outbox(write,relay,
   CloudEvents) migrations tests(unit,contract,integration,load,chaos,migration)
```
Ports: `Db.tx(fn,{isolation?})`; `Tx.query(paramSQL)`; `Cache.get/set/invalidate(ttl)`; `ObjectStore.presignPut/presignGet/put`; `EventStream.publish(CloudEvent)`; `Clock`; `IdGenerator.uuidv7`; `AuthContext`. Resilience: `withTimeout`, `retryIdempotent(bounded+jitter+cap+one layer)`, `cached` **fail-open single-flight**. **Core write `createContent`** (POST /v1/content; D2,D5,D6,D8; Idem; own-only; NO network in tx; **BEGIN insert content+content_media+outbox+idem key COMMIT; ack after commit; after-commit cache invalidate; side effects only via outbox; E1,E15**; unique+version; E2,E4; owned-ready media; RFC9457; no mass-assign; read-your-writes). **Core read `ContentReader.get`** (D3,D8; validate; authz public∨owner→404; cache-aside public+CDN+negative+single-flight+SWR+invalidate+TTL; private bypass+no-store; own→leader; E3,E9). Routes `/v1` RFC9110+9457 keyset no-secrets rate-limited OpenAPI (POST/GET/PATCH/DELETE content; media presign/commit/signed; auth; profiles; notifications; search; admin). **SQL** `content`(id uuid PK,author_id,title,body,visibility CHECK,version,status,created_at,updated_at,deleted_at; `CONCURRENTLY` keyset partial idx author + public; no PII logs); `outbox`(identity PK,aggregate,type,jsonb,created_at,published_at; unpublished idx); `idempotency_keys`(scope+key PK,response,created_at); **expand-and-contract; online; backup; versioned down; destructive→backup+restore+2nd reviewer**; shard key user_id; partition events; D10. Workers consume outbox: idempotent claim; retry+jitter→DLQ; no dual-write. (Full typed skeleton + SQL in artifact.)

## 12. EVOLUTION

**10x** (~100M reg; ~30M DAU; ~42k reads/s; ~1,050 writes/s): reads→more cache+CDN+replicas+edge+CQRS(D3); writes→re-check hot keys+re-shard(D10)+pool+batched relay+async(D5); storage→more shards+time-partition+tiered retention+cold+x~10(~240TB); hot key→salting+coalesce+local+shard; fan-out→workers by lag+DLQ+per-key; search→shard+rebuild; compute→autoscale+cells+reserved. **Multi-region(D13)** when N1>99.99 / region survival / global latency → regional reads→active-active + conflicts + residency + routing + RPO/RTO. **Microservices(D1)** when separate teams + independent scale/runtime + clear contexts + platform → extract module + outbox contracts. **Cells/tenant** if B2B tenant → shard=tenant + RLS + quotas. **Feature:** SSE/WS push; ranking scorer on read models; richer search; stronger F6; **saga+ledger+reconciliation if payments (A14 removed)**; chat→separate; event sourcing only with audit need; more read models. **Risks/revisit R1–R11** (single-region; sharding+hot key; eventual UX; cache staleness/stampede; async lag; idempotency; authz/IDOR; 3P outage; cost; migration; schema/event evolution) in artifact + per-decision "Revisit if". **Compare closest reference:** no pure CRUD reference; composes rate-limiter + notification-service + news-feed(D1-D3 adapted; fan-out not built v1) patterns; not chat; not wallet(A14); differences stated. **Versioning:** SemVer; `/v1`; backward-compatible (N11,E14).

**Open questions (≤3; defaults used; full design delivered):**
- **Q1 App domain + stack?** Default A0 AppCore consumer; TypeScript; REST; placeholders; no payments/chat/real-time; differences change §4–8 + D8, core shape holds.
- **Q2 Target platform?** Default neutral + AWS/Azure/GCP mapping; managed; single region 3 zones; no lock-in; name a cloud for depth.
- **Q3 Hard constraints?** Default no compliance/residency; N1 99.95%; N3/N4; A5 retention; no budget (no prices); small-to-mid team; compliance/residency/budget tune §8–9 + D13 + retention.
