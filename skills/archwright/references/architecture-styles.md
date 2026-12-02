# Architecture styles

When to read this: choosing or comparing an architecture style (monolith, microservices, event-driven,
serverless, CQRS, pipelines, cell-based, and so on), judging whether a style fits the team and the
load, or planning a migration between styles.

## Contents
1. Selection rules
2. Style table
3. Combining styles
4. Migration styles
5. Questions that decide the style

## 1. Selection rules

1. Default to a modular monolith unless a trigger in `decisions-playbook.md` says otherwise.
2. Choose from requirements and team capacity, never from fashion or résumé value.
3. State what the style costs in operations, testing, and debugging, and whether this team can pay it.
4. Combine styles on purpose and say which part follows which style.
5. Every style change must name its trigger and its rollback.

## 2. Style table

| Style | Fits when | Avoid when | Main trade-off |
| - | - | - | - |
| Layered (n-tier) | Conventional CRUD, small teams, clear UI, logic, data split | Parts need independent scaling or deploy | Simple and familiar; change ripples across layers |
| Modular monolith | Most new products; one to a few teams; boundaries wanted without network cost | Parts need different runtimes, scaling, or release cadence under high load | One deploy, strong consistency, easy refactor; needs discipline to keep modules separate |
| Service-based (few coarse services) | Medium organizations with several domains; a shared database is tolerable | Many fine-grained independent teams | Some independent deploy with less distributed complexity |
| Microservices | Many teams, independent deploy and scale, clear bounded contexts, strong platform and operations maturity | Small team, unclear domain, weak tooling | Autonomy and targeted scaling vs network failure, data consistency, operational load |
| Event-driven (pub/sub, streaming) | Decoupled consumers, fan-out, audit trail, asynchronous integration, spiky load | Strict request and response needing immediate consistency | Loose coupling and resilience vs tracing, eventual consistency, ordering, duplicates |
| Serverless (functions, managed services, backend-as-a-service) | Spiky or low traffic, small teams, event glue | Steady high load (cost), long-running or very latency-sensitive work, heavy local state | Little operations and pay-per-use vs cold starts, limits, vendor coupling, harder local testing |
| Hexagonal (ports and adapters; clean, onion) | Domain logic must stay independent of frameworks and I/O | Throwaway scripts | Testability and replaceable infrastructure vs more indirection |
| CQRS and event sourcing | Divergent read and write models; audit and replay needs | Plain CRUD | Heavy; adopt only with a stated need |
| Pipes and filters, batch ETL or ELT | Scheduled data movement and reporting | Low-latency per-event decisions | Simple, reprocessable, higher latency |
| Lambda and Kappa architectures | Need history plus real-time views (Lambda) or one stream-first path with replay (Kappa) | Small data | Lambda duplicates logic in two paths; Kappa needs a durable replayable log |
| Lakehouse, warehouse, data mesh | Analytics and ML at scale; many data-producing teams (mesh) | Small data, one team | Central consistency vs domain ownership; governance cost |
| Space-based (in-memory data grid) | Extreme spiky load without a database bottleneck | Normal workloads | Elastic and fast vs complexity and consistency work |
| Cell-based | Limit blast radius; each cell is a full stack serving a slice of users | Small systems | Failure isolation and safe rollout vs capacity inefficiency and a routing layer |
| Microkernel (plugin) | Stable core with many extensions | Fixed feature sets | Extensibility vs plugin contract stability |
| Edge-first, static plus API | Content-heavy, global, mostly cacheable | Per-request personalization at origin | Speed and cost vs cache invalidation complexity |
| Multi-tenant SaaS | Many customers on one platform | One customer | Isolation vs cost (models: shared, schema per tenant, database per tenant, dedicated stack) |
| Mobile and offline-first backend (with BFF) | Unreliable networks; many client types | Server-rendered web only | Sync and conflict handling |
| IoT and telemetry ingestion | Many devices sending small frequent messages | Low-volume integrations | Needs a protocol gateway, device identity, buffering, time-series store, backpressure |
| ML platform and LLM applications | Training, serving, retrieval pipelines | No ML component | Treat models as slow, costly, non-deterministic dependencies |

## 3. Combining styles

A common sound combination: modular monolith for the core domain, event-driven edges for
integrations and notifications, a managed queue for slow work, and a read-optimized store only
where read load demands it. Name the boundary between styles and the contract that crosses it.

## 4. Migration styles

- Strangler fig: route traffic gradually from the old system to the new one behind a facade.
- Anti-corruption layer: translate between old and new models so the new design is not polluted.
- Branch by abstraction: introduce an interface, build the new implementation behind it, switch.
- Expand and contract (parallel change) for data and APIs: add new, migrate readers and writers,
  remove old.
- Parallel run with comparison before cutover, when correctness is critical.
- Prefer reversible steps. A full rewrite needs an explicit, numbered justification.

## 5. Questions that decide the style

- How many teams must ship independently, and how often?
- Which parts have very different load, availability, or consistency needs?
- Is the domain understood well enough to draw stable boundaries?
- Does the team have the platform and on-call maturity for distributed operation?
- What must be strongly consistent, and what may be eventually consistent?

If most answers are "one team, one cadence, uniform load, domain still changing," the answer is a
modular monolith.

Sources: https://learn.microsoft.com/en-us/azure/architecture/guide/architecture-styles/,
https://martinfowler.com/articles/microservices.html, https://martinfowler.com/bliki/MonolithFirst.html,
https://microservices.io/patterns/index.html.
