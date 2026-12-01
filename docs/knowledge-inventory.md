# Knowledge inventory

What archwright must know, written in our own words. This is the content map for the skill's
`references/` folder: each section here becomes one or more focused reference files, and the
decision triggers in Part C become the skill's routing table.

**How to use this file.** Part A covers the 40 topics in the reference course (credited in the
README). Part B covers topics the course does not teach but a production-grade design needs.
Part C is a set of "if you see X, consider Y" triggers. Part D describes whole-system reference
designs. Part E lists the guardrails against over-engineering. Part F lists known gaps.

**Format for each topic.** *Decision it equips* (when the topic matters), *Key rules and numbers*
(order-of-magnitude, to be labeled as estimates in output), *Trade-off* (what you give up), *Failure
modes*, *Sources* (see `sources.md`).

**A note on numbers.** Figures below are rules of thumb and typical orders of magnitude. The skill
must never present them as measured facts about the user's system. It states them as assumptions
and tells the user to validate with a load test or vendor limits.

---

## Part A. Core topics (coverage baseline)

The reference course groups 40 lessons into 9 modules. Archwright covers each topic below.

### Module 1. Foundations

**A1. How a request travels** (DNS, TCP/TLS, HTTP, load balancer, app, database)
- *Decision it equips:* where latency and failures come from, and which hop to optimize first.
- *Rules:* a cold request pays for DNS lookup, TCP handshake, TLS handshake, then HTTP; connection
  reuse, HTTP/2 multiplexing and CDNs remove most of that. Network time often dominates compute time.
- *Failure modes:* DNS TTLs that are too long for failover, missing keep-alive, chatty
  server-to-database round trips (N+1 queries).

**A2. Latency and throughput**
- *Decision it equips:* what to measure and promise: percentiles, not averages.
- *Rules:* report p50/p95/p99; the tail drives user experience once a request fans out to many
  backends. Little's Law: concurrent requests in flight = arrival rate x average time in system.
  Latency rises sharply as utilization approaches 100% because of queueing (waiting time grows
  roughly like 1/(1 - utilization) in simple queueing models), so size for well under full load.
- *Trade-off:* throughput (batching, queues) often costs latency.
- *Sources:* Tail at Scale, SRE monitoring chapter.

**A3. Napkin math** (capacity estimation)
- *Decision it equips:* whether the system is one server or a hundred, before choosing technology.
- *Rules:* a day is ~86,400 s, round to 10^5 for mental math. Peak is typically 2-3x the daily
  average (higher for event-driven products). Storage grows monotonically; request rate does not.
  Multiply stored data by replication factor (commonly 3). Estimate bytes out (bandwidth) as well as
  requests per second; read-heavy media systems usually hit bandwidth before CPU. Check whether the
  hot data fits in memory (many "big" systems have a hot set of tens of GB).
- *Reference numbers (approximate, hardware-dependent):* memory access ~100 ns, SSD random read
  ~0.1 ms, same-datacenter round trip ~0.5 ms, cross-continent round trip ~100-150 ms, spinning-disk
  seek ~10 ms. 1 Gbit/s is ~125 MB/s.
- *Output rule:* always show the arithmetic and label every input as an assumption.

### Module 2. Scaling

**A4. Vertical vs horizontal scaling**
- *Decision it equips:* buy a bigger machine or add machines.
- *Rules:* vertical is simplest and often right first (no distribution problems) but has a ceiling,
  a price curve that steepens, and a single point of failure. Horizontal needs statelessness or
  partitioned state, plus a load balancer. Do the simple thing until a number says otherwise.

**A5. Load balancing**
- *Decision it equips:* how requests reach many instances.
- *Rules:* L4 (connection-level, fast, dumb) vs L7 (HTTP-aware routing, TLS termination, retries).
  Algorithms: round robin, least connections, weighted, consistent hash (for cache affinity),
  power-of-two-choices (good balance with little coordination). Health checks must test the real
  dependency path without causing cascading failure. Draining connections on deploy.
- *Failure modes:* the load balancer as single point of failure (run it redundantly), slow
  instances that still pass health checks, sticky sessions that unbalance load.

**A6. Stateless services**
- *Decision it equips:* what makes horizontal scaling and safe deploys possible.
- *Rules:* keep no per-user state in instance memory; put sessions, uploads and caches in a shared
  store or in the client (signed tokens). Any instance can serve any request. Twelve-Factor App
  covers the related rules (config in environment, logs as streams, disposable processes).

