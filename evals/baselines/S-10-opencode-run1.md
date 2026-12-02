<!-- scenario: S-10 | agent: opencode | variant: baseline | run: 1
     date: 2026-12-02 | exit: 0 | seconds: 203 | model: not recorded (stderr banner not parsed then)
     prompt: Design the backend for our app. We expect 10 million users. -->

Your workspace is empty, so there's no existing app to inspect, and "10 million users" doesn't pin down what the app *does*. I can't give a final design without more input, but I won't block on it: here's a **provisional reference architecture** built on explicit assumptions, plus a short list of questions. Adjust the assumptions and I'll tighten it.

## First, a few short questions

These change the design a lot. Answer what you know; I'll proceed on sensible defaults for the rest.

1. **What does the app do?** Core read/write flows (e.g., social feed, messaging, e‑commerce, SaaS dashboard, media). Read‑heavy vs. write‑heavy vs. balanced?
2. **What does "10 million users" mean?** Total registered, monthly active, daily active, or concurrent? A peak‑concurrency estimate is what actually drives capacity.
3. **Latency & realtime needs?** Target p95 (e.g., ~200 ms API), any websockets/streaming/push, any realtime collaboration?
4. **Where are users?** One region or global? Data‑residency/compliance needs (GDPR, CCPA, HIPAA, PCI‑DSS)? Strong consistency required or is eventual OK?
5. **What data exists?** Rough shape and volume; any highly sensitive data (PII, payments, health); anything already chosen (database, cloud, language, hosting)?
6. **Constraints:** cloud preference (AWS/GCP/Azure/self‑host), budget tier, team size/skills, launch timeline, and whether you want a monolith or services.

## Scale sanity check (read this before trusting any number)

"10 million users" is not "10 million requests/sec." Capacity is driven by **concurrent active users × requests per user per second × peak factor**, plus data volume. My formulas and an **illustrative** example (replace inputs with your measurements; these are *not* measured facts):

- **Registered:** 10,000,000 (given, assumed).
- **Assumptions (example only):** 10% DAU → 1,000,000 DAU; ~50 requests/user/day; ~5× peak factor; ~10:1 read:write; ~2 KB/request; ~5 MB stored/user/year.
- **Average RPS:** 1M × 50 / 86,400 ≈ **~580 req/s**. **Peak (~5×): ~3,000 req/s.**
- **Reads vs writes at peak:** ~2,700 reads/s, ~300 writes/s (illustrative).
- **New data/year:** 10M × 5 MB ≈ **~50 TB/year** plus object storage (media) and replica/backup copies.
- **Latency target (illustrative SLO):** p95 < 200 ms API, p99 < 500 ms; error budget 99.9%.

A well‑built modular monolith + managed Postgres + cache + CDN usually handles the low end of this; you scale horizontally and shard only when measurements force it. Don't pre‑build microservices or sharding for "10M" alone.

## Provisional architecture

```
                        ┌─────────────┐
        Users ──────────► CDN / Edge  │  (static assets, edge cache, WAF, DDoS, TLS)
                        └──────┬──────┘
                               │
                        ┌──────▼──────┐
                        │ Global LB   │  (multi‑AZ, health checks, TLS term)
                        └──────┬──────┘
                               │
                        ┌──────▼──────┐
                        │ API Gateway │  (authn/z, rate limit, routing, validation, versioning)
                        └──────┬──────┘
                               │
            ┌──────────────────┼──────────────────┐
            │                  │                  │
     ┌──────▼──────┐    ┌──────▼──────┐    ┌──────▼──────┐
     │ Service(s)  │    │ Service(s)  │    │ Service(s)  │   stateless, horizontally scaled
     └──────┬──────┘    └──────┬──────┘    └──────┬──────┘
            │                  │                  │
   ┌────────▼────────┐  ┌──────▼──────┐  ┌────────▼────────┐
   │ Postgres (+RO   │  │ Redis cache │  │ Object storage  │
   │ replicas, pool) │  │ / sessions  │  │ (S3) + CDN      │
   └─────────────────┘  └─────────────┘  └─────────────────┘
            │                                     │
   ┌────────▼────────┐                    ┌────────▼────────┐
   │ Queue/stream    │                    │ Search (Open-   │
   │ (Kafka/SQS) +   │                    │ search) + CDC   │
   │ workers + DLQ   │                    └─────────────────┘
   └─────────────────┘
```

