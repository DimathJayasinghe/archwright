<!-- scenario: S-01 | agent: codex | variant: skill | run: 3
     date: 2026-12-02 | exit: 0 | seconds: 119
     prompt: Design a URL shortener. -->

Mode: Greenfield design. Depth: standard. Platform: cloud-neutral.

Build a service that creates short links and redirects visitors to their destinations.
Start with a stateless application and a managed PostgreSQL database.
Use random codes with enforced uniqueness; add caching when measurements justify it.

**1. REQUIREMENTS AND NFRS**

These are proposed targets, since scale and product constraints weren’t specified.

```text
ID  Requirement                  Target
F1  Create a short link           Authenticated creation; optional expiration
F2  Resolve a short link          HTTP redirect; immediately usable after creation
F3  Disable a link                Owner/admin action; effective on subsequent lookups
N1  Availability                  99.9% successful redirects per month
N2  Latency                       Origin p99 < 100 ms; creation p95 < 300 ms
N3  Durability                    No acknowledged-write loss during a single-zone failure
N4  Abuse protection              Creation quotas, takedowns, destination validation
```

Assumptions: **A1:** 1 million new links and 100 million redirects per month. **A2:** peak traffic is 3× average. **A3:** retain mappings for three years; budget 1 KB per mapping including indexes. **A4:** one region, a small team, and no existing stack.

Non-goals: custom domains, editable destinations, detailed click analytics, and automatic regional failover.

**2. NAPKIN MATH**

Using a 30-day month and decimal storage units:

```text
Creates      1M / 2,592,000 seconds          ≈ 0.39/s average; 1.2/s peak
Redirects    100M / 2,592,000 seconds        ≈ 39/s average; 116/s peak
Storage      1M × 36 months × 1 KB          ≈ 36 GB primary data and indexes
Replication  36 GB × 2 database copies      ≈ 72 GB, excluding backups and WAL
Egress       100M × assumed 1 KB response   ≈ 100 GB/month, excluding TLS overhead
Error budget 30 days × 0.001                ≈ 43 minutes/month
```

This is a modest workload. Start with one database primary and a synchronous standby; benchmark before adding a cache or shards.

**3. ARCHITECTURE**

The core access patterns are a lookup by code, an insertion with uniqueness checks, and an authorized disable operation.

```text
┌────────────────────────────────────┐
│ Browser / API client               │
└────────────────────────────────────┘
         │ 1. HTTPS request (sync)
         ▼
┌────────────────────────────────────┐
│ Managed load balancer              │
└────────────────────────────────────┘
         │ 2. Route request (sync)
         ▼
┌────────────────────────────────────┐
│ Stateless application, two zones   │
│ Create / redirect / disable        │
└────────────────────────────────────┘
         │ 3. Lookup or transaction (sync)
         ▼
┌────────────────────────────────────┐
│ PostgreSQL primary                 │
└────────────────────────────────────┘
         │ 4. Durable replication (sync)
         ▼
┌────────────────────────────────────┐
│ PostgreSQL standby, separate zone  │
└────────────────────────────────────┘
```

Use a modular monolith: one deployable application, with separate modules for links, authentication, and abuse controls.

**4. DATA MODEL AND API**

```sql
CREATE TABLE links (
    code        varchar(10) COLLATE "C" PRIMARY KEY,
    owner_id    uuid NOT NULL,
    destination text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    expires_at  timestamptz,
    disabled_at timestamptz
);

CREATE TABLE idempotency (
    owner_id     uuid NOT NULL,
    request_key  text NOT NULL,
    request_hash text NOT NULL,
    code         varchar(10) NOT NULL REFERENCES links(code),
    expires_at   timestamptz NOT NULL,
    PRIMARY KEY (owner_id, request_key)
);
```

The code is case-sensitive. Never reuse expired or disabled codes: retain a small tombstone if the destination is deleted.

```text
POST   /v1/links       {url, expires_at?} → 201 {code, short_url}
GET    /{code}                           → 302 Location
HEAD   /{code}                           → same headers, no body
DELETE /v1/links/{code}                  → 204, owner/admin only

404 unknown code    410 expired/disabled    429 quota exceeded
409 idempotency key reused with a different request
503 temporary dependency failure
```

