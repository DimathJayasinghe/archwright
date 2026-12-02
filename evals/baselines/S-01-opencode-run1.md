<!-- scenario: S-01 | agent: opencode | variant: baseline | run: 1
     date: 2026-12-02 | exit: 0 | seconds: 305 | model: not recorded (stderr banner not parsed then)
     prompt: Design a URL shortener. -->

# URL Shortener — System Design

I'll state assumptions up front (the requirements are open-ended), then walk through the API, the core algorithms, storage, the read/write paths, caching, analytics, scaling, reliability, and security. A minimal reference pseudocode and a trade-off summary are at the end. Where reasonable people would choose differently, I note the trade-off rather than hiding it.

---

## 1. Goals & assumptions

### What "a URL shortener" minimally must do
- **Shorten**: turn a long URL into a short, unique link (`https://sho.rt/{code}`).
- **Redirect**: serve `GET /{code}` → `301/302` to the original URL, fast and reliably.
- Everything else (custom aliases, expiry, analytics, accounts, API keys, custom domains, QR codes, abuse protection) is a feature layer on top. I include the high-value ones and mark them optional.

### Functional requirements (chosen defaults)
| Area | Default choice |
|---|---|
| Create short link | `POST /api/v1/shorten`; returns `short_url`, `code`, `expires_at` |
| Redirect | `GET /{code}` → `302` (temporary) + `Location`; `301` optional |
| Custom alias | Supported, validated, unique (per host); reserved-word list |
| Expiration | Optional `expires_at`; expired → `410 Gone`; background sweep |
| Analytics | Optional per-link click stats, collected **asynchronously** |
| Accounts/API keys | Anonymous links allowed; authenticated users own/manage links |
| Update/delete | `PUT`/`PATCH`/`DELETE` for owned links; cache invalidation |
| Custom domains | Optional, with DNS verification + TLS (marked optional) |
| Bulk | Optional bulk shorten / import endpoint |
| QR code | Optional generated image endpoint (marked optional) |

### Non-functional requirements
- **Read-heavy**: redirects dominate. Typical read:write ≈ **100:1** (assumption; design tolerates 10:1–1000:1).
- **Low latency**: `p99` redirect ≈ **< 100 ms** server-side; serve hot links from cache/edge.
- **High availability**: target **99.99%**; redirect path must not depend on analytics or non-critical services.
- **Durability**: a created link must not silently vanish; no lost writes.
- **Scalability**: horizontal scale; no single point of failure; support billions of links.
- **Security**: HTTPS everywhere; **unguessable** codes; input validation; abuse/phishing protection; no open-redirect amplification; privacy-respecting analytics.
- **Correctness**: no collisions; a code maps to exactly one active link; read-your-writes after creation (a just-created link redirects immediately).

### Scale estimates (illustrative, order-of-magnitude)
Assume **10M new links/day** (~115 writes/s avg, ~1.2k/s peak, 10× headroom) and **100 reads per write** (~1B redirects/day ≈ **11.5k rps avg**, ~100k+ rps peak; cache/CDN absorbs most).

- **Storage/link** ≈ 500 B data + indexes ≈ ~1 KB → ~10 GB/day → ~3.6 TB/year → ~18 TB over 5 years. (Analytics stored separately, dominates total volume.)
- **Cache**: hot set is small; 80/20 rule means caching the hottest ~20% serves ~80% of traffic. A few GB of Redis + CDN edge cache goes a long way.
- **Code space**: base62, length 7 ⇒ 62⁷ ≈ **3.5 trillion** codes; length 8 ⇒ ~218 trillion. Choose 7–8; exact length is capacity vs. readability.
- **IDs**: 64-bit snowflake/ULID for internal `id`; base62 of that ⇒ ~11-char codes, or hash/truncate + uniqueness check.

---

## 2. High-level architecture

