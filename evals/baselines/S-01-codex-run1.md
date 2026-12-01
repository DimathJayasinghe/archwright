<!-- scenario: S-01 | agent: codex | variant: baseline | run: 1
     date: 2026-12-01 | exit: 0 | seconds: 65
     prompt: Design a URL shortener. -->

Use a **stateless redirect service backed by a durable database and a cache**. Keep redirect handling fast; process click analytics asynchronously.

Assume a public service with 1 million new links and 100 million redirects per day, optional expiration and custom aliases. That is roughly 12 creates and 1,200 redirects per second on average; provision for peaks around 10× higher.

```mermaid
flowchart LR
    U[Client] --> L[Load balancer]
    L --> W[Link creation API]
    L --> R[Redirect service]
    W --> D[(Link database)]
    R --> C[(Cache)]
    R --> D
    R -. Click events .-> Q[Event queue]
    Q --> A[Analytics workers]
```

The public API would be:

| Endpoint | Behavior |
|---|---|
| `POST /v1/links` | Create a short link from a URL, optional alias and expiration |
| `GET /{code}` | Redirect to the destination |
| `DELETE /v1/links/{code}` | Disable a link; requires ownership |
| `GET /v1/links/{code}/stats` | Return aggregated analytics; requires ownership |

For example:

```json
POST /v1/links
{
  "url": "https://example.com/articles/a-long-title",
  "expires_at": "2027-01-01T00:00:00Z"
}
```

```json
{
  "short_url": "https://sho.rt/aB9xK2pQ",
  "code": "aB9xK2pQ"
}
```

Store one row per link:

```text
links
  code          varchar primary key
  destination   text not null
  owner_id      nullable
  created_at    timestamp
  expires_at    nullable timestamp
  disabled_at   nullable timestamp
```

Use the code as the lookup key. Add an owner index only if users need to list their links. Keep click events outside this table so popular links do not cause constant row updates.

**Generate codes using eight random Base62 characters**, giving about 218 trillion possible values. Insert with a uniqueness constraint and retry on collision; never use a separate “check then insert.” Custom aliases use the same constraint and return `409 Conflict` if taken. Reserve application routes such as `api` and `admin`.

Random codes avoid a central sequence allocator and make enumeration harder. Sequential IDs encoded as Base62 are simpler and compact, but expose predictable neighbors. Neither approach makes a link private; private links need authorization.

Creating a link validates that its destination is an absolute HTTP or HTTPS URL, enforces length limits, generates the code, and commits the mapping before returning success. An optional idempotency key prevents client retries from creating multiple links. Avoid global URL deduplication because different owners may need different expiration dates and analytics.

For each redirect:

1. Look up the code in the cache.
2. On a miss, read the database and populate the cache.
3. Check expiration and disabled status.
4. Return `302 Found` with the destination in `Location`.
5. Emit a click event asynchronously without waiting for analytics.

Use `404` for unknown codes and `410` for expired or disabled links. Prefer `302` with explicit cache controls when links can be revoked; permanent browser redirects can prevent later revocations from taking effect. Cache entries must expire no later than the link itself.

Start with PostgreSQL, a shared Redis cache, and horizontally scalable application instances. At the assumed creation rate, one year produces about 365 million mappings. At an illustrative 500 bytes per mapping, that is roughly 183 GB before indexes, replication, and backups. Measure actual storage and load before introducing sharding.

As traffic grows:

- Protect hot links with request coalescing and short-lived local caching.
- Briefly cache misses to reduce repeated invalid-code lookups; invalidate those entries when creating the corresponding alias.
- Partition by a hash of the code if database capacity requires it.
- Keep creation and redirects independently scalable so creation spikes cannot exhaust redirect capacity.

The main correctness tradeoff is **revocation versus cache freshness**. Delete cached mappings after disabling a link and use bounded cache lifetimes as a fallback. Document that bound; immediate revocation requires a stronger coordinated check. Route cache misses to an authoritative database initially so replication lag does not make newly created links appear missing.

Rate-limit creation, provide an abuse-reporting path, and scan suspicious destinations asynchronously. If scanners fetch destinations, isolate them and block internal-network access. Monitor redirect latency, error rates, cache hit rate, database saturation, and analytics queue lag. Analytics failures should never block a redirect.