Read redirects from the primary to avoid replica lag after creation or disabling. Commit the link and idempotency record together. Concurrent retries with the same owner/key return the same result; retain keys for a proposed 24 hours.

Database constraints enforce uniqueness under concurrency. [PostgreSQL constraints](https://www.postgresql.org/docs/15/ddl-constraints.html)

**5. REQUEST FLOWS**

```text
Create — synchronous
Client ── POST + idempotency key ──▶ Application
Application ── authenticate, validate, apply quota ──▶ Handler
Handler ── insert link + idempotency record atomically ──▶ Database
Database ── durable commit ──▶ Handler
Application ── 201 + short URL ──▶ Client

Redirect — synchronous
Browser ── GET /code ──▶ Application
Application ── primary-key lookup ──▶ Database
Database ── mapping or missing ──▶ Application
Application ── check disabled/expiry; 302 or 404/410 ──▶ Browser
```

No asynchronous dependency is required for the core product.

**6. DECISIONS**

```text
D1  Application and hosting
    Context   : Small team, modest peak traffic (A1, A2, A4)
    Options   : (a) modular monolith  (b) independently deployed microservices
    Chosen    : (a), on managed containers
    Because   : 116 peak redirects/s does not require independent service scaling
    Gave up   : Independent deployments for individual modules
    Revisit if: Separate teams need independent release schedules -> split ownership boundaries

D2  Durable storage
    Context   : Unique codes, atomic retries, immediate visibility (F2, F3, N3)
    Options   : (a) PostgreSQL with synchronous standby  (b) distributed key-value store
    Chosen    : (a)
    Because   : About 36 GB and 1.2 peak creates/s fit a simple transactional design
    Gave up   : Built-in horizontal write distribution; failover can interrupt requests
    Revisit if: Measured capacity remains insufficient after tuning -> partition by code

D3  Public codes
    Context   : Short identifiers without a separate allocator (F1)
    Options   : (a) sequential ID encoded as base62  (b) random base62 + unique constraint
    Chosen    : (b), 10 characters from a cryptographically secure generator
    Because   : 62^10 ≈ 8.4e17 possibilities; 36M stored codes occupy ≈ 4.3e-11
    Gave up   : Longer codes and occasional collision retries
    Revisit if: Product requires shorter codes -> recalculate collision and enumeration risks

D4  Redirect and caching policy
    Context   : Expiration and disabling must remain enforceable (F1, F3)
    Options   : (a) 301 with client caching  (b) 302 with Cache-Control: no-store
    Chosen    : (b), initially with direct database reads
    Because   : F3 requires fresh status; A2 gives only 116 peak reads/s
    Gave up   : Every redirect reaches the application and database
    Revisit if: Load tests miss N2 -> add cache with an agreed revocation-staleness bound
```

Random generation does **not** guarantee uniqueness: insertion must reject collisions and retry, with a bounded attempt count.

`302` alone is insufficient as a cache policy; explicitly send `Cache-Control: no-store`, including on missing/expired responses. [HTTP cache controls](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Cache-Control)

**7. FAILURE MODES**

```text
Risk Component   Failure           Detection         Mitigation                Residual
R1   Application Node/zone down    Health checks     Replicas across zones     In-flight failures
R2   Database    Primary down      Connection errors Managed failover          Brief interruption
R3   Database    Slow/overloaded   Query p99, pool   Deadlines, bounded pool   Some 503 responses
R4   Application Wrong mapping    Synthetic probes Canary, rollback, audit   Wrong redirects
R5   Public edge Traffic flood    Rate/error spikes Limits, request shedding  Legitimate throttling
R6   Region      Entire outage    External probes   Restore tested backups    Recovery delay/loss
```

Do not translate database timeouts into `404`. Return `503`; otherwise clients receive a false “missing link” result.

**8. SECURITY AND ABUSE**

- Require authentication and ownership checks for creation and disabling; redirects are public.
- Accept only parsed `http` and `https` URLs; reject embedded credentials, control characters, and excessive length. Proposed maximum: 8 KB.
- Apply account quotas and IP-based abuse limits. Provide a report-and-takedown workflow.
- Do not fetch destinations in the redirect path. Any future scanner needs isolated egress and checks against private addresses after DNS resolution and every redirect.
- Use TLS, parameterized SQL, restricted database credentials, and managed secrets. Avoid logging full destinations, which may contain tokens.
- Treat short links as public identifiers, not access credentials.

**9. DEPLOYMENT AND CLOUD MAPPING**

Use managed containers with at least two running instances across zones, private database access, infrastructure as code, and workload identities.

```text
Component    AWS                    Azure                       Google Cloud
Application ECS Fargate + ALB       Container Apps              Cloud Run
Database    RDS PostgreSQL         Azure Database PostgreSQL   Cloud SQL PostgreSQL
Secrets     Secrets Manager        Key Vault                   Secret Manager
```

Select and verify the specific regional HA configuration, synchronous durability behavior, failover semantics, quotas, and service pricing before deployment. Product names alone do not establish N3.

Main cost drivers are database/standby capacity, minimum application instances, load balancing, backups, logs, and roughly 100 GB/month of response traffic. A price estimate needs region and instance sizing.

**10. OPERATIONS**

Measure successful redirects for eligible links, origin latency, database query latency, connection saturation, creation errors, and abuse rates. Count dependency failures against availability; track expected `404`/`410` separately.

Use external synthetic links to verify both status and destination. Alert on fast error-budget consumption and sustained latency violations.

Canary deployments, use backward-compatible schema migrations, and test database failover and backup restoration. Proposed regional recovery targets: RPO ≤ 15 minutes and RTO ≤ 4 hours; validate these through drills.

**11. CODE SKELETON**

Illustrative TypeScript; modules: `routes`, `links`, `repository`, `auth`, and `abuse`.

```ts
type Link = {
  destination: string;
  expiresAt: number | null;
  disabledAt: number | null;
};

interface LinkRepository {
  // Adapter enforces cancellation, query timeout, and bounded pool waits.
  findPrimary(code: string, signal: AbortSignal): Promise<Link | null>;

  // D2/D3: one transaction; replay same key/hash; reject changed payload;
  // retry code collisions up to 5 times; acknowledge only after commit.
  createIdempotent(
    owner: string, key: string, requestHash: string,
    url: string, expiresAt: number | null
  ): Promise<{ code: string }>;
}

async function redirect(code: string, repo: LinkRepository): Promise<Response> {
  const headers = { "Cache-Control": "no-store" }; // D4
  if (!/^[A-Za-z0-9]{10}$/.test(code))
    return new Response(null, { status: 404, headers });

  try {
    const link = await repo.findPrimary(code, AbortSignal.timeout(70));
    if (!link) return new Response(null, { status: 404, headers });

    if (link.disabledAt !== null ||
        (link.expiresAt !== null && link.expiresAt <= Date.now()))
      return new Response(null, { status: 410, headers });

    return new Response(null, {
      status: 302,
      headers: { ...headers, Location: link.destination }
    });
  } catch {
    return new Response(null, {
      status: 503, headers: { ...headers, "Retry-After": "1" }
    });
  }
}
```

The 70 ms dependency deadline is an initial budget to tune against N2. Repository implementation, authentication, URL validation, metrics, and exception classification are omitted.

**12. EVOLUTION**

At 10× traffic, expect approximately **1,160 peak redirects/s and 360 GB over three years**. Benchmark the existing design first.

If reads become the bottleneck, add cache-aside Redis with request coalescing and bounded database fallback. Cache the entire status/expiry record and check expiry on every hit. Caching introduces stale-disable behavior, so agree on that bound before deployment. [Redis cache-aside](https://redis.io/docs/latest/develop/use-cases/cache-aside/)

Add asynchronous analytics only when required; avoid updating a shared click counter on every redirect. Add regional routing and replication when geographic latency or recovery requirements justify their consistency costs.

The main choices to confirm are target platform, expected traffic, and whether custom domains or click analytics belong in the initial scope.