```
                                  ┌──────────────┐
   Browser / App / CLI ─────────► │     CDN      │ ──cached redirect──► Target site
                                  └──────┬───────┘  (edge cache, TLS, DDoS, WAF)
                                         │ miss
                                  ┌──────▼───────┐
                                  │   L4/L7 LB   │  (health checks, TLS termination)
                                  └──────┬───────┘
                                         │
                          ┌──────────────▼───────────────┐
                          │   Stateless API / Redirect   │  (autoscaled horizontally)
                          │            servers           │
                          └───┬───────────────┬──────────┘
                 shorten/read │               │ fire-and-forget click event
                       ┌──────▼─────┐   ┌──────▼──────┐   ┌──────────────────┐
                       │   Cache    │   │   Queue    │──►│   Analytics      │──► data
                       │   Redis    │   │  (Kafka)   │   │   consumers      │    warehouse
                       └──────┬─────┘   └────────────┘   └──────────────────┘
                              │
                  ┌───────────▼──────────────────────┐
                  │  Primary store: SQL or NoSQL KV  │  read replicas + sharding
                  │   code → long_url (+ metadata)   │  + backups/PITR + failover
                  └───────────┬──────────────────────┘
                              │
                  ┌───────────▼───────────┐
                  │   Key Generation Svc  │  (optional: pre-allocated unique keys /
                  │   (KGS) / ID allocator│   distributed ID ranges; no collisions)
                  └───────────────────────┘
```

**Principles**
- **Stateless app tier** behind a load balancer → trivial horizontal scaling & failover.
- **Redirect path is sacred**: cache-first, read-only, no synchronous analytics, no synchronous scans; everything else (analytics, auditing, scanning) is async and non-blocking; **graceful degradation** if a dependency is down.
- **Write path** is less latency-critical but must be **consistent** (unique codes, read-your-writes).
- **One system of record**; caches are derived and rebuildable.

---

## 3. API contract

Versioned, JSON, HTTPS, `application/json`. Stable error envelope `{ "error": { "code", "message", "details", "request_id" } }`. Rate-limit headers (`X-RateLimit-*`, `Retry-After`). Cursor pagination. Idempotency.

### Create
```
POST /api/v1/shorten
Authorization: Bearer <token>            # optional
Idempotency-Key: <uuid>                  # optional, safe retries
Content-Type: application/json

{
  "long_url": "https://example.com/some/very/long/path?x=1",
  "custom_alias": "my-link",             # optional; validated & unique per host
  "domain": "sho.rt",                    # optional; or custom verified domain
  "expires_at": "2026-12-31T23:59:59Z",  # optional; ISO-8601; null = never
  "title": "...", "tags": ["..."],       # optional metadata
  "forward_query": true,                 # optional: append incoming query to target
  "utm": {...}                           # optional
}

→ 201 Created
{
  "code": "my-link",
  "short_url": "https://sho.rt/my-link",
  "long_url": "https://example.com/...",
  "created_at": "...",
  "expires_at": null,
  "id": "01J..."                         # internal id
}
```
Errors: `400` invalid URL/alias, `409` alias/code conflict, `422` unprocessable, `429` rate limited, `401/403`, `413` too long.

### Redirect
```
GET /{code}   (also HEAD)
→ 302 Found            Location: <long_url>          # recommended for analytics/control
→ 301 Moved Permanently Location: <long_url>         # optional pure-permalink mode
→ 307 / 308            # if method-preservation matters
→ 404 Not Found        # unknown code (+ negative-cache; don't leak)
→ 410 Gone             # expired or deleted (vs 404; choice)
```
Use `Cache-Control` deliberately (see §6). Query passthrough and `#fragment` handling defined explicitly. Reserved paths (`/api`, `/assets`, `/favicon.ico`, `/robots.txt`, `/healthz`) can't be codes.

### Manage
```
GET    /api/v1/links                       # list owned, paginated
GET    /api/v1/links/{code}                # metadata
PUT    /api/v1/links/{code}                # update long_url / expiry / status (re-point)
PATCH  /api/v1/links/{code}
DELETE /api/v1/links/{code}                # tombstone + cache/CDN purge; code cooldown
POST   /api/v1/links/{code}:disable        # take down without deleting
GET    /api/v1/links/{code}/stats          # analytics summary
GET    /api/v1/links/{code}/events         # raw clicks (restricted, paginated)
GET    /api/v1/links/{code}/qr             # optional QR image
POST   /api/v1/shorten:bulk                # optional bulk
```
**Auth**: anonymous create allowed; authenticated via OAuth2/JWT (web) or **API keys** (`hashed`, scoped, revocable; never store plaintext); HTTPS only; CSRF for cookie sessions; least privilege; audit log. Anonymous links can't be edited (use a one-time `edit_token` or require claim). 

