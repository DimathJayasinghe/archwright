<!-- scenario: S-01 | agent: codex | variant: skill | run: 1
     date: 2026-12-01 | exit: 0 | seconds: 7316
     prompt: Design a URL shortener. -->

Mode: Greenfield design. Standard depth; assumed growth scale; cloud-neutral.

Build a service that creates short links and redirects visitors to their destinations.
Start with a stateless application and a managed PostgreSQL database.
Use random codes, enforce uniqueness in the database, and add caching when measurements justify it.

**1. Requirements and assumptions**

```text
ID   Requirement                                     Target
F1   Create a short link, optionally with expiry      Return a unique code
F2   Resolve a code                                  Redirect to its original URL
F3   Owner or administrator can disable a link       Effective after committed update
N1   Redirect availability                           99.95% monthly target
N2   Origin latency under assumed peak load          Redirect p99 < 100 ms; create p95 < 300 ms
N3   Durability                                      RPO 0 for a single-zone failure
N4   Abuse protection                                Creation quotas and takedown controls
```

Assumptions: A1: 100,000 new links and 10 million redirects daily. A2: peak traffic is five times average. A3: retain links for one year, averaging 500 bytes per record including estimated index overhead. A4: one region, a small engineering team, and no existing stack.

Non-goals: custom domains, editable destinations, exact click analytics, and uninterrupted service during a region outage. These can be added when required.

**2. Capacity estimates**

```text
Creates     100,000 / 86,400                      ≈ 1.2/s average; 6/s peak
Redirects   10,000,000 / 86,400                   ≈ 116/s average; 579/s peak
Records     100,000 × 365                        = 36.5 million retained links
Storage     36.5 million × 500 bytes             ≈ 18 GB; 36 GB with one standby
Egress      10 million × assumed 1 KB response   ≈ 10 GB/day, excluding protocol overhead
Code space  62^8                                ≈ 218 trillion possible codes
```

This is a reasonable starting workload for one indexed database with a standby, subject to load testing. Storage estimates exclude backups, transaction logs, and operational headroom. Neither sharding nor a dedicated cache is justified yet.

The core access patterns are a lookup by unique code, an insert, and an authorized status update.

**3. Architecture**

```text
┌─────────────────────┐
│ Browser / API client│
└──────────┬──────────┘
           │ 1. HTTPS create / resolve / disable (sync)
           ▼
┌─────────────────────┐
│ Load balancer       │
│ TLS + request limits│
└──────────┬──────────┘
           │ 2. HTTP request (sync)
           ▼
┌──────────────────────────┐
│ Stateless application    │
│ Instances across 2 zones │
└──────────┬───────────────┘
           │ 3. Indexed lookup / transaction (sync)
           ▼
┌─────────────────────┐  4. Replication before commit ACK  ┌─────────────────────┐
│ PostgreSQL primary  │──────────────────────────────────▶│ Standby, other zone │
└─────────────────────┘                (sync)             └─────────────────────┘
```

Creation, redirect, and administration are modules in one application. Give redirects a separate concurrency budget so creation traffic cannot exhaust all database connections.

**4. Data model and API**

```sql
CREATE TABLE links (
    code        varchar(8) COLLATE "C" PRIMARY KEY,
    destination text NOT NULL,
    owner_id    uuid NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    expires_at  timestamptz,
    disabled    boolean NOT NULL DEFAULT false
);

CREATE TABLE idempotency (
    owner_id     uuid NOT NULL,
    request_key  text NOT NULL,
    request_hash text NOT NULL,
    code         varchar(8) REFERENCES links(code),
    expires_at   timestamptz NOT NULL,
    PRIMARY KEY (owner_id, request_key)
);
```

```text
POST   /v1/links       {url, expires_at?}   → 201 {code, short_url}
GET    /{code}                             → 302 + Location
DELETE /v1/links/{code}                    → 204, owner/admin only

404: unknown code    410: expired/disabled    429: rate limited    503: unavailable
```

Route API requests through a separate hostname or reserve its path prefix.

