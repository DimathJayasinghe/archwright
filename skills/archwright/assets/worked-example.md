# URL shortener: archwright design (worked example)

Mode: greenfield. Depth: standard. Scale tier: growth (about 10^8 new links per month).
Platform: AWS in depth, with Azure and Google Cloud equivalents in section 9.
All numbers are assumptions unless stated; they are inputs to the arithmetic, not facts.

SUMMARY
- Read-heavy key-value service, about 100 redirects per created link.
- Shape: stateless API behind a load balancer, Redis cache in front of a partitioned key-value
  store, click counting through an event stream off the critical path.
- The two decisions that matter most: how codes are generated (D1) and 302 versus 301 (D3).

Follows: C4 container view, decision records, Twelve-Factor stateless API, HTTP semantics (RFC 9110)
for redirects, cache-aside (D2), event stream off the critical path (D5), idempotent create (D1), SLOs.

## 1. REQUIREMENTS AND NFRS

```text
 ID  Type   Requirement                           Target or measure
 F1  func   create a short link from a URL         p95 < 300 ms
 F2  func   redirect a code to its long URL        p99 < 50 ms at the origin
 F3  func   optional expiry and click counts       counts may lag up to 1 minute
 N1  avail  redirects almost never fail            99.95% per month (budget about 22 min)
 N2  durab  acknowledged links are never lost      RPO 0 for acknowledged writes
 N3  secur  codes hard to enumerate, abuse limited rate limits, destination scanning
```

Non-goals: editing a link after creation, rich analytics dashboards, custom domains.

Assumptions:
- A1: 100M new links per month.
- A2: 100 redirects per link; 90% of redirects are served from cache.
- A3: peak traffic is 3x the daily average.
- A4: a link record is about 500 bytes and links are kept 5 years.
- A5: one API instance serves about 3,000 redirects per second (to be load tested).

## 2. NAPKIN MATH

```text
 writes    : 100M / (30 x 86,400 s)              = about 40 links/s
             -> trivial for any store; not a design driver
 redirects : 40/s x 100                           = about 4,000/s average, about 12,000/s peak (A3)
             -> cache-first; one database node is not a safe sole read path (N1)
 cache     : 12,000/s x 90% hit (A2)              = about 10,800/s served from memory
             -> the store sees only about 1,200 reads/s at peak
 storage   : 100M x 12 x 5 yr = 6B rows x 500 B   = about 3 TB; x3 replicas = about 9 TB
             -> too large to be comfortable on one node, but simple key-value rows
 hot set   : 1% of 6B = 60M rows x 500 B          = about 30 GB
             -> fits in a small managed cache cluster
 API fleet : ceil(12,000 / (3,000 x 0.7)) + 1     = 7 instances -> 9 across 3 zones (A5)
 egress    : 12,000/s x 0.5 KB                    = about 6 MB/s, under 0.05 Gbit/s
             -> bandwidth is not a concern
```

## 3. ARCHITECTURE (container level)

```text
 Client (browser / app)
    │  GET /Qm4tB8z  ·  POST /links
    ▼
 ┌──────────────────────────────────┐
 │ Load balancer (2+ instances)     │
 └────────────────┬─────────────────┘
                  ▼
 ┌──────────────────────────────────┐  4 ids  ┌────────────────────────────────┐
 │ API servers (stateless, 3 zones) │────────▶│ ID block service (counter, HA) │
 └───┬─────────────┬───────────┬────┘         └────────────────────────────────┘
     │ 1 get       │ 2 on miss │ 3 click event (async)
     ▼             ▼           ▼
 ┌────────┐   ┌────────────┐  ┌───────────────┐       ┌──────────────────────┐
 │ Cache  │   │ KV store   │  │ Event stream  │──────▶│ Count job            │
 │ Redis  │   │ code → url │  └───────────────┘       │ per-link counts      │
 └────────┘   │ 3 replicas │                          └──────────────────────┘
              └────────────┘
```

Numbers on arrows match the redirect flow in section 5. The API reserves blocks of 1M ids from the
ID block service and then counts locally, so creating a link does not call it every time.

## 4. DATA MODEL AND API