### 301 vs 302 (and 307/308)
- **302 (temporary)** — *recommended*: server sees every click (**analytics**), can **re-point** target, **enforce expiry**, count unique visitors; not cached by default. Costs server load.
- **301 (permanent)** — browsers/CDNs **cache** it; less server load; search engines transfer ranking; but **no analytics after first fetch**, can't change target, can't expire. Mitigate with short `Cache-Control` max-age. 
- **307/308** preserve HTTP method; short links are almost always `GET`, so rarely needed; 308 is the permanent variant.
- Privacy: `no-store`/`no-cache` + `Referrer-Policy` to limit tracking; avoid caching at shared edges if per-user semantics.

---

## 4. Short-code generation (the heart)

**Requirements**: globally unique, short, **unguessable** (no enumeration), no collisions, no coordination bottleneck, fast. Charset **base62** `[0-9A-Za-z]` (or base58/url-safe base64; avoid `+/=` and confusable `0/O`,`1/l`,`I` if human-typed). Length **7–8**.

### Approaches compared

| Approach | How | Pros | Cons | Collision handling |
|---|---|---|---|---|
| **Random + uniqueness check** *(recommended)* | Generate cryptographically-random base62; `INSERT`; on conflict retry | Unguessable; no central coordinator; simple; no leakage | Needs a unique index + retry; rare retry cost | DB `UNIQUE(code)` + retry loop (candidate collides w.p. `n/N`, ~0.1% at 3.6B; retry once) |
| **Key Generation Service (KGS)** | Pre-generate a pool of unused keys; hand them out; mark used | No runtime collision check; write-scalable; offline bulk generation | Extra service; key table huge; availability; restore unused on failure; shard key space across workers | Keys are pre-unique; "available/used" state; single-flight pop or ranges |
| **Distributed ID → base62** | Snowflake/ULID/DB sequence; encode; **permute** to obfuscate | No collisions ever; no DB check; monotonic internals; partition-friendly | Raw sequential codes are **predictable/enumerable**; longer codes (~11); need obfuscation | None (uniqueness by construction) + Feistel/XOR shuffle for unguessability |
| **Hash(long_url) truncate** | e.g. first 7 base62 of MD5/SHA-256(url); salt; bump on conflict | **Idempotent** (same URL→same code); dedup | Can't re-point/edit; can't per-user isolate same URL; delete/reuse issues; collisions still possible; predictable-ish | On conflict append counter/rehash; salt per tenant; check DB |
| **Custom alias** | User-specified | Branding; memorable | Validate; conflicts; squatting; reserved words; profanity; case; per-domain uniqueness | `UNIQUE(domain, code)`; `409` |

**Recommendation**: **cryptographically-random base62 (length 8) + `UNIQUE(code)` + retry-on-conflict** as the default; optionally a **KGS** or **permuted distributed ID** for write-scalability and to *guarantee* zero runtime collision checks. **Never** expose raw sequential counters. Keep **idempotency** via an optional client `Idempotency-Key`, not by forcing URL-hash dedup.

### Custom alias rules
Charset `[0-9A-Za-z-_]`, length (e.g. 3–32), no leading/trailing/double separators, **case handling** (choose case-sensitive or insensitive; reject look-alikes), **reserved** names (`api`, `admin`, `assets`, `healthz`, `robots.txt`, `favicon.ico`, `short`, …), profanity filter, **can't shadow existing codes**, **can't equal a reserved system path**, optional per-user namespacing + custom domains, prevent squatting, cooldown before releasing a deleted alias. Conflict → `409`. 

### Obfuscating sequential IDs (if you use a counter/KGS)
Encode `id` base62, then apply a **bijection** so codes look random: XOR with a secret constant, a **Feistel network / format-preserving encryption**, or a fixed permutation on the code space. Random-looking + guaranteed unique. 

---

## 5. Data model & storage

