<!-- scenario: S-01 | agent: codex | variant: skill | run: 2
     date: 2026-12-01 | exit: 0 | seconds: 144
     prompt: Design a URL shortener. -->

Mode: Greenfield design. Depth: standard.

Build a stateless URL-shortening service backed by PostgreSQL.  
Start with indexed database lookups; add caching when measurements justify it.  
Use random short codes, atomic inserts, and temporary redirects that support expiry and takedowns.

Assume the following scope and targets; these are design inputs, not measured capacity:

- **F1:** Create links, optionally with a custom alias and expiration date.
- **F2:** Redirect visitors; owners can disable their links.
- **N1:** Target 99.95% redirect availability and origin p99 latency below 100 ms.
- **N2:** Newly created links work immediately. Disabled links stop redirecting immediately after the disable transaction commits.
- **A1:** 100,000 new links and 10 million redirects daily, with peaks at 5× average.
- **A2:** One year of retention, approximately 500 bytes per record including indexes.
- **A3:** One small team, one region, cloud provider unspecified.

Custom domains, destination editing, and exact click analytics are outside the first version.

The resulting capacity estimate is modest:

```text
Operation / resource     Calculation                         Implication
Create requests          100,000 / 86,400 × 5 ≈ 6/s peak       One database writer
Redirect requests        10,000,000 / 86,400 × 5 ≈ 579/s       Benchmark indexed reads
Annual records           100,000 × 365 = 36.5 million          Retention matters
Primary storage          36.5 million × 500 B ≈ 18 GB         Allow headroom and backups
Primary + standby        18 GB × 2 ≈ 36 GB                    Before backup/WAL overhead
Redirect response data   10 million × 500 B ≈ 5 GB/day        Excludes TLS/network overhead
```

The principal access pattern is a point lookup by short code. Creation needs atomic uniqueness and retry protection; owner management needs an index on owner and creation time. These requirements fit a relational database without sharding.

```text
┌──────────────────────────────┐
│ Browser or API client        │
└──────────────────────────────┘
       │ 1. HTTPS request (sync)
       ▼
┌──────────────────────────────┐
│ Load balancer and rate limit │
└──────────────────────────────┘
       │ 2. Route request (sync)
       ▼
┌──────────────────────────────┐
│ Stateless application        │
│ Instances across two zones   │
└──────────────────────────────┘
       │ 3. Lookup / transaction (sync)
       ▼
┌──────────────────────────────┐
│ PostgreSQL primary           │
└──────────────────────────────┘
       │ 4. Replication (sync)
       ▼
┌──────────────────────────────┐
│ PostgreSQL standby           │
└──────────────────────────────┘
```

Use one application with modules for creation, redirects, ownership, and abuse controls. Route lookups to the primary initially to preserve N2.

The core schema and API are:

```sql
CREATE TABLE links (
    code        varchar(32) COLLATE "C" PRIMARY KEY,
    destination text NOT NULL,
    owner_id    uuid NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    expires_at  timestamptz,
    disabled_at timestamptz
);

CREATE INDEX links_owner_created ON links(owner_id, created_at DESC);

CREATE TABLE idempotency (
    owner_id     uuid NOT NULL,
    request_key  text NOT NULL,
    request_hash text NOT NULL,
    code         varchar(32) NOT NULL REFERENCES links(code),
    PRIMARY KEY (owner_id, request_key)
);
```

```text
POST   /v1/links       {destination, custom_alias?, expires_at?}
                      201 {code, short_url}; accepts Idempotency-Key

GET    /{code}         302 Location; 404 unknown; 410 expired or disabled
DELETE /v1/links/{code}
                      204; authenticated owner only

Other responses       400 invalid input; 409 alias/key conflict;
                      429 rate limit; 503 temporary dependency failure
```