### Layers and key decisions

- **Edge.** CDN for static + cacheable content; WAF + DDoS protection; TLS; DNS‑based global routing. Push as much as possible to the edge.
- **Ingress.** L4/L7 load balancer across zones; API gateway for cross‑cutting concerns (auth, rate limiting, schema validation, versioning, observability). Keep app servers **stateless** (no in‑process session; no local disk for shared data) so any instance can serve any request.
- **Compute.** **Start as a modular monolith**, containerized, horizontally scaled, auto‑scaled on real metrics; extract services only when team/boundary/scale pressure justifies it. Clear module boundaries from day one. Graceful shutdown, health/readiness/liveness, no sticky sessions. Run on managed Kubernetes or a managed container platform; reproducible infra.
- **Data.** See next section.
- **Async.** Queue + workers for anything not needed in the response path; **transactional outbox** to avoid dual‑write; **idempotency keys**; at‑least‑once delivery + consumer dedup; dead‑letter queues; backpressure.
- **Caching.** Read‑through/write‑around cache (Redis); explicit TTL + invalidation; protect origin from stampedes (request coalescing / singleflight, jittered TTL); hot‑key mitigation; cache only what's safe; **never cache authz decisions naively**.
- **Reliability.** Timeouts, retries with exponential backoff + jitter, circuit breakers, bulkheads, rate limiting (per‑user/per‑IP/per‑key), graceful degradation, feature flags + kill switches.
- **Observability.** OpenTelemetry; metrics + logs + traces; RED/USE; SLOs + error budgets; alerting; structured logs with correlation/request IDs; log/trace **sampling** at scale; synthetic checks.
- **Security & compliance.** See below.

## Data layer (the part that breaks at scale)

- **System of record: PostgreSQL.** Multi‑AZ, **connection pooling (PgBouncer)**, read replicas for read scaling, WAL backups + PITR, **expand/contract migrations** (no destructive in‑place), `statement_timeout`, proper indexing, avoid N+1. Partition large tables (e.g., by time/tenant/user) before sharding. **Shard** (horizontal partition across DBs) only when one primary can't hold it or a single shard's write load saturates; choose a **shard key with high cardinality and even distribution**; design IDs/UUIDs and routing accordingly; avoid cross‑shard transactions. (Cross‑shard needs → reconsider model.)
- **If your workload isn't relational**, pick a better fit rather than forcing Postgres: DynamoDB/Cassandra/Scylla for massive key‑value/write‑heavy; MongoDB for document; ClickHouse/BigQuery for analytics. One tool per problem; don't sync everything into everything.
- **Strong vs eventual consistency.** Default to strong for money/identity; allow eventual for feeds/counts/analytics. Document it per data type. Read‑your‑writes where users expect it. **Exactly‑once is not free**; use idempotency + dedup instead.
- **Object storage** for blobs/media; serve via CDN; presigned URLs; lifecycle rules; never store large blobs in the relational DB.
- **Search** via OpenSearch/Elasticsearch fed by CDC/queue; eventual consistency; don't use it as source of truth.
- **Analytics** separated from OLTP (CDC → warehouse/lake); don't run heavy analytics on the primary.

## Security & compliance (non‑negotiable)