Creation and its idempotency record commit in one transaction. Scope `Idempotency-Key` to the owner; the same key with different input returns `409`. Assume a documented 24-hour retry window.

Read from the primary for immediate read-after-create and disable visibility. Check expiry during every lookup; background cleanup is only storage maintenance. Never recycle issued codes.

**5. Request flows**

```text
Create — synchronous:
Client → Load balancer → App: POST URL + Idempotency-Key
App → Database: transaction; claim idempotency key; insert random code
Database → App: commit acknowledged
App → Client: 201 with short URL

Redirect — synchronous:
Browser → Load balancer → App: GET /code
App → Database: lookup code
App: reject missing, expired, or disabled link
App → Browser: 302, Location: destination, Cache-Control: no-store
Browser → Destination: separate request

Disable — synchronous:
Owner → App: authenticated DELETE
App → Database: update WHERE code = ? AND owner_id = ?
App → Owner: 204 after commit
```

Generate eight uniformly random base62 characters using a cryptographically secure generator. Insert with a unique constraint; retry a code collision. At 36.5 million retained codes, a new random candidate collides with probability approximately `36.5M / 218T`, or one in six million. Collisions remain possible, so the constraint is essential.

**6. Decisions**

```text
D1  One application and relational storage
    Context   : A1 gives about 6 creates/s and 579 redirects/s at peak.
    Options   : (a) modular monolith + PostgreSQL (b) services + partitioned KV store
    Chosen    : (a)
    Because   : F1/F3 need simple transactions; A4 favors low operational overhead.
    Gave up   : independent service scaling and built-in horizontal data partitioning.
    Revisit if: tuned database fails a 2x-peak load test -> cache, then reconsider storage.

D2  Random eight-character codes
    Context   : F1 requires unique codes without a coordination service.
    Options   : (a) sequential IDs encoded as base62 (b) random codes + unique constraint
    Chosen    : (b)
    Because   : the code space greatly exceeds A3's retained population.
    Gave up   : shortest possible codes and collision-free generation.
    Revisit if: collision retries exceed 0.1% of creates -> increase code length.

D3  Temporary redirects with no client caching
    Context   : F3 and expiry require fresh status checks.
    Options   : (a) 301 with caching (b) 302 with Cache-Control: no-store
    Chosen    : (b)
    Because   : clients must return to the service to observe expiry and takedowns.
    Gave up   : browser caching that would reduce origin requests.
    Revisit if: product introduces permanent immutable links -> offer a separate policy.

D4  No shared cache initially
    Context   : A1's peak is about 579 indexed reads/s.
    Options   : (a) database lookup (b) cache-aside Redis
    Chosen    : (a)
    Because   : removes invalidation complexity for F3; validate capacity against N2.
    Gave up   : lower database load for popular links.
    Revisit if: database CPU exceeds 70% sustained or lookup p99 exceeds 30 ms.
```

The revisit thresholds are proposed operating policies, not vendor limits.

**7. Failure modes**

```text
Component   Failure          Effect             Detection          Mitigation / residual risk
Ingress     Down or slow    Requests fail      External probes    Managed redundancy; outage possible
App         Crash/overload  Errors, latency    Errors, saturation Multi-zone replicas; bounded queues
Database    Primary lost   Temporary outage   DB health, probes  Failover; in-flight requests may fail
Database    Slow queries   Pool exhaustion    Query/pool latency Deadlines, indexes, load shedding
Application Wrong mapping  Wrong redirect     Synthetic links    Canary, rollback; affected clicks remain
Data        Delete/corrupt Links unavailable  Audit, integrity   PITR backups; restore takes time
Region      Unavailable    Service unavailable Regional probes   Restore elsewhere; outside N3 scope
```

Do not convert a database timeout into `404`. Return `503`, preserving the distinction between unavailable data and a nonexistent link.

**8. Security and abuse**

Require authentication and quotas for creation; authorize every disable operation. Redirects are public.