**A7. Caching**
- *Decision it equips:* protect the database and cut latency for read-heavy, skewed workloads.
- *Rules:* cache-aside is the default (read cache, on miss read DB and fill). Average read time =
  hit_rate x cache_time + (1 - hit_rate) x db_time, so hit rate matters nonlinearly. Invalidate by
  deleting on write (not overwriting) and add a TTL as a safety net; pick TTL from "how stale is
  acceptable". Eviction: LRU default, LFU when bursts of one-off reads would flush favorites. Also
  cache negative results ("not found") to stop random-key probing.
- *Patterns:* write-through, write-behind (risk of loss), refresh-ahead, request coalescing
  ("single flight") to prevent stampedes, jittered TTLs, layered caches (client, CDN, app, DB).
- *Failure modes:* stampede on a hot key's expiry, stale data after missed invalidation, cache as a
  hidden dependency (cold-start overload when it is flushed), unbounded key cardinality.
- *Sources:* Scaling Memcache at Facebook.

**A8. Content delivery networks**
- *Decision it equips:* serve static or cacheable content close to users.
- *Rules:* CDNs cut latency (speed of light is the floor) and offload origin bandwidth. Use
  versioned/fingerprinted URLs so assets can be cached for a very long time; use short TTL plus
  purge for content that changes; consider an origin shield tier to reduce origin hits. Watch cache
  hit ratio, `Vary` headers (they fragment the cache), and cookies on cacheable paths.

### Module 3. Data and storage

**A9. SQL vs NoSQL**
- *Decision it equips:* the primary datastore choice. Default to a relational database unless the
  access pattern clearly says otherwise.
- *Families:* relational (joins, transactions, ad hoc queries), document (nested aggregates,
  flexible schema), key-value (single-key lookups at huge scale), wide-column (huge write volume,
  partitioned by key), graph (relationship traversal), time-series, search (inverted index), vector
  (nearest-neighbor over embeddings), object store (blobs).
- *Rules:* choose by access pattern and consistency need, not by fashion. Polyglot persistence is
  fine but every extra datastore is an operational cost.
- *Trade-off:* flexible schema moves the schema into application code; relational scale-out is
  harder.

**A10. Indexes**
- *Decision it equips:* why the same query takes 2 s or 2 ms; what to index.
- *Rules:* B-tree indexes serve equality, range and ordering. Composite index column order follows
  "equality columns first, then range/sort". A covering index answers a query without touching the
  table. Low-selectivity columns index poorly. Every index slows writes and uses space; index for
  real queries, verified with the query plan. Specialized: inverted (text), geospatial, approximate
  nearest neighbor (vector).
- *Failure modes:* function calls on indexed columns defeat the index, implicit type casts, offset
  pagination on deep pages (use keyset/cursor pagination), unbounded scans.

**A11. Storage engines**
- *Decision it equips:* why some databases favor reads and others writes.
- *Rules:* B-tree engines update pages in place with a write-ahead log (good reads, moderate
  writes). LSM-tree engines buffer writes in memory and flush sorted files, compacting in the
  background (very high write throughput, read and space amplification, compaction stalls). Know
  write amplification and the role of the write-ahead log for durability.

**A12. Replication**
- *Decision it equips:* read scaling, availability, durability.
- *Models:* single-leader (simple, the default), multi-leader (multi-region writes, conflict
  resolution needed), leaderless (quorums: with N replicas, W write acks and R read acks, R + W > N
  gives overlap).
- *Rules:* synchronous replication protects data but adds latency and availability coupling;
  asynchronous is fast but can lose recent writes at failover and exposes replication lag. Lag
  breaks read-your-writes; fix with sticky reads, read-from-leader after a write, or version
  tokens. Failover needs fencing to avoid split brain.

**A13. Sharding (partitioning)**
- *Decision it equips:* when data or write volume outgrows one machine.
- *Rules:* delay it; first try bigger hardware, read replicas, caching, archiving. Strategies:
  range (good for scans, risks hot spots such as "newest ids"), hash (even spread, loses range
  scans), directory/lookup (flexible, extra hop). Shard key choice is the main decision: it must be
  present in most queries and spread load evenly. Hot keys ("celebrity" accounts) need special
  handling (key splitting, caching, dedicated shards).
- *Costs:* cross-shard queries, cross-shard transactions, rebalancing, operational complexity.

**A14. Consistent hashing**
- *Decision it equips:* adding or removing nodes without remapping most keys.
- *Rules:* with hash-mod-N, changing N moves almost everything; on a hash ring, changing the node
  set moves only ~1/N of keys. Virtual nodes smooth the distribution and allow weighted capacity.
  Used in caches, partitioned stores, and request routing. Source: Dynamo paper.

**A15. Unique IDs at scale**
- *Decision it equips:* ID generation without a central bottleneck.
- *Options:* database auto-increment (simple, single point), UUIDv4 (no coordination, random so bad
  for B-tree locality), time-ordered IDs (UUIDv7, ULID), Snowflake-style (timestamp bits + machine
  id + sequence, roughly sortable by time; needs unique machine ids and clock care), block
  allocation from a counter service (each server reserves a range).
