# Backend decisions catalog

When to read this: planning a whole backend, checking that a design has made every decision it needs,
or answering "what should I decide for X". Each row names a decision, the default for a small to
medium system, the trigger that changes the default, and the reference file with the detail.

The first nine parts follow the module and lesson order of the free course "Designed to Scale"
(https://designed-to-scale.vercel.app/, lesson links in the form `#/<lesson>/1`, checked 2026-12-02).
The wording here is our own; read the lesson for the full explanation. Part 10 lists backend decisions
the course does not cover.

## Contents
1. Foundations
2. Scaling
3. Data and storage
4. Communication
5. Reliability
6. Architecture
7. Security
8. Shipping
9. Whole systems
10. Beyond the course
11. How to use this catalog in an answer

## 1. Foundations

| Lesson | Decision | Default | Change when | Detail |
| - | - | - | - | - |
| request-lifecycle | Latency budget per hop (DNS, connect, server, database, transfer) | Write the hop list; network round trips dominate | A distant audience or a slow query eats the budget | `topic-foundations-and-scaling.md` |
| latency-throughput | Target latency percentile and throughput; batching | p95 or p99 target; no batching | Throughput matters more than per-item latency | `estimation.md` |
| napkin-math | Whether one machine is enough | Compute average, peak, storage, bandwidth | Numbers exceed one machine with headroom | `estimation.md`, `scripts/napkin.py` |

## 2. Scaling

| Lesson | Decision | Default | Change when | Detail |
| - | - | - | - | - |
| vertical-horizontal | Bigger machine or more machines | Vertical first for the database, horizontal for stateless compute | Hardware ceiling, single point of failure, or idle cost at night | `topic-foundations-and-scaling.md` |
| load-balancing | Balancing algorithm and balancer redundancy | Managed balancer, round robin or least outstanding requests | Requests vary in cost; long-lived connections | `topic-foundations-and-scaling.md` |
| stateless | Where sessions and files live | Shared store for sessions, object storage for files | Never keep them on one instance | `data-management.md` |
| caching | What to cache, invalidation, eviction, stampede and miss handling | Cache-aside with time to live; single-flight refill; cache negative results briefly | Read load far above write load, or a slow source | `topic-caching-and-delivery.md` |
| cdn | Edge caching and cache busting | Static assets on a CDN with versioned names | Never cache personal responses | `topic-caching-and-delivery.md`, `data-management.md` |

## 3. Data and storage

| Lesson | Decision | Default | Change when | Detail |
| - | - | - | - | - |
| sql-nosql | Relational or another model; search | Relational database; add a search engine for full text | Access pattern is key-value at huge scale, or documents with no joins | `topic-data-stores.md` |
| indexes | Which indexes | One per real query; drop unused | Writes slow down; queries use functions or wildcards | `data-management.md` |
| storage-engines | Durability setting; B-tree or LSM | Engine default with synchronous commit | Write firehose favors LSM; "saved" must survive a crash | `topic-data-stores.md` |
| replication | Replicas, sync or async, failover | Managed standby in another zone; async read replica for reports | Read load or reporting load on the primary | `topic-data-stores.md`, `data-management.md` |
| sharding | Whether and how to split data | Do not shard; scale up and add replicas | One machine cannot hold the data or the writes; choose a key that avoids hot spots | `topic-data-stores.md` |
| consistent-hashing | How keys map to nodes | Managed service handles it | You run your own partitioned cache or store | `topic-foundations-and-scaling.md` |
| unique-ids | ID scheme | Database sequence internally; UUID version 7 when distributed or public | IDs must not reveal counts; clocks may step back | `data-management.md` |
| cap | Consistency during a network split | Consistent for money and inventory; available for feeds and counts | Per operation, not per system | `topic-consistency-and-scale.md` |
| consensus | Leader election and locks | Use a managed store or the database; fencing tokens for locks | You build coordination yourself (rarely) | `topic-consistency-and-scale.md` |
| transactions | Isolation and locking | Read committed plus conditional updates or row locks for invariants | Races on inserts, deadlocks, locks held during slow calls | `data-management.md` |
| files | File storage, upload path, tiers, access | Object storage, pre-signed direct upload, private by default | Large files (resumable), cold data (lifecycle), public assets (CDN) | `data-management.md` |

## 4. Communication

| Lesson | Decision | Default | Change when | Detail |
| - | - | - | - | - |
| apis | REST, RPC, or GraphQL; versioning | REST with JSON and OpenAPI; additive changes only | Internal high-volume calls (RPC); many client shapes (GraphQL with cost limits) | `topic-api-and-operations.md` |
| queues | Move slow work out of the request | Managed queue, at-least-once, idempotent workers | Work over about a second, or a dependency that can be down | `topic-messaging-and-async.md` |
| pubsub | Events to many consumers | Outbox plus pub/sub | More than one consumer needs to react | `topic-messaging-and-async.md` |
| realtime | Push transport | Server-sent events or WebSocket; store-and-forward for offline clients | Polling cost at scale | `topic-api-and-operations.md` |

## 5. Reliability

| Lesson | Decision | Default | Change when | Detail |
| - | - | - | - | - |
| redundancy | Copies, zones, failover; correlated failures | Multiple zones; no unaccepted single point of failure | Target above what one zone gives; a bad deploy hits every copy (canary) | `design-review-checklist.md` |
| rate-limiting | Limits per user, key, tenant; shared counter | Token bucket at the gateway, 429 with retry hint | Many gateways need one budget; one tenant's users share a limit | `topic-reliability.md` |
| timeouts-retries | Timeouts, retries, breakers | Timeout below the caller's, capped retries with jitter at one layer | Retry storms; slow dependency | `topic-reliability.md` |
| observability | Metrics, logs, traces, alerts | OpenTelemetry; alerts on SLO symptoms | Multi-service paths need tracing | `topic-api-and-operations.md` |

## 6. Architecture

| Lesson | Decision | Default | Change when | Detail |
| - | - | - | - | - |
| microservices | Monolith or services | Modular monolith | Many teams need independent releases; parts scale very differently | `architecture-styles.md` |
| service-discovery | Discovery, gateway, readiness | Platform discovery; readiness probes; one gateway for cross-cutting needs | Several services or teams | `architecture-styles.md` |
| sagas | Multi-service transactions | Avoid by keeping the data together; else a saga with compensations | Work spans services that own their data | `topic-messaging-and-async.md` |
| batch-stream | Batch or stream processing | Batch on a schedule from a replica or warehouse | Freshness under minutes; handle late and duplicate events, skew, lag | `topic-data-pipelines.md` |

## 7. Security

| Lesson | Decision | Default | Change when | Detail |
| - | - | - | - | - |
| authentication | Identity, password storage, sessions or tokens | Managed identity provider or OpenID Connect; slow password hashing; MFA; short-lived tokens | Phishing risk (passkeys); stolen tokens (rotation, binding) | `topic-security.md` |
| authorization | Object-level checks, roles, service permissions | Check ownership on every object server side; least privilege per service | Clients send role fields (ignore them); a service acts for a user (confused deputy) | `topic-security.md` |
| encryption | Transport, rest, secrets, certificates | TLS everywhere; managed keys; secrets manager; automated certificate renewal | Compliance needs customer-managed keys; backups must be encrypted too | `topic-security.md`, `data-management.md` |

## 8. Shipping

| Lesson | Decision | Default | Change when | Detail |
| - | - | - | - | - |
| testing | Test levels and what gates a merge | Unit, integration with a real database, contract tests, a load test before launch | Flaky tests (fix or quarantine) | `topic-testing.md` |
| cicd | Pipeline, rollout, migrations | One artifact promoted through stages; rolling or canary; expand-and-contract migrations | A migration would break the running version | `topic-api-and-operations.md`, `data-management.md` |

## 9. Whole systems

| Lesson | Decision | Default | Change when | Detail |
| - | - | - | - | - |
| hld-lld | Level of design for the question | High level first, then low level for the hardest parts | Designing details before the shape is settled | `system-blueprint.md` |
| design-url-shortener | Code generation, redirect type, abuse | See reference design | | `assets/worked-example.md` |
| design-news-feed | Fan-out on write or read | Hybrid for very large followings | | `designs/news-feed.md` |
| design-chat | Connection routing, offline delivery, deduplication | See reference design | | `designs/chat.md` |

## 10. Beyond the course

| Area | Decision | Default | Detail |
| - | - | - | - |
| Backups and recovery | Method, copies, RPO and RTO per data class, drills | 3-2-1 with an immutable copy; PITR; quarterly restore drill | `data-management.md` |
| Migrations | How schema changes ship | Versioned, expand and contract, rehearsed | `data-management.md` |
| Connection management | Pool size and pooler | Pool per instance; pooler for serverless | `data-management.md` |
| Multi-tenancy | Isolation model | Shared tables with a tenant column and row-level security | `topic-security.md` |
| Background jobs and scheduling | Scheduler, locking, idempotency | Managed scheduler; one run at a time; idempotent jobs | `system-blueprint.md` |
| Configuration and feature flags | Where settings live; gradual rollout | Environment variables plus a flag service | `standards-and-principles.md` |
| Email and notifications | Provider, deliverability, bounces | Managed provider; SPF, DKIM, DMARC; suppression list | `designs/notification-service.md` |
| Payments | Provider integration | Hosted checkout; webhooks verified and deduplicated | `designs/wallet.md` |
| Bookings and capacity | Preventing oversell, holds, waitlists | Conditional update; expiring holds; outbox-driven promotion | `designs/booking.md` |
| Search | Engine and sync | Database full text first; search engine fed from the outbox | `topic-data-stores.md` |
| Time and money handling | Storage formats | UTC plus zone; integer minor units | `data-management.md` |
| Hosting and production | Platform, services, go-live | Managed platform; scored services; readiness gates | `production-planning.md`, `service-selection.md` |
| Cost | Budget and alerts | Estimate first; budget alerts; egress watched | `cloud-foundations.md` |
| Compliance and privacy | Data map, retention, deletion | Ask; minimize data; deletion path through every copy | `data-management.md`, `topic-security.md` |
| AI features | Model calls, retrieval, evaluation | Managed model API behind a gateway; evaluation set | `topic-ai-systems.md` |

## 11. How to use this catalog in an answer

For a whole-backend plan, walk the catalog and make sure each relevant row has a choice somewhere in
the answer: a decision block for the important ones, a line in the relevant section for the defaults.
Rows that do not apply can be skipped silently. When a default is chosen, a short phrase is enough
("sessions in the shared store (default)"); a non-default choice always gets a decision block.