```text
 links(code PK, long_url, created_at, expires_at)     access: point lookup by code only
 counts(code PK, clicks)                              written by the count job, read for stats
 POST /links  {url, ttl?}  -> 201 {code}              Idempotency-Key header supported
 GET  /{code}              -> 302 Location | 404 | 410 (expired)
 errors: JSON problem details; 429 with Retry-After when rate limited
```

Consistency: link creation is strongly consistent (read your own write); click counts are
eventually consistent (F3). Expired links answer 410 even if the cache still holds them, because
the cached value carries its expiry time.

## 5. REQUEST FLOWS

Redirect (read path):

```text
 Client              API              Cache           KV store           Stream
    │─ GET /Qm4tB8z ─▶│                 │                 │                 │
    │                 │─── get code ───▶│                 │                 │
    │                 │◀╌ url  (hit) ╌╌╌│                 │                 │
    │                 │──── get code  (only on miss) ────▶│                 │
    │                 │◀╌╌╌╌╌╌╌╌╌╌╌╌╌╌ url ╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌│                 │
    │                 │─ set, TTL 1 h ─▶│                 │                 │
    │                 │─────────────── click event (no wait) ──────────────▶│
    │◀╌╌ 302 + url ╌╌╌│                 │                 │                 │
```

Create (write path): validate the URL and scan the destination; take the next code from the local
id block; shuffle and encode it (D1); write the row with a unique-key condition; return 201. A retry
with the same Idempotency-Key returns the original code.

## 6. DECISIONS

```text
D1  Code generation
    Context   : codes must be unique, short, and hard to enumerate (F1, N3)
    Options   : (a) hash the URL and truncate  (b) counter, shuffled, base62  (c) random code
                with a unique-constraint retry
    Chosen    : (b)
    Because   : (a) collides after roughly sqrt(3.5e12), about 2M links, so every insert needs a
                check and retry; (b) is unique by construction and 62^7 is about 3.5e12, far above
                the 6B rows in A1 and A4
    Gave up   : a counter dependency; mitigated by 1M-id blocks per API instance
    Revisit if: block allocation latency exceeds 5 ms at p99 or writes pass 10x A1 -> use (c)

D2  Cache-aside Redis in front of the key-value store
    Context   : 12,000 redirects/s at peak with a 50 ms p99 target (F2, N1)
    Options   : (a) no cache, scale the store  (b) cache-aside  (c) edge cache of redirects
    Chosen    : (b)
    Because   : A2 gives a 90% hit rate, cutting store reads from 12,000/s to about 1,200/s; links
                are immutable so there is almost nothing to invalidate; (c) would hide clicks (D3)
    Gave up   : a second system to run, and cold-start load on the store if the cache is flushed
    Revisit if: the cache hit rate stays below 80% for a week -> re-check the hot set size

D3  Redirect status code
    Context   : need click analytics and the ability to expire links (F3, N3)
    Options   : (a) 301 permanent  (b) 302 temporary
    Chosen    : (b)
    Because   : browsers cache a 301, so later clicks never reach us and cannot be counted or
                expired; the extra origin load is absorbed by the cache (A2, 90% hit rate)
    Gave up   : browser-side caching; about 10x more requests reach the origin
    Revisit if: analytics leaves scope and links become immutable -> switch to 301

D4  Storage: partitioned key-value store, three replicas
    Context   : 3 TB of simple rows, point lookups only, 99.95% availability (N1, N2)
    Options   : (a) single relational database  (b) sharded relational database
                (c) managed key-value store partitioned by hash of the code
    Chosen    : (c)
    Because   : every query is a lookup by code (section 4), so there are no joins or range scans;
                random codes spread load evenly; replication across zones meets N1 and N2
    Gave up   : ad hoc SQL queries and multi-row transactions
    Revisit if: product needs queries by owner or by date at scale -> add a secondary index store

D5  Click counts through an event stream, off the critical path
    Context   : counting must not slow redirects (F2, F3)
    Options   : (a) increment a counter in the store on every redirect  (b) event stream plus
                batch aggregation
    Chosen    : (b)
    Because   : (a) turns 4,000 reads/s into 4,000 writes/s on the hottest rows (section 2);
                (b) keeps the redirect to one cache read in the common case
    Gave up   : real-time exact counts; they lag by up to a minute (F3)
    Revisit if: a feature needs per-click real-time results -> add a dedicated counter service
```