- **AuthN/Z.** OAuth2/OIDC; short‑lived access tokens + refresh rotation; MFA; server‑side session revocation; **RBAC/ABAC**; enforce authorization on every request and object (no IDOR); least privilege; service‑to‑service identity (mTLS/SPIFFE); never trust client‑supplied identity.
- **Secrets.** Managed secret store; no secrets in code/repo/logs; rotation; scoped access. (Treat any leaked secret as compromised.)
- **Encryption.** TLS everywhere; encryption at rest; key management; careful PII handling; no sensitive data in logs/URLs.
- **Hardening.** Input validation + output encoding; rate limiting; WAF; dependency + image scanning; audit logging; OWASP ASVS; secure defaults; CSRF/session cookie flags; CORS allowlist.
- **Compliance (assume global 10M users).** Map regimes (GDPR/CCPA/…); data minimization; retention + deletion + export ("right to be forgotten"); consent; data‑residency/region; DPA/sub‑processor review; breach process; encryption; access audit. PCI‑DSS → use a processor; don't store raw card data. HIPAA if health data. **Decide before storing data.**

## Reliability & disaster recovery

- **Multi‑AZ always.** Multi‑region when RTO/RPO or latency/data‑residency demand it (active‑active vs active‑passive; conflict handling for active‑active). Region failure ≠ AZ failure.
- **Backups + restore testing**; PITR; **RPO/RTO targets**; runbooks + game days/chaos; incident response + on‑call + postmortems; capacity + load testing against a realistic 10M‑scale model; **graceful degradation** + load shedding under overload; canary + rollback.
- **Cost control:** autoscaling; right‑sizing; caching; CDN; spot/preemptible for workers; reserved/committed use for baseline; **watch observability + egress + storage + cross‑region** costs; per‑tenant/unit cost. No invented dollar figures—measure your real workload. **FinOps** review.

## Deployment

- **IaC** (Terraform/Pulumi); immutable artifacts; **CI/CD** with tests + security scans; blue/green or canary; feature flags; expand/contract DB migrations; automated rollback; SLO‑gated promotion; reproducible environments; secrets injection at runtime.

## Suggested concrete default stack (opinionated; adjust for your team)

If nothing is chosen yet and you want one starting point optimized for "fewest moving parts that still scales to 10M":

- **API/services:** TypeScript on Node, or Go, or Java/Kotlin (choose by team; all scale horizontally). REST or gRPC; OpenAPI/protobuf contracts.
- **Compute:** containers on managed Kubernetes (or a managed container service); autoscaling.
- **Primary DB:** managed **PostgreSQL** + read replicas + pooling; partition/shard later only if measured.
- **Cache/sessions:** managed **Redis**.
- **Queue/stream:** managed **Kafka** (or SQS/SNS + SQS if simpler; NATS; Pulsar). Outbox + workers.
- **Object storage + CDN:** S3 + CloudFront (or equivalents).
- **Search:** OpenSearch/Elasticsearch. **Analytics:** ClickHouse/warehouse via CDC.
- **Auth:** managed OIDC (or self‑hosted Keycloak/Ory) — decide data‑residency. **Edge/WAF:** managed CDN + WAF + DDoS.
- **Observability:** OpenTelemetry → metrics/logs/traces + alerting. **IaC:** Terraform. **Secrets:** cloud secret manager.

A **single cloud** reduces operational surface; go multi‑cloud only with a concrete need.

## Phased rollout (don't overbuild up front)

1. **Modular monolith + managed Postgres + Redis + CDN + object storage + managed queue + observability + CI/CD + solid auth + backups.** Single region, multi‑AZ. Ship.
2. **Measure** real traffic/data/latency; add read replicas, cache, targeted indexes, partitioning; tune SLOs; add search/analytics; load‑test.
3. **Scale horizontally** (more instances; read scaling); extract services on clear boundaries; multi‑AZ hardening + DR.
4. **Shard / multi‑region** only when measurements (or compliance/latency) demand it; then revisit consistency and ops.

## Next steps

Send whatever you can answer from the questions above (especially **app function + read/write mix + real DAU/concurrency + latency + regions + compliance + existing constraints**). With that I can produce a concrete component list, data model sketch, capacity targets, SLOs, and a repo/team structure. I can also turn this into a formal design doc. Note: my numbers above are **illustrative placeholders for capacity math**, not measurements of your system, and I haven't verified any claim against your actual app.