- *Rules:* sequential IDs leak volume and are guessable (an enumeration risk); random IDs hurt
  locality. For short codes, encode a unique number in base 62 (7 characters ~ 3.5 x 10^12 values).
  Truncated hashes collide earlier than intuition (birthday bound ~ sqrt of the space).

**A16. CAP and consistency**
- *Decision it equips:* what happens when the network splits, and how strong reads must be.
- *Rules:* during a partition you choose consistency or availability; without one you still trade
  latency against consistency (PACELC). Use precise terms from the Jepsen map: linearizable,
  serializable, snapshot isolation, read committed, causal, eventual. "Eventually consistent" says
  little; state the actual guarantee needed (read-your-writes, monotonic reads, causal order).
- *Rule:* choose consistency per operation, not per system (money movement strong, view counts
  eventual).

**A17. Consensus and leader election**
- *Decision it equips:* how a group agrees on one leader and one history.
- *Rules:* Raft and Paxos tolerate f failures with 2f+1 nodes using majority quorums; leader
  election with terms; log replication. Use an existing system (etcd, ZooKeeper, a managed
  service) for coordination, locks, and leader election; do not hand-roll consensus. Locks need
  fencing tokens, because a paused process can wake up believing it still holds a lease.
- *Cost:* a write needs a majority round trip; cross-region quorums are slow.

**A18. Transactions and isolation**
- *Decision it equips:* correctness under concurrency.
- *Rules:* ACID. Isolation levels trade anomalies for throughput: read committed (default in many
  databases), repeatable read / snapshot isolation (allows write skew), serializable (correct,
  costs retries or locks). Know lost update, write skew, phantom reads. Remedies: atomic updates,
  `SELECT ... FOR UPDATE`, optimistic concurrency (version column and compare-and-set), unique
  constraints as a correctness backstop, serializable for invariants spanning rows.
- *Classic case:* two buyers, one seat. Source: PostgreSQL isolation docs.

**A19. Files and media**
- *Decision it equips:* where blobs live and how they move.
- *Rules:* keep large files out of the relational database; use an object store and keep
  metadata in the database. Upload and download directly from the client to object storage with
  short-lived signed URLs (the app server issues the URL, not the bytes). Multipart/resumable
  uploads for large files. Process media asynchronously (queue plus workers) and serve via CDN.
  Claim-check pattern for large queue payloads. Plan lifecycle rules (tiering, expiry) and virus
  scanning for user uploads.

### Module 4. Communication

**A20. REST, RPC and GraphQL**
- *Decision it equips:* the API style between parties.
- *Rules:* REST/JSON for public and broad-compatibility APIs; gRPC (binary, schema-first,
  streaming) for internal service-to-service; GraphQL when many client types need flexible
  shapes (mind query cost, caching, authorization per field). Design for: cursor pagination,
  versioning and compatibility rules (additive changes only within a version), idempotency for
  unsafe operations, consistent error bodies (RFC 9457), rate-limit signaling, and a published
  contract (OpenAPI, protobuf). Mobile clients on slow networks care about round trips and payload
  size.

**A21. Message queues**
- *Decision it equips:* answer fast, do slow work later, absorb spikes.
- *Rules:* at-least-once delivery is the practical default, so consumers must be idempotent.
  Visibility timeouts, acknowledgments, retries with backoff, dead-letter queues for poison
  messages. Ordering is only guaranteed per partition or per key; global ordering kills
  throughput. Queue depth and age are the key health signals. A queue converts a latency problem
  into a backlog problem: set a bound and a shedding policy.

**A22. Pub/sub and events**
- *Decision it equips:* announce facts and let many consumers react without coupling.
- *Rules:* distinguish events (facts, past tense, many consumers) from commands (requests, one
  consumer). Schema evolution (add optional fields; use a registry), replay from a log for new
  consumers, partition by entity key for per-entity ordering. Costs: harder tracing, eventual
  consistency, hidden dependencies; document who consumes what. Source: Kafka docs.

**A23. Real-time updates**
- *Decision it equips:* how the server tells the client something happened.
- *Options:* polling (simple, wasteful), long polling, Server-Sent Events (one-way, simple,
  proxies like it), WebSocket (two-way, stateful connections). Scaling connections: connections are
  sticky and memory-bound, so a fan-out layer (pub/sub) sits behind connection servers; handle
  reconnect with resume tokens, heartbeats, backpressure on slow clients, and presence.

### Module 5. Reliability