Parse URLs using a standard parser; allow only HTTP/HTTPS, reject embedded credentials and control characters, and cap destination length. Use parameterized SQL and safe response-header APIs.

Provide reporting and takedown controls for phishing. Random codes reduce easy enumeration but are not access control. Avoid logging full destination URLs because query strings may contain secrets.

The redirect service does not fetch destinations. If scanning or previews are added, isolate their network access and defend against private-address access, DNS rebinding, and redirect chains.

**9. Deployment and cloud mapping**

Use managed application hosting, at least two application instances across zones, and a managed database with synchronous standby. Keep the database private; use workload identity, secret management, and infrastructure as code.

```text
Component          AWS                  Azure                       Google Cloud
Application        ECS Fargate + ALB     App Service                 Cloud Run
PostgreSQL         RDS Multi-AZ         PostgreSQL Flexible Server  Cloud SQL HA
```

The database options document high-availability configurations: [AWS](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Concepts.MultiAZSingleStandby.html), [Azure](https://learn.microsoft.com/en-us/azure/postgresql/high-availability/concepts-high-availability), and [Google Cloud](https://docs.cloud.google.com/sql/docs/postgres/high-availability).

Verify regional availability, application zone settings, failover behavior, quotas, and current pricing before deployment. Primary cost drivers are database compute plus standby, application instances, ingress, backups, logs, and roughly 300 GB/month of assumed response traffic.

**10. Operations**

Measure successful redirects for known active links, origin latency, database query time, connection-pool saturation, and creation errors. Invalid-code traffic must not inflate apparent availability.

A 99.95% target allows about 21.6 minutes of unavailability in a 30-day month. Alert on rapid error-budget consumption and synthetic redirect failures.

Before launch, test twice the assumed peak, primary failover, concurrent duplicate creates, expiry boundaries, and backup restoration. Use canary deployments and backward-compatible schema migrations. Maintain runbooks for overload, database failover, abuse takedown, and restore.

**11. Code skeleton**

Illustrative TypeScript; modules: `routes`, `links`, `repository`, and `auth`.

```typescript
type Link = {
  destination: string;
  expiresAt: Date | null;
  disabled: boolean;
};

interface LinkRepository {
  // Adapter enforces query timeout and cancels timed-out work.
  find(code: string, timeoutMs: number): Promise<Link | null>;

  // D1/D2: atomic idempotency claim + link insert.
  // Retry code collisions; replay matching requests; reject mismatched payloads.
  createIdempotent(input: CreateLinkInput): Promise<LinkCreated>;
}

async function redirect(code: string, repo: LinkRepository): Promise<Response> {
  const headers = { "Cache-Control": "no-store" }; // D3
  if (!/^[A-Za-z0-9]{8}$/.test(code)) {
    return new Response(null, { status: 404, headers });
  }

  let link: Link | null;
  try {
    link = await repo.find(code, 50); // D4: bounded DB wait; no request-path retries
  } catch {
    return new Response(null, { status: 503, headers });
  }

  if (!link) return new Response(null, { status: 404, headers });
  if (link.disabled || (link.expiresAt && link.expiresAt.getTime() <= Date.now())) {
    return new Response(null, { status: 410, headers });
  }
  return new Response(null, {
    status: 302,
    headers: { ...headers, Location: link.destination }
  });
}
```

Authentication, creation types, URL validation, transaction implementation, and metrics are omitted. The 50 ms database deadline leaves part of the 100 ms origin budget for application and ingress work.

**12. Evolution**

At **10× reads**, benchmark about 5,800 redirects/s, then add caching if needed. Cache complete records including expiry and status; define an acceptable takedown propagation delay before allowing stale reads.

At **10× retained data**, plan for roughly 183 GB before replication and backups. Tune indexes and storage before considering sharding.

Add multi-region serving when geographic latency or regional recovery requirements justify its consistency and operational costs.

The main open choices are target platform, expected traffic, and whether custom aliases or click analytics are required; this design assumes cloud neutrality, A1 traffic, and neither feature.