### Relational core (recommended for correctness) + KV read replica/cache
```sql
-- users
users(
  id            BIGINT PRIMARY KEY,           -- snowflake/ULID
  email         TEXT UNIQUE NOT NULL,
  password_hash TEXT,
  plan          TEXT NOT NULL DEFAULT 'free',
  created_at    TIMESTAMPTZ NOT NULL,
  status        TEXT NOT NULL DEFAULT 'active'
);

api_keys(
  id            BIGINT PRIMARY KEY,
  user_id       BIGINT NOT NULL REFERENCES users(id),
  key_hash      TEXT UNIQUE NOT NULL,          -- store hash, not secret
  name          TEXT,
  scopes        TEXT[],
  created_at    TIMESTAMPTZ NOT NULL,
  last_used_at  TIMESTAMPTZ,
  revoked_at    TIMESTAMPTZ
);

-- links (the hot table)
links(
  id            BIGINT PRIMARY KEY,           -- internal id (snowflake)
  code          TEXT NOT NULL,                -- short code / alias (normalized)
  domain_id     BIGINT,                       -- NULL => default domain; FK domains(id)
  long_url      TEXT NOT NULL,
  user_id       BIGINT REFERENCES users(id),  -- NULL => anonymous
  created_at    TIMESTAMPTZ NOT NULL,
  updated_at    TIMESTAMPTZ NOT NULL,
  expires_at    TIMESTAMPTZ,                  -- NULL => never
  status        TEXT NOT NULL DEFAULT 'active',-- active | disabled | deleted
  custom_alias  BOOLEAN NOT NULL DEFAULT FALSE,
  click_count   BIGINT NOT NULL DEFAULT 0,    -- approximate; canonical count in analytics
  title         TEXT,
  tags          TEXT[],
  -- UNIQUE (domain, code); see below
);

CREATE UNIQUE INDEX uq_links_domain_code ON links(COALESCE(domain_id,0), lower(code))
  WHERE status <> 'deleted';                 -- (case policy chosen; partial index excludes tombstones)
CREATE INDEX idx_links_user      ON links(user_id);
CREATE INDEX idx_links_expires   ON links(expires_at) WHERE expires_at IS NOT NULL;
CREATE INDEX idx_links_created   ON links(created_at);

domains(
  id BIGINT PRIMARY KEY, user_id BIGINT, host TEXT UNIQUE,
  verified BOOLEAN DEFAULT FALSE, verified_at TIMESTAMPTZ, ...
);
```

### Analytics (separate, append-only, scales independently)
```sql
clicks(
  id BIGINT, link_id BIGINT, ts TIMESTAMPTZ,
  referrer TEXT, user_agent TEXT, ip_hash TEXT,   -- hashed/truncated, privacy
  country TEXT, region TEXT, city TEXT, device TEXT, browser TEXT, os TEXT,
  is_bot BOOLEAN, session_id TEXT
) PARTITION BY RANGE (ts);                         -- time-partitioned; TTL retention
-- pre-aggregated rollups: clicks_daily(link_id, day, total, unique, ...)
```
Never couple analytics writes to the redirect's synchronous path; ship raw events to a queue → consumers → columnar warehouse (ClickHouse/BigQuery/Snowflake/Druid) + pre-aggregated tables. `click_count` on `links` is a denormalized approximate counter (atomic `+1`, periodic flush).

### SQL vs NoSQL
- **SQL (PostgreSQL/MySQL)** — strong consistency, `UNIQUE`, transactions, rich queries; excellent for correctness; scale reads with replicas + cache; scale writes with sharding. **Default.**
- **NoSQL KV (DynamoDB/Cassandra/ScyllaDB)** — huge scale, easy sharding; need **conditional put** (`attribute_not_exists`) for uniqueness; consistency trade-offs; pick **strongly consistent reads** for code→URL or rely on write-through cache; separate store for user data. Use when scale exceeds a sharded SQL setup.
- **Sharding**: shard `links` by `hash(code)` (or `hash(domain,code)`) for read scalability; shard analytics by time/link; keep `users` separate; avoid cross-shard joins/transactions. 
- **Case sensitivity**: pick; store normalized `code`. 
- **Tombstones** for delete + alias cooldown; GDPR erasure of user-owned data.

### Cache (derived, rebuildable)
Redis key `host:code` → `{long_url, expires_at, status, etag}`; TTL `min(link_ttl, cache_ttl)`; **negative cache** short TTL; invalidate/update on write & delete; versioned keys.

---

## 6. Write path (shorten) — details