**A24. Redundancy and failover**
- *Decision it equips:* removing single points of failure at the right cost.
- *Rules:* find every single point of failure (load balancer, database, DNS, a shared config
  service, the one person who knows the deploy). Active-active vs active-passive; N+1 capacity;
  spread across availability zones, then regions only if the SLO demands it. Failover that is
  never exercised does not work: test it. State RPO (data you can lose) and RTO (time to recover).
- *Availability math:* 99.9% allows ~8.8 h downtime per year (~43 min per month); 99.99% ~53
  min/year; 99.999% ~5 min/year. Serial dependencies multiply availability downward; redundant
  parallel components raise it.

**A25. Rate limiting**
- *Decision it equips:* fairness and protection from runaway clients and abuse.
- *Algorithms:* token bucket (bursts allowed, most common), leaky bucket (smooth output), fixed
  window (simple, boundary bursts), sliding window log/counter (accurate, more state). Limit per
  user, API key, IP, and per endpoint cost. A distributed limiter needs a shared fast store
  and a plan for when that store is down (fail open or closed per endpoint risk). Return HTTP 429
  with retry guidance.

**A26. Timeouts and retries**
- *Decision it equips:* calling a struggling dependency safely.
- *Rules:* every network call has a timeout, set below the caller's own deadline; propagate
  deadlines. Retry only idempotent operations, with exponential backoff and jitter, a retry budget
  (cap retries as a percentage of traffic), and retries at one layer only (retries at every layer
  multiply load). Circuit breakers stop calling a failing dependency and probe for recovery.
  Bulkheads isolate resource pools so one slow dependency cannot exhaust all threads. Hedged
  requests cut tail latency for idempotent reads. Sources: Builders' Library, Fowler, Azure.

**A27. Observability**
- *Decision it equips:* finding what is wrong, where, and why, fast.
- *Rules:* three signals: metrics (cheap, aggregated), logs (events, structured, with correlation
  ids), traces (a request across services). Method checklists: RED (rate, errors, duration) for
  services, USE (utilization, saturation, errors) for resources, and the four golden signals
  (latency, traffic, errors, saturation). Alert on symptoms tied to SLOs, not on every cause. Watch
  metric cardinality cost. Sources: SRE monitoring chapter, OpenTelemetry.

### Module 6. Architecture

**A28. Monolith vs microservices**
- *Decision it equips:* how to cut the system into deployable units.
- *Rules:* start with a well-structured (modular) monolith; split when team size, deploy
  independence, or divergent scaling/reliability needs justify the cost. Microservices buy
  independent deploy and scaling and cost: network failures, distributed debugging, data
  consistency, versioned contracts, and operational overhead. Draw boundaries around bounded
  contexts (business capabilities that own their data), not around technical layers. The "distributed
  monolith" (services that must deploy together) is the worst of both. Conway's law: structure
  follows team communication.

**A29. Service discovery and gateways**
- *Decision it equips:* how services find each other and how the outside world gets in.
- *Rules:* options: DNS, a registry with health checks, client-side load balancing, a service mesh
  (sidecars handle retries, mTLS, telemetry; adds operational weight). An API gateway handles
  authentication, rate limiting, routing and request shaping at the edge, and must not become a
  logic-heavy bottleneck. Backend-for-frontend (BFF) for different client types.

**A30. Sagas and distributed transactions**
- *Decision it equips:* keeping a multi-service action all-or-nothing without a global transaction.
- *Rules:* two-phase commit blocks on coordinator failure and couples availability, so it is
  rarely used across services. A saga is a sequence of local transactions with compensating actions
  for rollback. Orchestration (a coordinator drives steps; easier to follow) vs choreography
  (events drive steps; less coupling, harder to see). Every step and every compensation must be
  idempotent and retryable; some actions cannot be undone, so order steps with the hardest-to-undo
  last. Use the transactional outbox to publish events atomically with the local write.
  Sources: Azure Saga, microservices.io.

**A31. Batch and stream processing**
- *Decision it equips:* how to compute over huge volumes of events.
- *Rules:* batch (periodic, simple, reprocessable, higher latency) vs stream (continuous, low
  latency, harder semantics). Streaming needs windowing, event time vs processing time,
  watermarks for late data, state checkpointing, and idempotent or transactional sinks. "Exactly
  once" effects are achieved by at-least-once delivery plus idempotent processing. Reprocessing
  ability (keep the raw log) is a major safety net.

### Module 7. Security

**A32. Authentication**
- *Decision it equips:* proving who someone is.
- *Rules:* never store plaintext passwords; use a memory-hard slow hash (Argon2id, or bcrypt/scrypt
  with sound parameters) with per-user salt. Prefer delegated identity (OIDC) and passkeys/MFA for
  sensitive systems. Sessions (server-side, revocable) vs signed tokens (stateless, hard to
  revoke; keep short-lived plus refresh). OAuth 2.0 authorization code flow with PKCE for apps.
  Rate-limit and monitor login. Sources: NIST 800-63B, OWASP, RFC 6749/9700.