## 7. FAILURE MODES

Single point of failure pass (redirect path):

```text
Component       Copies     Zones  Failover              Tested          SPOF?  Fix or accepted risk
DNS + CDN       managed    global provider              n/a             no
Load balancer   managed    3      provider              n/a             no
API servers     9          3      health checks         kill test       no
Cache           1+replica  2      replica promotion     failover drill  no     store absorbs misses
KV store        3 replicas 3      quorum                zone drill      no
ID service      2          2      leader election       failover drill  no     blocks cover hours
Region          1          -      none                  -               yes    accepted (N1)
```

Path: `napkin.py chain 99.99 99.9x3 99.99` = 99.98% if one zone of API servers survives, above the
99.95% of N1 (independent failures assumed; the region is the shared risk).

```text
 # Component     Failure          Effect                    Detect              Mitigate
 1 Cache         node down        store load up about 10x   hit-rate alert      replica node, load
                                                                                shedding, retry once
 2 KV store      zone loss        one replica set gone      replica-lag alert   3 zones, quorum
 3 ID service    unavailable      cannot create links       health check        1M-id blocks last
                                  (reads unaffected)                            hours; alert on low
 4 Event stream  slow or down     counts lag               consumer lag alert  no-wait publish;
                                                                                drop after timeout
 5 API instance  slow (GC, load)  p99 rises                 latency SLI         health checks, 2 s
                                                                                timeouts, autoscale
 6 Bad deploy    wrong redirects  users sent to bad URLs    error and 404 rate  canary 5%, auto
                                                                                rollback
 7 Abuse spike   phishing links   domain blocklisted        rate of new links   create limits, scan,
                                                                                takedown tooling
```

Residual risk: a region-wide outage stops the service (N1 is met with 3 zones, not 2 regions).

## 8. SECURITY AND ABUSE

```text
 Threat                      Control
 Enumeration of codes        shuffled ids (D1), 404 negative cache, per-IP limits
 Phishing and malware links  scan destinations at create and again later; takedown tooling; expiry
 Credential or key leakage   workload identity, no stored keys; secrets in a secrets manager
 Injection and SSRF          strict URL parsing; block private address ranges when scanning
 Denial of service           per-IP and per-account limits; WAF rules; shed load early
```

Links are not secrets: anything private needs real access control, not an unguessable code.

## 9. DEPLOYMENT AND CLOUD MAPPING

Hosting model: serverless containers (low operations, scales with load). A team with no platform
engineers should not run Kubernetes for this (no trigger from section 2). Region: one region,
three availability zones; add a second region only if N1 rises above 99.95% or latency demands it.

```text
 Component        AWS                    Azure                  Google Cloud
 API servers      ECS Fargate + ALB      Container Apps         Cloud Run
 Cache            ElastiCache (Redis)    Azure Cache for Redis  Memorystore (Redis)
 KV store         DynamoDB               Cosmos DB (NoSQL)      Bigtable or Firestore
 ID blocks        DynamoDB counter item  Cosmos DB item         Firestore document
 Event stream     Kinesis Data Streams   Event Hubs             Pub/Sub
 Count job        Lambda                 Functions              Cloud Run functions
 Secrets and keys Secrets Manager, KMS   Key Vault              Secret Manager, Cloud KMS
 Edge protection  WAF                    WAF (Front Door)       Cloud Armor
```

Network and identity (AWS): tasks run in private subnets; only the load balancer is public;
DynamoDB reached through a gateway endpoint so traffic avoids the NAT gateway; task roles with
least privilege; no long-lived access keys; audit logging enabled.

Cost drivers (estimate with the AWS pricing calculator; do not trust this list for prices): load
balancer hours and capacity units, container vCPU and memory hours, key-value request charges,
cache node hours, stream shard hours, log volume. Egress and NAT data processing are the usual
surprises; this design avoids both by keeping responses small and using endpoints.