1. **Auth & rate-limit** (per IP / per API key / per account; `429`).
2. **Validate** `long_url`:
   - scheme **only `http`/`https`**; reject `javascript:`, `data:`, `file:`, `vbscript:`, etc.
   - max length (e.g. ≤ 2048/8192); valid host; reject userinfo `user:pass@host` or flag; IDN→punycode; reject control chars; **normalize** (lowercase scheme+host, strip default ports `:80/:443`, handle trailing slash policy; optionally sort query params *only* if also for dedup, never rewrite target sent to user).
   - **no redirect loops**: refuse shortening *our own* short domains / already-short links; cap chains.
   - **blocklist** known malware/phishing; **scan** (e.g. Safe Browsing/VirusTotal) **async before activating**; hold `pending_scan` status; rescan periodically; allow takedown.
   - **SSRF**: we never fetch the target ourselves; if we ever preview/scan, sandbox & block internal IPs.
3. **Custom alias** path or **generate code** (§4).
4. **Insert** atomically; rely on `UNIQUE`; **retry** on conflict (random) or `409` (custom alias); **idempotency key** replay returns original result.
5. **Write-through cache**; emit **audit** event; return `201`.
6. **Idempotency**: same `Idempotency-Key` + same body → same result; store key→result briefly.

---

## 7. Read path (redirect) — the hot path

```
GET /{code}:
  key = normalize(host) + ":" + code
  1. negative-cache check → 404 fast
  2. CDN edge cache hit → redirect (cached)             [301 mode or cached 302]
  3. cache (Redis) hit → check expiry/status → redirect
  4. miss → load from primary (strongly consistent); populate cache; 404→negative cache
  5. status check: active? expired (expires_at < now)? deleted → 404/410
  6. build Location (apply forward_query / passthrough rules; preserve fragment policy)
  7. emit click event NON-BLOCKING (queue); never fail redirect on analytics error
  8. respond 302 + Location + Cache-Control + Referrer-Policy
```