The database constraint is the final authority on code uniqueness. PostgreSQL primary keys enforce uniqueness and non-null values. [PostgreSQL documentation](https://www.postgresql.org/files/documentation/pdf/16/postgresql-16-A4.pdf)

Creation and redirect flows:

```text
Create:
Client ── POST + idempotency key (sync) ──▶ Application
Application ── atomic link + idempotency transaction (sync) ──▶ Database
Application ◀── committed result (sync) ── Database
Client ◀── 201 short URL (sync) ── Application

Redirect:
Client ── GET code (sync) ──▶ Application
Application ── primary-key lookup (sync) ──▶ Database
Application ◀── link record (sync) ── Database
Client ◀── 302 after checking disabled_at and expires_at (sync) ── Application
```

Generate eight-character Base62 codes using a cryptographically secure random generator. The namespace is `62^8 ≈ 218 trillion`. At 36.5 million stored links, the next random candidate has approximately a one-in-six-million collision probability. Collisions across the lifetime remain possible: attempt the insert and retry on a code conflict, with a bounded retry count. Never use a separate “check then insert.”

For idempotency, persist the link and `(owner, key, request hash)` in the **same transaction**. Concurrent requests with the same key converge on the committed result; a different payload using that key returns `409`. Keep codes reserved after expiry so old links cannot later point somewhere else.

```text
D1  Application and storage
    Context   : Small team, ~6 creates/s and ~579 redirects/s peak (A1, A3)
    Options   : (a) modular monolith + PostgreSQL  (b) services + distributed KV
    Chosen    : (a)
    Because   : A1 needs point reads and small transactions; distribution is unproven.
    Gave up   : Independent deployment and scaling of each module.
    Revisit if: Tuned database misses N1 at tested peak -> evaluate read scaling.

D2  Code generation
    Context   : Unique public identifiers (F1)
    Options   : (a) sequential IDs encoded as Base62  (b) random Base62 + insert retry
    Chosen    : (b)
    Because   : A2 occupancy gives very rare per-insert collisions without an allocator.
    Gave up   : Guaranteed collision-free generation; database retries remain necessary.
    Revisit if: Collision retries exceed 0.1% -> increase generated code length.

D3  Redirect semantics
    Context   : Expiration and owner takedowns (F1, F2)
    Options   : (a) permanent 301  (b) 302 with Cache-Control: no-store
    Chosen    : (b)
    Because   : N2 requires subsequent requests to observe the current link state.
    Gave up   : Browser and CDN caching of redirects.
    Revisit if: Product adds irrevocable permanent links -> offer a separate 301 mode.

D4  Caching
    Context   : ~579 peak reads/s and immediate takedowns (A1, N2)
    Options   : (a) direct indexed reads  (b) shared cache
    Chosen    : (a)
    Because   : A1 does not yet demonstrate a database bottleneck; N2 avoids stale reads.
    Gave up   : Lower database load and lower latency for repeated popular links.
    Revisit if: Peak testing misses N1 -> add caching with explicit revocation semantics.
```

The main failure cases are:

```text
Failure                  Detection             Mitigation                 Residual risk
Application/zone down    Health checks          Multi-zone routing         In-flight failures
Database down           Connection errors      Managed failover           Brief unavailability
Database slow           Query/pool latency     Deadlines, bounded pools   Some requests get 503
Traffic spike           Saturation, 429 rate   Admission control          Legitimate throttling
Wrong destination       Synthetic checks       Canary deploy, rollback    Some bad redirects
Data corruption         Integrity/restore test Backups + point-in-time    Restore downtime
Region outage           External probes        Restore in recovery region Recovery is not instant
```

Do not turn database errors into `404`: return `503`. Bound database work to an initial 70 ms deadline within the 100 ms origin target, then tune from measurements. Avoid automatic retries on the redirect path during overload.

For security, require authentication for creation and ownership checks for disabling. Accept only parsed HTTP/HTTPS destinations, reject embedded credentials and control characters, cap URL length, and reserve application routes from custom aliases. Apply account and IP rate limits, maintain destination blocklists, and provide takedown tooling. Codes are public identifiers, not access controls.

The redirect service should never fetch the destination. If malware scanning is added, isolate its network access and validate every redirect and resolved IP to prevent SSRF. Avoid logging full destinations because query strings may contain credentials.

Deploy warm application instances across two zones, with a private managed database and synchronous standby. Keep secrets in a managed secret store, use workload identities, and manage infrastructure through versioned configuration. Suitable database mappings are [AWS RDS for PostgreSQL Multi-AZ](https://aws.amazon.com/rds/features/multi-az/), [Azure Database for PostgreSQL with zone-redundant HA](https://learn.microsoft.com/en-us/azure/postgresql/high-availability/concepts-high-availability), or [Google Cloud SQL for PostgreSQL HA](https://docs.cloud.google.com/sql/docs/postgres/high-availability).

Verify regional availability, failover behavior, quotas, and pricing before deployment. The main cost inputs are two warm application instances, database primary and standby, backups, load balancing, logs, and roughly 150 GB/month of response payload; a dollar estimate needs a region and instance sizes.

Measure successful redirects for valid active links, p99 latency, database pool wait, and creation failures. N1 allows about 21.6 minutes of unavailability per 30 days. Use error-budget alerts, canary deployments, tested restores, and runbooks for failover and abuse takedowns.

A minimal TypeScript skeleton would separate `routes`, `links`, and `postgres` adapters:

```ts
type Link = {
  destination: string;
  expiresAt: number | null;
  disabledAt: number | null;
};

interface LinkStore {
  getFromPrimary(code: string, signal: AbortSignal): Promise<Link | null>;
  // Atomically inserts link + idempotency record; handles concurrent retries.
  createOnce(input: CreateInput): Promise<{ code: string }>;
}

async function redirect(code: string, store: LinkStore): Promise<Response> {
  const headers = { "Cache-Control": "no-store" }; // D3

  if (!/^[A-Za-z0-9_-]{1,32}$/.test(code))
    return new Response(null, { status: 404, headers });

  try {
    const link = await store.getFromPrimary(
      code, AbortSignal.timeout(70) // Adapter must cancel database work.
    ); // D4

    if (!link) return new Response(null, { status: 404, headers });
    if (link.disabledAt !== null ||
        (link.expiresAt !== null && link.expiresAt <= Date.now()))
      return new Response(null, { status: 410, headers });

    return new Response(null, {
      status: 302,
      headers: { ...headers, Location: link.destination }
    });
  } catch {
    return new Response(null, { status: 503, headers });
  }
}
```

Authentication, `CreateInput` validation, SQL adapters, and telemetry are omitted from this sketch.

At **10× traffic**, benchmark approximately 5,800 peak redirects/s. Add caching if database reads become the bottleneck, explicitly deciding how takedowns invalidate cached records. Separate redirect capacity from management traffic if they interfere. Introduce sharding or multiple regions only after measured storage, throughput, geographic latency, or recovery requirements justify them.

The two most useful refinements are the expected traffic scale and target hosting platform; this design assumes A1 and remains provider-neutral.