**A33. Authorization**
- *Decision it equips:* what an authenticated principal may do.
- *Rules:* check on the server for every request and every object (broken object-level
  authorization is a top API risk). Models: RBAC (roles), ABAC (attributes/policies), ReBAC
  (relationships, as in Google's Zanzibar). Deny by default; centralize policy; log decisions.
  Multi-tenant systems need tenant id enforced in every query path (consider row-level security).

**A34. Encryption and secrets**
- *Decision it equips:* protecting data in transit, at rest, and the keys themselves.
- *Rules:* TLS everywhere (TLS 1.2+; prefer 1.3), mTLS between internal services where warranted.
  Encrypt at rest via the storage layer; for sensitive fields use envelope encryption with a key
  management service. Secrets live in a secrets manager, not in code, images or logs; rotate
  them; give each service the minimum permissions. Hash vs encrypt vs sign are different tools.

### Module 8. Shipping

**A35. Testing**
- *Decision it equips:* knowing a change is safe before users find out.
- *Rules:* many fast unit tests for logic, fewer integration tests with real dependencies,
  very few end-to-end tests (test pyramid). Contract tests between services, load tests against
  the napkin-math targets, and failure-injection tests for resilience claims. Keep external
  systems behind small interfaces so core logic is testable. Flaky tests are a defect.

**A36. CI/CD and deployments**
- *Decision it equips:* getting changes out fast and backing out faster.
- *Rules:* trunk-based flow with automated build, test, scan, deploy. Strategies: rolling,
  blue-green (instant switch, double capacity), canary (small slice first, automatic rollback on SLO
  breach), feature flags (decouple deploy from release). Database changes use expand/contract
  (parallel change) so old and new code run side by side. Every deploy must be reversible, or
  explicitly flagged as not. Track DORA metrics.

### Module 9. Whole systems

**A37. HLD and LLD**
- *Decision it equips:* the two zoom levels. HLD: which components, what they own, how they
  communicate, where data lives, what happens on failure. LLD: modules, interfaces, tables, state
  machines, algorithms, error handling for one component. HLD fixes the contract at each box edge;
  LLD decides how to keep it. Work top-down and dive only where the hard problems are.

**A38-A40. Design walkthroughs** (URL shortener, news feed, chat). See Part D for reference
designs written in our own words.

### Course inventory table (for traceability)

| Module | Lessons |
| - | - |
| 1 Foundations | How a request travels; Latency and throughput; Napkin math |
| 2 Scaling | Vertical vs horizontal; Load balancing; Stateless services; Caching; Content delivery |
| 3 Data and storage | SQL vs NoSQL; Indexes; Storage engines; Replication; Sharding; Consistent hashing; Unique IDs; CAP and consistency; Consensus and leaders; Transactions and isolation; Files and media |
| 4 Communication | REST, RPC and GraphQL; Message queues; Pub/sub and events; Real-time updates |
| 5 Reliability | Redundancy and failover; Rate limiting; Timeouts and retries; Observability |
| 6 Architecture | Monolith vs microservices; Service discovery and gateways; Sagas and distributed transactions; Batch and stream processing |
| 7 Security | Authentication; Authorization; Encryption and secrets |
| 8 Shipping | Testing; CI/CD and deployments |
| 9 Whole systems | HLD and LLD; Design a URL shortener; Design a news feed; Design a chat system |

The course's Practice, Design Lab and Cheatsheets tabs were not built on the check date, so they
contribute nothing to this inventory.

---

## Part B. Beyond the course

These are required for "robust, durable, industry-ready" and are absent from the course.

**B1. Requirements engineering and quality attribute scenarios**
- Turn vague goals into testable scenarios: *source, stimulus, environment, artifact, response,
  response measure* (ATAM style). Example: "when a payment provider is down for 10 minutes
  (stimulus), checkout still accepts orders into a queue (response), with zero lost orders
  (measure)". Build a utility tree and rank scenarios by business importance and technical risk.
  Separate functional scope from NFRs, and list explicit non-goals.
- Sources: SEI ATAM, ISO/IEC 25010, Well-Architected pillars.

**B2. SLIs, SLOs, SLAs and error budgets**
- SLI = a measured indicator; SLO = a target for it; SLA = a contractual promise with
  consequences. The error budget is the unreliability the SLO permits; spending it on releases and
  experiments is intended. Pick SLOs per user journey, not per server. Alert on budget burn rate.
  A system can be too reliable for its purpose; reliability costs money.
- Sources: SRE book (Embracing Risk, SLOs), SRE workbook.

**B3. Resilience pattern catalog** (Nygard, Azure)
- Timeout, retry with backoff and jitter, circuit breaker, bulkhead, load shedding, fail fast,
  graceful degradation (serve stale or partial), fallback, steady-state (purge logs and data
  before disks fill), health endpoint monitoring, queue-based load leveling, throttling, hedged
  requests, idempotent receiver, dead-letter queue. Order of wrapping matters: rate limiter,
  circuit breaker, bulkhead, timeout, retry is a common chain.
- Antipatterns: unbounded queues and thread pools, retry storms, synchronized cron spikes,
  cascading failure through shared resources, missing back-pressure, blocking calls without
  timeouts.

**B4. Backpressure and load shedding**
- When arrival rate exceeds capacity something must give: bound queues, reject early with a
  clear error (HTTP 429/503 with `Retry-After`), prioritize critical traffic over best-effort,
  and degrade features before failing. Autoscaling is not a substitute (it is slow and has
  limits). Source: SRE handling-overload and cascading-failures chapters.

**B5. Idempotency and exactly-once effects**
- Idempotency keys for unsafe operations (payments, order creation): client generates a key,
  server stores the key with the result and returns the stored result on replay; make key
  storage and the business write atomic. Natural idempotency (PUT, upserts, set-state not
  increment). Deduplicate consumers by message id. Source: Stripe idempotency write-up.

**B6. Transactional outbox, inbox, and change data capture**
- Problem: you cannot atomically write to a database and publish to a broker. Outbox: write the
  event row in the same local transaction, and a relay (poller or CDC) publishes it with
  at-least-once delivery. Inbox/dedupe table on the consumer side. Source: microservices.io.

**B7. Domain-driven design essentials**
- Ubiquitous language, bounded contexts, aggregates (consistency boundaries, one transaction per
  aggregate), context maps (customer-supplier, anti-corruption layer). Use to place service and
  data boundaries; avoid sharing a database across contexts. Source: Fowler.

**B8. CQRS and event sourcing**
- CQRS separates the write model from one or more read models; useful when read and write
  shapes or loads differ greatly. Event sourcing stores state changes as an append-only log;
  gives audit and replay, costs: schema evolution of events, snapshotting, eventual consistency of
  projections, higher learning curve. Both are optional heavy tools; recommend only with a stated
  need (audit trail, temporal queries, divergent read models). Sources: Fowler, Azure.

**B9. Multi-region, disaster recovery and data residency**
- DR tiers by RPO/RTO: backup and restore, pilot light, warm standby, active-active. Single-region
  multi-AZ is the default; go multi-region only for stated availability, latency, or residency
  requirements. Active-active needs conflict resolution or region-affinity of data. Test restores:
  an untested backup is not a backup. Consider data residency rules and cross-region egress cost.

**B10. Threat modeling**
- Draw data flows and trust boundaries, then walk STRIDE categories per element. Prioritize by
  impact; map each mitigation to a control (authn, authz, validation, encryption, rate limit,
  audit). Cover abuse cases, not only attacks (public link and upload services often
  suffer from misuse before they suffer from load). Include supply chain and secrets. Sources: OWASP, Microsoft STRIDE.

**B11. Privacy, compliance and data lifecycle**
- Classify data (PII, financial, health). Minimize collection, define retention and deletion
  (including backups and derived data), encrypt and audit access, support export/erasure requests.
  Scope reduction (use a payment provider so card data never touches your servers). Frameworks to
  name when relevant: GDPR, PCI DSS, HIPAA, SOC 2. Do not give legal advice; flag for review.

**B12. Cost and FinOps**
- Cost is a quality attribute. Estimate monthly cost of the main components (compute, storage,
  egress, managed services, observability). Egress and cross-AZ traffic surprise people; logs and
  metrics cardinality can cost more than compute. Right-size, use reservations or savings plans
  for steady load, tier cold data, and set budgets and alerts. Source: FinOps framework.

**B13. Schema and API evolution**
- Backward and forward compatibility rules (add optional fields; never reuse field numbers or
  change meaning), expand/contract migrations, online schema changes with no long locks,
  consumer-driven contract tests, deprecation policy with telemetry on old versions.

**B14. Capacity planning and autoscaling**
- Load test to find the knee of the latency curve; size with headroom for failure of one
  zone plus peak. Autoscale on a leading signal (queue depth, concurrency) not only CPU; warm-up
  and scale-in delays; scale limits of dependencies (database connections). Connection pooling
  and its limits.

**B15. Chaos engineering and game days**
- Define steady state, hypothesize, inject realistic failures (instance, zone, dependency latency),
  limit blast radius, automate. Validate failover, backups, and alert paths on a schedule.
  Source: Principles of Chaos Engineering.

**B16. Incident response and operability**
- Runbooks per alert, on-call design, severity levels, blameless postmortems, incident
  timelines, follow-up actions tracked. "Operability" is a design requirement: dashboards, health
  endpoints, safe feature flags, kill switches, admin tooling.

**B17. Multi-tenancy**
- Models: shared everything with tenant id, schema per tenant, database per tenant, dedicated
  stack. Trade isolation and noisy-neighbor protection against cost and operational load. Enforce
  tenant scoping in one place (middleware, row-level security). Per-tenant quotas and rate limits.

**B18. Search and analytics systems**
- Inverted indexes, relevance, indexing pipelines kept in sync with the source of truth
  (via CDC or events, accept lag), reindexing strategy. OLTP vs OLAP separation: do not run heavy
  analytics on the primary; use replicas, a warehouse, or a column store.

**B19. Geospatial and time-series data**
- Geohash/quadtree/S2-style cell indexing for proximity queries; time-series stores with
  downsampling and retention; write-heavy ingestion with batching; hot/cold tiering.

**B20. Payments, ledgers and financial correctness**
- Double-entry ledger (immutable entries that sum to zero), idempotent payment calls,
  reconciliation jobs with the provider, money as integer minor units, explicit state machines for
  payment lifecycle, never trust the client for amounts. Prefer strong consistency here.

**B21. Notifications and email/push delivery**
- Fan-out via queues, per-channel providers, user preferences and quiet hours, deduplication,
  rate limits per recipient, retries with provider failover, delivery receipts, unsubscribe
  compliance.

**B22. Offline-first, sync and conflict resolution**
- Local-first clients, change logs, last-writer-wins vs merge strategies, vector clocks or
  CRDTs for concurrent edits, idempotent sync endpoints, resumable sync.

**B23. AI/LLM-backed system architecture** (increasingly common in requests)
- Gateway in front of model providers (timeouts, retries, fallback providers, caching, cost caps,
  per-tenant limits); retrieval-augmented generation (ingest, chunk, embed, vector index, rerank,
  cite); async job pattern for slow generations with streaming; prompt and model versioning;
  evaluation pipelines and regression sets; guardrails and input/output filtering; PII handling;
  observability of token usage, latency, and quality. Treat the model as an unreliable, slow, costly
  dependency with non-deterministic output.

**B24. Evolutionary architecture and technical debt**
- Fitness functions (automated checks for architectural properties such as dependency direction,
  latency budgets), reversible decisions first, record decisions as ADRs with revisit triggers,
  strangler-fig migration from legacy, deliberate and tracked debt.

**B25. Build vs buy and vendor lock-in**
- Prefer managed services for undifferentiated heavy lifting (queues, databases, identity) unless
  cost, control, or portability says otherwise. Evaluate exit cost: data export, proprietary APIs.
  Document the dependence and the fallback.

---

## Part C. Decision triggers (the skill's routing table)

The skill should reach for a technique when it sees the trigger, and say so explicitly. A
technique with no trigger is not recommended.

| If the requirement or number says... | Consider... | Do not reach for it when... |
| - | - | - |
| Read-heavy (reads >> writes), skewed popularity | Cache-aside, CDN, read replicas | The data is write-heavy or unique per request |
| Read QPS exceeds one database comfortably | Read replicas, then caching | Reads need strict read-your-writes (route those to the leader) |
| Write volume or data size exceeds one node after cheaper fixes | Partition/shard by a high-cardinality key | You have not tried bigger hardware, indexing, archiving |
| Slow work in a user request path | Queue plus worker, return 202 | The user needs the result immediately and it is fast |
| Many independent consumers of one fact | Pub/sub or log | One consumer, simple call is enough |
| Multi-step business action across services | Saga with idempotent steps and outbox | A single database transaction can cover it (keep it in one service) |
| Money, inventory, seats, uniqueness | Strong consistency, transactions, unique constraints | Counters, view counts, feeds where staleness is fine |
| Traffic spikes beyond capacity | Queue-based leveling, rate limiting, load shedding | Steady, predictable load |
| A dependency is slow or flaky | Timeout, bounded retry with jitter, circuit breaker, bulkhead, fallback | The call is not idempotent and you cannot make it so |
| Large files or media | Object store, signed URLs, CDN, async processing | Files are small and rarely used (a database blob may do) |
| Global users with latency targets | CDN, regional read replicas, edge caching | All users are in one region |
| Hard availability SLO (>= 99.95%) | Multi-AZ, no single point of failure, tested failover | A weekly maintenance window is acceptable |
| Region-level survival required | Multi-region with explicit RPO/RTO | The SLO is met by multi-AZ |
| Audit trail or time travel is a requirement | Event sourcing or append-only history | You only need a "last modified" field |
| Read and write shapes diverge a lot | CQRS read models | Simple CRUD |
| Many teams, independent release needs | Service boundaries by bounded context | One small team (stay a modular monolith) |
| Untrusted users, public endpoints | Threat model, authn/authz, rate limits, input validation, WAF as one layer | Internal tool behind strong network and identity controls (still authorize) |
| Sensitive personal data | Classification, minimization, encryption, retention policy, access audit | No personal data stored |
| Real-time push to clients | SSE or WebSocket plus pub/sub fan-out | Seconds of staleness are fine (poll) |
| Search over text | Inverted-index engine fed by events/CDC | A simple `LIKE` on a small table |
| Unknown scale | Start simple, define scale triggers and a revisit plan | You have real numbers that say otherwise |

---

## Part D. Reference designs (our own words)

Each reference design must be written as a full archwright output (see the build guide): a
requirements table, napkin math, diagram, flow, decisions with rejected alternatives, failure
modes, and a code skeleton. The method is: requirements, numbers, simplest design, find the
bottleneck, fix it, repeat.

Minimum set for v1 (chosen to exercise most Part A and B topics):

1. **URL shortener.** Read-heavy (hundreds of reads per write), tiny immutable records. Key
   decisions: ID/code generation (counter-based base-62 plus a reversible shuffle, or random code
   with unique-constraint retry; reject truncated hash because of collisions), 301 vs 302
   (permanent lets browsers cache and hides clicks; temporary keeps control and analytics), cache
   plus negative caching, key-value store partitioned by hashed code, click analytics off the
   critical path via a stream, abuse defenses (rate limits, destination scanning, expiry). Design
   for misuse (phishing links, scraping) alongside traffic.
2. **News feed / timeline.** Decision: fan-out on write (precompute feeds; fast reads, costly for
   celebrity accounts) vs fan-out on read (cheap writes, slow reads) vs hybrid (push for normal
   accounts, pull for celebrities). Ranking, pagination by cursor, cache of recent feeds,
   backfill when a user follows someone.
3. **Chat / messaging.** Persistent connections at scale (connection tier, pub/sub routing), per-
   conversation ordering (sequence numbers or time-ordered ids), delivery guarantees
   (at-least-once plus client dedupe by message id), offline storage and push notifications,
   presence, read receipts, group fan-out, media via object store.
4. **E-commerce checkout / order flow** (not in the course). Inventory reservation, payment saga
   with compensation, idempotency keys, outbox, strong consistency for stock and money.
5. **File storage / media sharing** (touches the course's PhotoShare estimate). Upload via signed
   URLs, async transcoding, CDN, metadata store, lifecycle tiers, abuse scanning.
6. **Rate limiter as a service**, **notification service**, **API gateway**: small components that
   are common interview and production asks.
7. **Existing-repo review:** a procedure rather than a design (see build guide, "review mode").

For each, store the numbers used as *example inputs*, not as truths, and link the decisions to
Part C triggers.

---

## Part E. Guardrails against over-engineering and slop

The skill must actively resist these failure patterns:

- **Résumé-driven design.** No Kafka, Kubernetes, microservices, multi-region, or sharding
  without a number or requirement from Part C that justifies it. The default answer to "do we need
  X" is "not yet, here is the trigger".
- **Fake precision.** Never present estimates as facts. Show inputs, arithmetic, and ranges.
- **Missing the data model.** Many bad designs draw boxes and never define the entities, keys,
  and access patterns. The data model and access patterns come before the datastore choice.
- **Missing failure thinking.** Every component gets "what if it is down, slow, or wrong?"
- **Single-axis optimization.** State the quality attributes in tension (for example consistency
  vs availability vs cost) and what was traded.
- **Unscoped scale.** If the user gives no scale, ask or assume a stated tier (prototype, 10^3,
  10^5, 10^7 users) and show how the design changes between tiers.
- **Ignoring the existing stack.** In a repo, inspect first; recommend changes incrementally
  (strangler, expand/contract) rather than rewrites.
- **Security as an afterthought.** Authn/authz, secrets, input validation, rate limiting, and abuse
  cases appear in the main design, not a footnote.
- **Invented facts.** If the skill is unsure of a vendor limit or price, it says so and points to
  the vendor docs.

---

## Part F. Known gaps and open research tasks

- Per-vendor limits and prices (cloud services change often): the skill should look them up when
  it has web access, otherwise state assumptions and tell the user to confirm.
- Domain-specific guidance (healthcare, fintech regulation, gaming, IoT) is out of v1 scope and
  should be added as separate optional reference packs.
- Verify rule-of-thumb numbers in Part A against primary sources before they ship in `references/`.
- Add references on data engineering (lakehouse, orchestration) and ML platform design if the
  audience asks.