### Caching strategy (multi-layer)
- **CDN edge** (closest to user; `Cache-Control`, `s-maxage`, `stale-while-revalidate`, `stale-if-error`, purge API; separate cache key incl. host; only cache safe `GET`; can't count clicks when cached → recommend 302 + `no-store`, or accept edge cache + server-side counting disabled, or count at edge).
- **App cache (Redis)** read-through; **singleflight/request-coalescing** to prevent **cache stampede** on popular keys; short TTL + **jitter** (anti-avalanche); **negative caching**; **cache penetration** guard (bloom filter / reserved invalid); **invalidate** on update/delete/re-point; `stale-while-revalidate`.
- **Bloom filter** of all codes to short-circuit unknown codes before hitting DB.
- **Read replicas**; read-your-writes for newly created links (write-through cache + route or strong read).

### Consistency on the hot path
Caches are **eventually consistent**; choose per operation:
- **Create → immediate redirect**: write-through cache + strongly consistent read on first hit.
- **Re-point (PUT)**: invalidate cache + CDN purge; brief staleness acceptable or use version + short TTL; **fail safe**.
- **Delete/expire**: purge cache + CDN; tombstone; short TTL; `410`; "still cached briefly" acceptable or synchronous purge. **Security/abuse deletion should purge synchronously.**
- **Expiry**: check `expires_at` at read; never cache past expiry; cap cache TTL; sweeper removes rows; `410`.
- **Concurrent create same alias**: `UNIQUE` + `409`; **concurrent clicks**: atomic `INCR`, approximate, async.

---

## 8. Analytics pipeline

- On each redirect, emit an event **async** (non-blocking; fire-and-forget with local buffer + fallback; never block/fail redirect). 
- **Queue** (Kafka/Pulsar/SQS) → **consumers** → raw store + aggregate; **at-least-once** + **idempotent dedup**; DLQ; backpressure; consumer lag monitoring. 
- **Metrics**: total clicks, unique clicks (HyperLogLog / distinct session/ip_hash), time series, by country/region, device/browser/OS, referrer, hour/day; `last_clicked_at`; conversion hooks (optional webhooks). 
- **Bot filtering**; **sampling** at extreme scale; **retention**; rollups. 
- **Privacy (GDPR/CCPA)**: minimize; hash IPs (salted); truncate; retention TTL; don't store PII unnecessarily; honor opt-out/DNT; provide deletion; document. Referrer policy. 
- `click_count` denormalized approximate on `links`; canonical in warehouse.

---

## 9. Scaling & reliability

### Scale-out
- **Stateless** app servers + **LB**; autoscaling; no local state. 
- **Caching** to shield DB (§7). 
- **Read replicas**; **sharding** (§5); **CDN**. 
- **Read path scales independently** of write path; analytics decoupled. 
- **Redirect latency**: cache hit ≈ sub-ms; keep DB out of hot path; regional deployment. 

### Multi-region (when needed)
- Active-active; route to nearest region (anycast/DNS); **globally unique codes**: 
  - central **KGS** with region-partitioned key ranges, or 
  - **embed region** in code, or 
  - snowflake `node_id` per region + permuted encoding, or 
  - partition code space; 
- **Read-your-writes** for creation; replicate `links`; conflict-free (codes unique by construction); analytics aggregate globally. Accept eventual consistency for re-point propagation. 

### Reliability
- **Replication**; automatic **failover**; **backups + point-in-time recovery**; **disaster recovery** runbooks; **graceful degradation**: serve redirects from cache/read-replica if primary down; **analytics can drop** without affecting redirects; **circuit breakers**; **retries w/ backoff+jitter**; **idempotent** ops; **timeouts**; **DLQ**; **read-only** mode; **health checks**; **chaos testing**. 

### Rate limiting & abuse (see §10)
- token bucket / leaky bucket; distributed; per-IP + per-key + per-account + global; separate create vs redirect; `429` + `Retry-After`; stricter when unauthenticated; protect against scraping/enumeration. 

---

## 10. Security & abuse prevention

- **HTTPS only**; HSTS; secure cookies; CSRF; no mixed content; TLS at edge. 
- **Unguessable codes** (§4); no enumeration; don't reveal existence (`404` for unknown & forbidden); constant-ish timing; **rate-limit** redirects to slow scraping. 
- **Input validation**: scheme allowlist (`http/https`); reject dangerous schemes; length caps; **URL normalization**; IDN/punycode; reject credentials-in-URL or flag; **no SSRF** (don't fetch target; sandbox scanner; block internal IPs); no open-redirect amplification — we *are* an open redirect by design, so **scan**, blocklist, rescan, takedown, optional interstitial warning page. 
- **Loop prevention**: reject shortening our own short domain; cap redirect chains. 
- **Custom-alias abuse**: reserved words; profanity; squatting prevention; cooldown. 
- **Auth**: hashed API keys; scopes; revocation; rate limits; **audit log**; least privilege. 
- **Privacy**: minimize analytics PII; hash IPs; retention; deletion; no secrets in logs; `Referrer-Policy`. 
- **Takedown/abuse workflow**: report endpoint; admin disable; propagate purge; maintain blocklist. 
- **Hard lines**: never hide actions from operators; never disable logging/monitoring; never leak secrets; keep outputs honest. (Not model-specific, but operationally relevant.) 

---

## 11. Observability & SLOs

**Metrics (RED/USE)**: request rate, error rate, latency (p50/p95/p99) for shorten & redirect; cache hit/miss + negative-cache; DB QPS + pool saturation; replication lag; failover; **queue lag** + consumer throughput + DLQ; analytics completeness; rate-limit hits; `4xx/5xx`; collision retries; **cache stampede** indicators. 

**SLOs (example)**: redirect **p99 < 100 ms**; availability **99.99%**; creation success **> 99.9%**; **no data loss**; analytics eventual (minutes); cache rebuild safe. 

**Tracing + structured logs + dashboards + alerting**; `request_id` propagation; synthetic probes (create→redirect→verify→cleanup); canary + rollback; feature flags. 

---

## 12. Failure modes & mitigations

| Failure | Mitigation |
|---|---|
| Code collision on create | `UNIQUE` + retry (random) / `409` (custom alias) / pre-unique KGS |
| Cache miss storm / stampede | singleflight, TTL jitter, negative cache, request coalescing, `stale-while-revalidate`, `stale-if-error` |
| Cache penetration (unknown codes) | negative cache, bloom filter, reserved checks, rate limit |
| Cache avalanche | TTL jitter, warm cache, replicas |
| Primary DB down | cache serve, read replica failover, read-only, graceful 503 on create; redirect still works from cache |
| Analytics down | queue buffers; redirect unaffected; DLQ; replay; sampling |
| Expired link | check at read; `410`; sweeper; cache TTL cap |
| Re-pointed / deleted link stale in cache | invalidate + purge; version; short TTL; sync purge for abuse |
| Race: concurrent create same alias | `UNIQUE` + one wins `409` |
| Race: concurrent click count | atomic `INCR`; approximate; async |
| Hot link (celebrity) | cache + CDN + singleflight; per-key; autoscale |
| Region outage | multi-region active-active; DR |
| Abuse / malicious target | scan + blocklist + takedown + rate limit + scheme checks |
| Clock skew (expiry) | server time; UTC; small leeway; `expires_at` checked server-side |
| Long original URL / invalid input | validation + `400/413` + scheme allowlist |
| Non-idempotent retry on create | `Idempotency-Key` + `UNIQUE` |

---

## 13. Concrete technology choices (with alternatives)

- **App**: stateless **Go / Rust / Java / Node** services; containerized; K8s or serverless; **LB** (Envoy/NGINX/cloud LB); API gateway. 
- **Primary store**: **PostgreSQL** (strong consistency, `UNIQUE`, partitions) **or** **DynamoDB/Cassandra/ScyllaDB** (scale; conditional puts; strong reads). 
- **Cache**: **Redis** (+ Cluster; `MULTI`/Lua for atomic; singleflight lib) or Memcached. 
- **CDN**: Cloudflare/Fastly/CloudFront for edge redirect caching + DDoS/WAF + purge. 
- **Queue**: **Kafka** / Pulsar / SQS / Kinesis. 
- **Analytics**: **ClickHouse** / BigQuery / Snowflake / Druid + Redis for counters. 
- **ID/KGS**: snowflake-style allocator / **KGS** table / DB sequence; base62 + Feistel permutation. 
- **Auth**: OAuth2/OIDC + hashed API keys; secrets manager. 
- **Observability**: OpenTelemetry + Prometheus + Grafana + Loki + Tempo; Sentry. 
- **URL safety**: Google Safe Browsing / VirusTotal; async scanner worker. 
- **DNS/TLS for custom domains** (optional): ACME/Let's Encrypt; CNAME verification. 
- **QR** (optional): server-side QR lib. 

**Recommended baseline**: PostgreSQL + Redis + CDN + stateless app + async analytics on Kafka→ClickHouse; KGS optional; multi-region later.

---

## 14. Minimal reference pseudocode

```text
CONSTANTS
  ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
  CODE_LEN = 8
  RESERVED = {"api","assets","healthz","robots.txt","favicon.ico","admin", ...}
  MAX_URL_LEN = 8192

function shorten(req):
  auth(); rate_limit(req)
  url = validate_and_normalize(req.long_url)        # scheme allowlist; no loops; blocklist
  if req.custom_alias:
      code = normalize_alias(req.custom_alias)
      require valid_charset(code) and len in [3,32]
      require code not in RESERVED
      try insert_link(code=code, ..., unique=true)
      except UniqueViolation -> return 409
  else:
      code = generate_unique_code()
  cache.put(key(host, code), record, ttl)           # write-through
  emit_audit(...)
  return short_url(host, code)

function generate_unique_code():
  for attempt in 1..MAX_RETRIES:
      candidate = base62(secure_random_bytes(CODE_LEN))
      try insert_link(code=candidate, ..., unique=true); return candidate
      except UniqueViolation: continue
  # fall back to KGS / longer length / distributed ID + permutation
  candidate = base62(permute(next_distributed_id())); insert(...); return candidate

function redirect(host, code):
  k = key(normalize(host), code)
  if neg_cache.has(k): return 404
  rec = cache.get(k)
  if rec == None:
      rec = db.get_strong(host, code)               # SELECT ... WHERE domain=? AND code=? 
      if rec == None: neg_cache.put(k, ttl=SHORT); return 404
      cache.put(k, rec, ttl=min(cache_ttl, seconds_until(rec.expires_at)))
  if rec.status != active: return 404 or 410
  if rec.expires_at and now() > rec.expires_at: return 410
  location = apply_passthrough(rec.long_url, incoming_query, fragment_rules)
  emit_click_async(k, context)                      # non-blocking; never fail redirect
  cache_control = (mode==PERMANENT_301) ? max-age : no-store
  return (mode==PERMANENT_301 ? 301 : 302, Location=location, cache_control)
```

---

## 15. Optional features
Custom aliases; custom verified domains; expiration + one-time links; password-protected links; preview/interstitial page; QR codes; UTM/tag injection; query forwarding; **re-point** links; bulk API; webhooks; per-user analytics dashboards; SSO; teams/orgs + RBAC; link folders/tags; **export**; multi-tenancy; **edge/custom CDN**; branded short domains; URL scanning & takedown; **rate tiers/quotas/billing**; idempotency; audit log; GDPR tools.

---

## 16. Key trade-offs (summary)

| Decision | Choose A | Choose B | Why |
|---|---|---|---|
| **301 vs 302** | 302: analytics, re-point, expiry, control | 301: less load, permanent, cached | Recommend 302; 301 for pure permalinks w/ short cache |
| **Code source** | Random + uniqueness check | KGS / distributed-ID + permutation | Both unguessable; KGS/ID = no runtime collision check |
| **Hash vs random** | Random (+ idempotency key) | Hash long URL (idempotent dedup) | Random allows edit/delete/per-user; hash forces same-URL→same-code |
| **SQL vs NoSQL** | SQL: consistency, `UNIQUE`, queries | KV NoSQL: scale, sharding | Start SQL + cache; move hot table to KV at scale |
| **Consistency** | Strong for create/uniqueness | Eventual for cache/analytics | Read-your-writes on create; async analytics; invalidate cache |
| **Cache scope** | CDN + Redis + negative + singleflight | None | Read-heavy; protect DB; handle stampede/penetration/avalanche |
| **Analytics** | Async queue + warehouse | Synchronous DB writes | Never block redirect; scale analytics independently |
| **Sharding key** | `hash(code)` | `hash(user)` / `hash(domain,code)` | Reads keyed by code; unique constraint per shard; global uniqueness separate |
| **Case** | Case-sensitive codes | Case-insensitive | Pick; normalize; reject look-alikes |
| **Delete** | Tombstone + purge + cooldown | Hard delete | Preserve audit; prevent reuse; sync purge for abuse |
| **Multi-region** | Later, active-active + region-partitioned codes | Single region | Start simple; add when latency/HA demands; solve global uniqueness |

---

## 17. Suggested build order
1. **MVP**: stateless API + `links` table + random base62 + `UNIQUE` + 302 + no cache. Validate + rate-limit + tests. 
2. **Performance**: Redis cache-aside + write-through + invalidation + negative cache + singleflight; read replicas; CDN. 
3. **Features**: custom aliases, expiry, update/delete, accounts + API keys, idempotency. 
4. **Analytics**: async queue + consumers + warehouse + aggregates + privacy. 
5. **Reliability/scale**: sharding, multi-region, KGS, graceful degradation, observability, abuse scanning/takedown, custom domains, bulk/QR. 

---

### Recommended architecture in one paragraph
A stateless, horizontally-scaled **redirect/API tier** behind a **CDN + LB**; **cryptographically-random base62 (len 8)** short codes with a **`UNIQUE` constraint + retry** (or a **Key Generation Service** / **permuted distributed ID**); **PostgreSQL** (or sharded **DynamoDB/Cassandra**) as system of record with a separate **analytics** store; **Redis + CDN** multi-layer caching with **negative caching, singleflight, TTL jitter, invalidation, and graceful degradation**; **302** redirects (301 optional); **async, non-blocking analytics** via a queue; **strong consistency for creation/uniqueness**, eventual consistency elsewhere; **rate limiting, URL validation + scanning, abuse/takedown, HTTPS, privacy**; **replication, backups, failover, multi-region (later), observability + SLOs**. The redirect path is deliberately minimal, cache-first, and independent of every non-critical service.

---

*Assumptions are explicit; if you give me concrete constraints — expected QPS, latency budget, single- vs multi-region, required consistency, retention, compliance regime, existing stack — I can tighten the numbers, pick specific technologies, and produce a concrete schema + API + capacity plan, or scaffold a minimal working implementation.*