Data protection (3-2-1: three copies, two storage kinds, one in a separate account):

```text
Data class      Store            Backup               Places           RPO    RTO   Tested
Links           KV store         PITR + daily export  3 zones + vault  0 ack  1 h   restore drill
                                 to locked vault      (other account)
Click counts    KV store         daily export         vault            1 day  4 h   rebuild
ID block state  ID service DB    PITR                 2 zones          0      15 m  failover
Config, infra   version control  remote + IaC         2 remotes        0      2 h   rebuild
```

Verify before launch: service quotas (tasks per service, table throughput limits, stream shard
limits) and the published SLA of each chosen service; the composite availability is bounded by
the serial dependencies, so check it against N1.

## 10. OPERATIONS

```text
 SLI   : redirect success rate (non-5xx) and redirect latency measured at the load balancer
 SLO   : 99.95% success per month (N1); p99 < 50 ms at the origin (F2)
 Alert : page when 2% of the monthly error budget burns in one hour; ticket on slow burn
 Watch : cache hit rate, store latency, consumer lag, ID block level, new-link rate by account
 Roll  : canary 5% for 15 minutes, automatic rollback on SLI breach; schema changes expand then
         contract; feature flags for new rules
 Runbook hooks : cache outage, store throttling, ID service down, abuse takedown
```

## 11. CODE SKELETON

Python, framework-neutral. Decision tags link each line to section 6.

```python
# links/ports.py: interfaces the core depends on (testable without real infrastructure)
class LinkStore(Protocol):
    def get(self, code: str, timeout_s: float) -> Optional[Link]: ...
    def put_if_absent(self, link: Link) -> bool: ...        # unique key backstop (D1)

class Cache(Protocol):
    def get(self, code: str) -> Optional[str]: ...
    def set(self, code: str, value: str, ttl_s: int) -> None: ...

class Events(Protocol):
    def publish_nowait(self, event: ClickEvent) -> None: ...  # never blocks the redirect (D5)

# links/redirect.py: D2 cache-aside, D3 302, D5 events off the critical path
def redirect(code: str, cache: Cache, store: LinkStore, events: Events) -> Response:
    if not CODE_RE.fullmatch(code):                    # cheap reject before any I/O (N3)
        return not_found()
    url = cache.get(code)                              # D2: about 1 ms on a hit
    if url is None:
        link = store.get(code, timeout_s=0.05)         # D4: 50 ms budget inside the p99 target
        if link is None or link.expired(now()):
            cache.set(code, NOT_FOUND, ttl_s=60)       # negative cache stops random-code probing
            return gone() if link else not_found()
        url = link.long_url
        cache.set(code, url, ttl_s=3600)               # immutable links: TTL is a safety net
    events.publish_nowait(ClickEvent(code, now()))     # D5
    return redirect_302(url)                           # D3

# links/create.py: D1 code generation with idempotency
def create_link(url: str, key: str, ids: IdBlocks, store: LinkStore, idem: IdemStore) -> Response:
    if (done := idem.get(key)) is not None:            # same Idempotency-Key returns same result
        return created(done)
    validate_and_scan(url)                             # N3: destination scanning
    code = base62(shuffle(ids.next()))                 # D1: unique by construction
    link = Link(code=code, long_url=url, created_at=now())
    if not store.put_if_absent(link):                  # backstop; should never trigger
        raise Conflict(code)
    idem.set(key, code)
    return created(code)
```

Schema (key-value item): `code` (partition key), `long_url`, `created_at`, `expires_at` (TTL
attribute). The counts item is keyed by `code` and written only by the count job.

## 12. EVOLUTION

- 10x reads: add regional caches or edge rules for popular codes; review D3 if analytics moves
  elsewhere.
- 10x writes: revisit D1 block allocation; consider random codes with the unique-key retry.
- Multi-region: only if N1 rises above 99.95% or latency targets demand it; needs a replicated
  store and a conflict-free code allocation scheme (region prefix in the id).
- Open questions for the owner: custom domains, link editing (conflicts with D3 and D2), and
  retention of click data.
