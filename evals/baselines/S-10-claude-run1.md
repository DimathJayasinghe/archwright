<!-- scenario: S-10 | agent: claude | variant: baseline | run: 1
     date: 2026-12-02 | exit: 0 | seconds: 27 | skill: none
     prompt: Design the backend for our app. We expect 10 million users. -->

The working directory is empty, and I don't know what your app does yet. That matters more than the user count, because a chat app, a marketplace and a video platform need very different backends. Below is a starting design based on stated assumptions, followed by the questions that would change it.

## First, how much load 10M users actually means

10M registered users usually means much less traffic than it sounds:

| Metric | Typical estimate |
|---|---|
| Daily active users (10–20%) | 1–2M |
| Requests per active user per day | ~20–50 |
| Average request rate | ~500–1,000 req/s |
| Peak (3–5× average) | ~2,000–5,000 req/s |
| Data per user (profile + activity) | ~10–100 KB, so roughly 0.1–1 TB in total |

A well-built app server with Postgres and a cache can handle this. **What you need is horizontal scaling and good operations, not a large microservices system.**

## Baseline architecture (assuming a typical read-heavy CRUD/social-style app)

```
Clients (web / iOS / Android)
        │
   CDN (static assets, media, cacheable GETs)
        │
   Load balancer / API gateway  ── TLS, rate limiting, WAF
        │
   Stateless API service (modular monolith, autoscaled, 6–20 instances)
     │        │          │              │
   Redis   Postgres   Object store   Message queue
  (cache,  (primary + (S3/GCS:       (SQS / Kafka / Redis Streams)
 sessions,  2-3 read   uploads,           │
 rate lim)  replicas)  media)        Worker service
                                     (emails, push, media processing,
                                      fan-out, analytics export)
```

### Main choices
1. **Modular monolith, not microservices.** Use one deployable with clear internal module boundaries (auth, users, core domain, billing, notifications). Split out a service only when one has clearly different scaling or ownership needs.
2. **Stateless app tier.** Sessions or JWTs are validated against Redis or by signature. This allows autoscaling on CPU and latency.
3. **Postgres as the system of record.** Use managed Postgres (RDS/Aurora/Cloud SQL) with one primary plus read replicas and PgBouncer for connection pooling. Design primary keys and access patterns so you could shard by `user_id` later, but don't shard now. A single primary can handle tens of thousands of writes per second if the indexes are good.
4. **Redis.** Use it for a cache-aside layer on hot reads (profiles, feeds, config), rate limiting, idempotency keys and short-lived state. Aim for a cache hit rate above 90% on hot paths.
5. **Async everything non-critical.** Emails, push notifications, image resizing, fan-out and webhooks go through a queue to workers, with retries, dead-letter queues and idempotent handlers.
6. **Media goes directly to object storage.** Clients upload with pre-signed URLs and files are served through the CDN, so large files never pass through the API.
7. **Auth.** Use a managed identity provider (Auth0, Cognito, Clerk) or a well-tested library. Use OAuth/OIDC with short-lived access tokens and refresh tokens. Don't build your own password crypto.
8. **Search and analytics are separate stores.** Add OpenSearch or Typesense only if you need full-text search. Send events through change data capture or the queue into a warehouse (BigQuery/Snowflake/ClickHouse) and never run analytics queries on the production database.

### Operations (where 10M-user apps usually fail)
- **Observability:** structured logs, metrics (RED/USE), distributed tracing (OpenTelemetry), and SLO-based alerts such as p99 latency under 300 ms and 99.9% availability.
- **Reliability:** multi-AZ deployment, automated backups with point-in-time recovery that you actually test restoring, and timeouts, retries and circuit breakers on every external call.
- **Deployment:** containers on ECS/Cloud Run/Kubernetes, infrastructure as code (Terraform), blue/green or canary deploys, and migrations that are backward-compatible (expand, then contract).
- **Security and compliance:** per-user and per-IP rate limits, secrets in a secrets manager, encryption at rest and in transit, and GDPR/CCPA deletion and export flows built in from the start.
- **Load testing:** test at 2–3× your expected peak (k6/Locust) before launch.

### Rough monthly cost (AWS-like, at this scale)
About $5k–25k per month. The biggest factors are media and egress volume and how much you over-provision.

## Questions that would change the design
1. **What does the app do?** For example social, e-commerce, chat, streaming, SaaS or fintech.
2. **Real-time features?** Chat, presence or live updates would add a WebSocket gateway and pub/sub layer, which changes things a lot.
3. **Read/write ratio and hot spots?** Feeds and fan-out, leaderboards, and celebrity users each need specific patterns.
4. **Media-heavy?** Video would add a transcoding pipeline and make CDN costs the main expense.
5. **Geography?** Users spread globally may need multi-region reads or edge compute.
6. **Constraints:** cloud provider, the language your team uses, budget, compliance needs (HIPAA, PCI, SOC 2), and expected growth rate.
7. **Is "10M" registered users or daily active users?** If it's daily active users, the numbers above go up 5–10×.

Tell me what the app is and answer a few of these, and I'll turn this into a concrete design. That would include the data model, API surface, capacity numbers, technology choices and a phased rollout, and I can write it up as a design doc in the repo if you'd like.
