# Standards, principles, and patterns

When to read this: every standard or deep design, every production plan, and every feature design.
It lists the recognized standards each part of the answer follows, the design principles to apply and
how they show up in a design, and the named pattern for each recurring problem. Use the standard way
first; deviate only with a decision block that says why.

## Contents
1. The rule
2. Standard for each part of the answer
3. Design principles and how they show in a design
4. Architecture patterns
5. Patterns by problem
6. Anti-patterns to name and avoid
7. The "Follows" line

## 1. The rule

Prefer the recognized, documented way over an invented one. When the design uses a standard or a
named pattern, call it by its name so the reader can look it up. A pattern is used only when its
trigger is present (`decisions-playbook.md`); naming a pattern is not a reason to add it. When the
design departs from a standard, write a decision block whose "Because" gives the requirement or
number that forces the departure.

## 2. Standard for each part of the answer

| Part | Standard or method | Use it for |
| - | - | - |
| Requirements | Quality attributes in ISO/IEC 25010 (unverified link; cite by name) and quality attribute scenarios (source, stimulus, response, measure) | Naming and measuring non-functional requirements |
| Diagrams | C4 model: context, container, component, code (https://c4model.com/) | Levels of zoom; section 3 is the container level |
| Design document | arc42 template (https://arc42.org/overview) | Section order when writing files |
| Decisions | Architecture decision records, MADR format (https://adr.github.io/madr/) | One file per decision |
| Application setup | Twelve-Factor App (https://12factor.net/) | Config in environment, stateless processes, logs as streams, disposability |
| HTTP APIs | HTTP semantics RFC 9110 (https://www.rfc-editor.org/rfc/rfc9110), OpenAPI (https://spec.openapis.org/oas/latest.html) | Methods, status codes, caching, a contract file |
| API errors | Problem details RFC 9457 (https://www.rfc-editor.org/rfc/rfc9457) | One error shape |
| Event and message contracts | AsyncAPI (https://www.asyncapi.com/docs), CloudEvents (https://cloudevents.io/) | Channel contracts and a common event envelope |
| Authorization delegation | OAuth 2.0 RFC 6749 (https://www.rfc-editor.org/rfc/rfc6749) with OpenID Connect for sign-in | Third-party and user sign-in; never invent token schemes |
| Versioning | Semantic Versioning (https://semver.org/) for libraries and event schemas | Signaling breaking changes |
| Security | OWASP Top 10 (https://owasp.org/Top10/), OWASP ASVS (https://owasp.org/www-project-application-security-verification-standard/), STRIDE threat modeling | Threat list in section 8, verification checklist |
| Telemetry | OpenTelemetry (https://opentelemetry.io/docs/) | Traces, metrics, logs with shared context |
| Reliability targets | SLIs, SLOs, and error budgets (https://sre.google/sre-book/service-level-objectives/) | Section 10 |
| Cloud review | Well-Architected frameworks: AWS (https://docs.aws.amazon.com/wellarchitected/latest/framework/welcome.html), Azure (https://learn.microsoft.com/en-us/azure/well-architected/), Google Cloud (https://cloud.google.com/architecture/framework) | Checking the design against reliability, security, cost, operations, performance, and sustainability pillars |

All links checked on 2026-12-02 and 2026-12-22.

## 3. Design principles and how they show in a design

| Principle | What it looks like in the answer |
| - | - |
| Separation of concerns | Each container has one job; the diagram has no box doing two unrelated things |
| High cohesion, low coupling | Modules own their data; others reach it through an interface, not its tables |
| Bounded contexts (domain-driven design, https://martinfowler.com/bliki/BoundedContext.html) | Module or service boundaries follow business language; one model per context |
| Ports and adapters (https://alistair.cockburn.us/hexagonal-architecture/) | Domain code has no framework or vendor imports; the code skeleton shows adapters at the edge |
| SOLID, at module level | Single responsibility per module; depend on interfaces at boundaries |
| KISS and YAGNI | Simplest design that meets the numbers; every extra component cites a trigger |
| Design for failure | Every call has a timeout; every dependency has a failure row |
| Least privilege and defense in depth | Per-service identities; checks at the edge and again at the data |
| Idempotency by default | Every write that can be retried has a key or a natural unique constraint |
| Single source of truth | One owner per piece of data; copies are caches or projections with a staleness bound |
| Statelessness of compute | Session and files live in stores, so any instance can serve any request |
| Observability by design | Each endpoint card names its log fields, metric, and trace span |
| Evolvability | Expand-and-contract schema changes; versioned contracts; revisit triggers |

## 4. Architecture patterns

Choose the style with `architecture-styles.md`. The recognized options: layered, modular monolith,
microservices, event-driven, serverless, space-based or cell-based, and CQRS with or without event
sourcing. Default: modular monolith with ports and adapters inside each module.

## 5. Patterns by problem

Name the pattern when the problem is present. Catalogs: Enterprise Integration Patterns
(https://www.enterpriseintegrationpatterns.com/), Azure cloud design patterns
(https://learn.microsoft.com/en-us/azure/architecture/patterns/), microservice patterns
(https://microservices.io/patterns/).

| Problem | Pattern |
| - | - |
| Write to the database and publish an event reliably | Transactional outbox; idempotent consumer |
| A business action spans several services | Saga (orchestrated or choreographed) with compensations |
| Slow or flaky dependency | Timeout, retry with backoff and jitter, circuit breaker, fallback |
| One dependency exhausts shared resources | Bulkhead |
| Read load far above write load | Cache-aside; read replicas; CQRS read model when shapes differ |
| Spiky producers | Queue-based load leveling; competing consumers |
| Protect capacity from one client | Rate limiting (token bucket); throttling |
| Long-running work | Asynchronous request-reply (202 plus status resource) |
| Large file transfer | Valet key (pre-signed URL) |
| Replacing a legacy system | Strangler fig; anti-corruption layer |
| Many clients with different needs | Backend for frontend; API gateway |
| Cross-cutting concerns in services | Sidecar; ambassador |
| Concurrent updates to one record | Optimistic concurrency (version column) or a row lock in one transaction |
| Duplicate deliveries | Idempotency key; deduplication store |
| Ordered processing per entity | Partition by entity key |
| Configuration at runtime | External configuration store; feature flags |
| Safe releases | Blue-green, canary, feature toggles, expand-and-contract migrations |
| Health of instances | Health endpoint monitoring (liveness and readiness) |

## 6. Anti-patterns to name and avoid

Distributed monolith (services that must deploy together); shared database across services; chatty
synchronous chains; dual writes without an outbox; retries without idempotency; unbounded queues and
caches; god service or god table; a cache as the only copy of data; secrets in code or images;
configuration that differs by hand between environments; premature microservices; resume-driven
technology choices. When reviewing, name the anti-pattern found and the standard fix.

## 7. The "Follows" line

Under the three-line summary, add one line naming what the design follows, for example:

```text
Follows: C4 container view, ADR-style decisions, Twelve-Factor app, REST over HTTP with RFC 9457
errors, OpenAPI contract, transactional outbox, idempotent consumers, OpenTelemetry, SLOs.
```

Only list what the design actually uses. Each listed pattern must appear in a decision, a card, or a
diagram.
