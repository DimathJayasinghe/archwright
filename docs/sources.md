# Sources

Checked on **2026-12-01**; every listed URL was re-checked on **2026-12-22** and returned HTTP 200
after redirects. Three agent-skill documentation URLs now redirect to new canonical hosts (noted in
the table).

## How to read this file

- **Reachable** means the URL returned HTTP 200 when fetched on the check date. It does not mean the
  page was read end to end.
- **Read** means an agent read the relevant part of the page during research and the claim made in
  this repo matches it.
- Secondary sources (blogs, summaries, mirrors) were used to find primary sources and are
  deliberately not cited as authority. Where a claim rests only on a secondary source, the repo
  marks it `(unverified)`.
- Not verified: ISO/IEC 25010 (the publisher page blocked automated fetches; cited by name only).
- Anyone adding a source: open it, confirm it says what you claim, then add it here with the date.

## 1. The agent skill format and cross-agent support

| Source | Why it matters | Status |
| - | - | - |
| [Agent Skills specification](https://agentskills.io/specification) | Authoritative `SKILL.md` format: required `name` (max 64 chars, lowercase letters, digits, single hyphens, must match the directory) and `description` (max 1024 chars); optional `license`, `compatibility` (max 500), `metadata`, `allowed-tools` (experimental). Optional dirs `scripts/`, `references/`, `assets/`. | Read in full |
| [What are skills](https://agentskills.io/what-are-skills) | Concept and progressive disclosure. | Reachable |
| [agentskills.io index (llms.txt)](https://agentskills.io/llms.txt) | Page index for the spec site. | Reachable |
| [skills-ref validator](https://github.com/agentskills/agentskills/tree/main/skills-ref) | Reference library the spec points to for `skills-ref validate`. | Linked from the spec; not fetched |
| [anthropics/skills](https://github.com/anthropics/skills) | Reference skills and examples. | Reachable |
| [Claude skill authoring best practices](https://docs.claude.com/en/docs/agents-and-tools/agent-skills/best-practices) | Vendor guidance on writing skills. The URL redirects to `platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices`. | Reachable (page is large and was not read in full) |
| [Codex skills](https://developers.openai.com/codex/skills) | Codex scans `.agents/skills` from the working directory up to the repo root, `$HOME/.agents/skills` for user skills, and `/etc/codex/skills` for admin skills. The URL redirects to `learn.chatgpt.com/docs/build-skills`. | Read (path sections, 2026-12-22) |
| [Gemini CLI skills](https://geminicli.com/docs/cli/skills/) | User skills in `~/.gemini/skills/` or the `~/.agents/skills/` alias; workspace skills in `.gemini/skills/` or `.agents/skills/`; the `.agents/skills/` alias wins within a tier. The page banner says consumer tiers were replaced by Antigravity CLI on 2026-06-18. | Read (path sections, 2026-12-22) |
| [Cursor agent skills](https://cursor.com/docs/skills) | Project skills in `.agents/skills/` or `.cursor/skills/`; user skills in `~/.agents/skills/` or `~/.cursor/skills/`. The URL redirects to `docs.grok.com/build/agents-window/skills`; the Terminal UI section lists different paths. | Read (path table, 2026-12-22) |
| [Antigravity agent skills](https://antigravity.google/docs/skills) | Workspace skills in `.agents/skills/` (also parent folders up to the repo root); global skills in `~/.gemini/config/skills/` or `~/.agents/skills/`; the CLI also reads `~/.gemini/antigravity-cli/skills/` and `~/.gemini/skills/`. | Read (path table, 2026-12-22) |
| [AGENTS.md](https://agents.md/) | Open convention for repo-level agent instructions, widely read by coding agents. Which agents read it natively varies by source and changes quickly. | Reachable; per-agent support unverified |
| [mermaid-ascii](https://github.com/AlexanderGrooff/mermaid-ascii) | Example of a Mermaid-to-terminal renderer. Archwright must not depend on it. | Reachable |
| [Mermaid](https://mermaid.js.org/), [D2](https://d2lang.com/), [Structurizr](https://structurizr.com/) | Optional diagram-as-code formats for a secondary export. | Reachable |

## 2. Architecture frameworks and quality attributes

| Source | Use in archwright |
| - | - |
| [AWS Well-Architected Framework](https://docs.aws.amazon.com/wellarchitected/latest/framework/welcome.html) | Six pillars (operational excellence, security, reliability, performance efficiency, cost optimization, sustainability) as a review checklist. AWS states that trade-offs between pillars depend on business context. |
| [Azure Well-Architected Framework](https://learn.microsoft.com/en-us/azure/well-architected/) | Second vendor lens on the same quality attributes. |
| [Google Cloud Architecture Framework](https://cloud.google.com/architecture/framework) | Third vendor lens. |
| [SEI: ATAM](https://www.sei.cmu.edu/library/atam-method-for-architecture-evaluation) | Quality attribute scenarios, utility tree, sensitivity points, trade-off points, risks and non-risks. Source of the "requirements to scenarios" technique. |
| ISO/IEC 25010 (not linked, see top) | Product quality model: functional suitability, performance efficiency, compatibility, usability, reliability, security, maintainability, portability. |
| [Designing Data-Intensive Applications (Kleppmann)](https://martin.kleppmann.com/2017/03/27/designing-data-intensive-applications.html) | Reliability, scalability, maintainability framing; replication, partitioning, transactions, consensus, batch and stream processing. Book; a 2nd edition exists. |
| [The Twelve-Factor App](https://12factor.net/) | Baseline rules for cloud-native, stateless services. |
| [Amazon Builders' Library](https://aws.amazon.com/builders-library/) | Practitioner articles from a large operator. |

## 3. Reliability, SRE and resilience

| Source | Use in archwright |
| - | - |
| [SRE book: Embracing Risk](https://sre.google/sre-book/embracing-risk/) | Reliability is a business decision: match reliability to what the business needs, not to perfection. |
| [SRE book: Service Level Objectives](https://sre.google/sre-book/service-level-objectives/) | SLI, SLO, SLA definitions. |
| [SRE workbook: Implementing SLOs](https://sre.google/workbook/implementing-slos/) | Error budgets and how to apply them. |
| [SRE book: Monitoring Distributed Systems](https://sre.google/sre-book/monitoring-distributed-systems/) | The four golden signals. |
| [SRE book: Handling Overload](https://sre.google/sre-book/handling-overload/) | Load shedding, graceful degradation. |
| [SRE book: Addressing Cascading Failures](https://sre.google/sre-book/addressing-cascading-failures/) | Why retries and overload amplify outages. |
| [SRE book: Managing Critical State](https://sre.google/sre-book/managing-critical-state/) | Consensus in production. |
| [SRE book: table of contents](https://sre.google/sre-book/table-of-contents/) | Map of the rest. |
| [Timeouts, retries and backoff with jitter (Amazon Builders' Library)](https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/) | Retry guidance. |
| [The Tail at Scale (Google Research)](https://research.google/pubs/the-tail-at-scale/) | Tail latency and hedged requests. |
| [Fowler: Circuit Breaker](https://www.martinfowler.com/bliki/CircuitBreaker.html) | Pattern definition; credits Nygard's *Release It!* for popularizing it. |
| [Azure pattern catalog](https://learn.microsoft.com/en-us/azure/architecture/patterns/) | Index of cloud design patterns. Each pattern page lists problem, applicability, and trade-offs. |
| [Azure: Circuit Breaker](https://learn.microsoft.com/en-us/azure/architecture/patterns/circuit-breaker), [Bulkhead](https://learn.microsoft.com/en-us/azure/architecture/patterns/bulkhead), [Retry](https://learn.microsoft.com/en-us/azure/architecture/patterns/retry), [Rate Limiting](https://learn.microsoft.com/en-us/azure/architecture/patterns/rate-limiting-pattern), [Claim Check](https://learn.microsoft.com/en-us/azure/architecture/patterns/claim-check) | Individual pattern pages. |
| [Principles of Chaos Engineering](https://principlesofchaos.org/) | Chaos experiments as a verification method. |
| [DORA](https://dora.dev/) | Delivery performance metrics (deployment frequency, lead time, change failure rate, recovery time). |

## 4. Distributed data, consistency, consensus

| Source | Use in archwright |
| - | - |
| [Jepsen: consistency models](https://jepsen.io/consistency/models) | Hierarchy of models (strict serializable at the top; linearizable and serializable below it; snapshot isolation and repeatable read are incomparable). Use for precise consistency language. |
| [Raft (site)](https://raft.github.io/) and [Raft paper](https://raft.github.io/raft.pdf) | Understandable consensus; leader election, log replication, majority quorums. |
| [Dynamo (Amazon, 2007)](https://www.allthingsdistributed.com/2007/10/amazons_dynamo.html) | Leaderless replication, consistent hashing, quorum tuning, eventual consistency in practice. |
| [Zanzibar (Google Research)](https://research.google/pubs/zanzibar-googles-consistent-global-authorization-system/) | Relationship-based authorization at scale. |
| [Scaling Memcache at Facebook (NSDI '13)](https://www.usenix.org/conference/nsdi13/technical-sessions/presentation/nishtala) | Caching at very large scale: leases, invalidation, regional pools. |
| [PostgreSQL: transaction isolation](https://www.postgresql.org/docs/current/transaction-iso.html) | Concrete isolation levels and anomalies. |
| [Apache Kafka documentation](https://kafka.apache.org/documentation/) | Log-based messaging semantics: partitions, consumer groups, delivery guarantees. |

## 5. Architecture patterns and documentation

| Source | Use in archwright |
| - | - |
| [C4 model](https://c4model.com/) | Four levels of diagram (system context, containers, components, code); notation-independent. Archwright's terminal diagrams use levels 1 and 2 by default. |
| [arc42](https://arc42.org/) | Architecture documentation template. |
| [Fowler: Architecture Decision Record](https://www.martinfowler.com/bliki/ArchitectureDecisionRecord.html) | Short record of one significant decision. |
| [MADR](https://adr.github.io/madr/) and [repo](https://github.com/adr/madr) | Markdown ADR template that adds considered options with pros and cons. Archwright's decision block is a compact form of this. |
| [Fowler: Bounded Context](https://martinfowler.com/bliki/BoundedContext.html) | Boundaries for services and teams. |
| [Fowler: Microservices](https://martinfowler.com/articles/microservices.html), [MonolithFirst](https://martinfowler.com/bliki/MonolithFirst.html) | Costs and benefits; start modular. |
| [Fowler: CQRS](https://martinfowler.com/bliki/CQRS.html), [Event Sourcing](https://martinfowler.com/eaaDev/EventSourcing.html) | When these help and when they are overkill. |
| [Azure: CQRS](https://learn.microsoft.com/en-us/azure/architecture/patterns/cqrs), [Event Sourcing](https://learn.microsoft.com/en-us/azure/architecture/patterns/event-sourcing), [Saga](https://learn.microsoft.com/en-us/azure/architecture/patterns/saga) | Pattern pages with trade-offs. |
| [microservices.io patterns](https://microservices.io/patterns/index.html), [Transactional outbox](https://microservices.io/patterns/data/transactional-outbox.html), [Saga](https://microservices.io/patterns/data/saga.html) | Catalog and write-up of data-consistency patterns across services. |
| [Practical test pyramid](https://martinfowler.com/articles/practical-test-pyramid.html) | Testing strategy. |
| [Blue-green](https://martinfowler.com/bliki/BlueGreenDeployment.html), [Canary](https://martinfowler.com/bliki/CanaryRelease.html), [Feature toggles](https://martinfowler.com/articles/feature-toggles.html), [Parallel change (expand/contract)](https://martinfowler.com/bliki/ParallelChange.html) | Safe delivery and schema evolution. |

## 5b. Standards and patterns added 2026-12-02

All returned HTTP 200 on 2026-12-02 and again on 2026-12-22. ISO/IEC 25010 is cited by name only:
iso.org returned 403 to automated checks (unverified link).

| Source | Use |
| - | - |
| [arc42](https://arc42.org/overview) | Template for architecture documentation sections. |
| [OpenAPI specification](https://spec.openapis.org/oas/latest.html) | Contract format for HTTP APIs. |
| [AsyncAPI](https://www.asyncapi.com/docs) | Contract format for message and event channels. |
| [CloudEvents](https://cloudevents.io/) | Common envelope for event data. |
| [Semantic Versioning](https://semver.org/) | Version numbers that signal breaking changes. |
| [OWASP Top 10](https://owasp.org/Top10/) | Most common web application risk categories. |
| [Enterprise Integration Patterns](https://www.enterpriseintegrationpatterns.com/) | Catalog of messaging patterns. |
| [Hexagonal architecture](https://alistair.cockburn.us/hexagonal-architecture/) | Ports and adapters, by its originator. |

## 5c. Data management and course mapping, added 2026-12-02

All returned HTTP 200 on 2026-12-02 and again on 2026-12-22.

| Source | Use |
| - | - |
| [CISA data backup options](https://www.cisa.gov/sites/default/files/publications/data_backup_options.pdf) | States the 3-2-1 backup rule (confirmed in the PDF text). |
| [NIST SP 800-34](https://csrc.nist.gov/pubs/sp/800/34/r1/upd1/final) | Contingency planning: plan, test, update. |
| [PostgreSQL continuous archiving](https://www.postgresql.org/docs/current/continuous-archiving.html) | Point-in-time recovery. |
| [PostgreSQL routine vacuuming](https://www.postgresql.org/docs/current/routine-vacuuming.html) | Bloat and cleanup. |
| [RFC 9562 (UUIDs)](https://www.rfc-editor.org/rfc/rfc9562) | Defines UUID version 7 (time-ordered). |
| [RFC 9111 (HTTP caching)](https://www.rfc-editor.org/rfc/rfc9111) | Private and no-store responses. |
| [S3 Block Public Access](https://docs.aws.amazon.com/AmazonS3/latest/userguide/access-control-block-public-access.html) | Account and bucket level public access blocks. |
| [S3 Object Lock](https://docs.aws.amazon.com/AmazonS3/latest/userguide/object-lock.html) | Write-once storage for backups. |
| [S3 multipart upload](https://docs.aws.amazon.com/AmazonS3/latest/userguide/mpuoverview.html) | Large uploads in parts. |
| [S3 lifecycle](https://docs.aws.amazon.com/AmazonS3/latest/userguide/object-lifecycle-mgmt.html) | Storage class transitions and expiry. |
| [Azure immutable blob storage](https://learn.microsoft.com/en-us/azure/storage/blobs/immutable-storage-overview) | Write-once storage. |
| [Google Cloud Storage object lock](https://cloud.google.com/storage/docs/object-lock) | Write-once storage. |
| [tus](https://tus.io/) | Open protocol for resumable uploads. |
| [OWASP file upload cheat sheet](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html) | Upload validation. |
| [OWASP mass assignment cheat sheet](https://cheatsheetseries.owasp.org/cheatsheets/Mass_Assignment_Cheat_Sheet.html) | Binding only allowed fields. |
| [Designed to Scale (course)](https://designed-to-scale.vercel.app/) | Topic order for backend-decisions-catalog.md; lesson ids read from the site's bundle on 2026-12-02 and re-confirmed on 2026-12-22 (40 lessons in 9 modules); no text copied. |

## 6. Security

| Source | Use in archwright |
| - | - |
| [OWASP Threat Modeling](https://owasp.org/www-community/Threat_Modeling) | Threat modeling process. |
| [Microsoft: STRIDE threat categories](https://learn.microsoft.com/en-us/azure/security/develop/threat-modeling-tool-threats) | Spoofing, tampering, repudiation, information disclosure, denial of service, elevation of privilege. |
| [OWASP ASVS](https://owasp.org/www-project-application-security-verification-standard/) | Verification requirements checklist. |
| [OWASP Cheat Sheet Series](https://cheatsheetseries.owasp.org/) | Concrete guidance (password storage, sessions, JWT, and more). |
| [NIST SP 800-63B](https://pages.nist.gov/800-63-3/sp800-63b.html) | Authentication and credential guidance. |
| [RFC 6749 (OAuth 2.0)](https://www.rfc-editor.org/rfc/rfc6749), [RFC 9700 (OAuth security best practice)](https://www.rfc-editor.org/rfc/rfc9700), [OpenID Connect Core](https://openid.net/specs/openid-connect-core-1_0.html) | Delegated authorization and identity. |

## 7. APIs and observability

| Source | Use in archwright |
| - | - |
| [RFC 9110 (HTTP semantics)](https://www.rfc-editor.org/rfc/rfc9110) | Methods, status codes, caching, idempotency of methods. |
| [RFC 9457 (problem details for HTTP APIs)](https://www.rfc-editor.org/rfc/rfc9457) | Standard error body. |
| [Stripe: idempotency](https://stripe.com/blog/idempotency) | Practitioner write-up of idempotency keys. |
| [OpenTelemetry: observability primer](https://opentelemetry.io/docs/concepts/observability-primer/) | Metrics, logs, traces vocabulary. |

## 8. Capacity numbers and study material

| Source | Use in archwright |
| - | - |
| [Interactive latency numbers](https://colin-scott.github.io/personal_website/research/interactive_latency.html) | Order-of-magnitude latency reference. Treat as approximate and hardware-dependent. |
| [system-design-primer](https://github.com/donnemartin/system-design-primer) | Large community study guide; useful as a coverage cross-check. |
| [system-design-101](https://github.com/ByteByteGoHq/system-design-101) | Visual summaries; coverage cross-check. |
| [High Scalability](https://highscalability.com/) | Case studies of real systems. Dates vary; check before relying on a number. |
| [Reference course: System Design (Dilum Sanjaya)](https://designed-to-scale.vercel.app/#/) | The coverage baseline the user pointed to. 40 lessons in 9 modules (confirmed from the site bundle on 2026-12-22). Credited, not copied. The Practice, Design Lab and Cheatsheets tabs in its navigation were inactive placeholders on the 2026-12-02 check date. |

## 8b. Cloud and hosting

All reachable on 2026-12-01 and again on 2026-12-22 (HTTP 200); not read end to end. Service names,
limits and prices on these pages change often: re-check before the skill states them as fact.

| Source | Use in archwright |
| - | - |
| [Azure: Azure for AWS professionals, service comparison](https://learn.microsoft.com/en-us/azure/architecture/aws-professional/services) | Cross-check of the AWS-to-Azure rows in inventory G2. |
| [Azure: Azure for Google Cloud professionals, service comparison](https://learn.microsoft.com/en-us/azure/architecture/gcp-professional/services) | Cross-check of the Google Cloud rows. |
| [Google Cloud: compare AWS, Azure and Google Cloud services](https://cloud.google.com/docs/get-started/aws-azure-gcp-service-comparison) | Third-party-neutral view from Google; cross-check. |
| [AWS Architecture Center](https://aws.amazon.com/architecture/), [AWS decision guides](https://aws.amazon.com/getting-started/decision-guides/), [AWS Architecture Blog](https://aws.amazon.com/blogs/architecture/) | Reference architectures and service-choice guides. |
| [Azure Architecture Center](https://learn.microsoft.com/en-us/azure/architecture/browse/), [architecture styles](https://learn.microsoft.com/en-us/azure/architecture/guide/architecture-styles/), [event-driven style](https://learn.microsoft.com/en-us/azure/architecture/guide/architecture-styles/event-driven), [compute decision tree](https://learn.microsoft.com/en-us/azure/architecture/guide/technology-choices/compute-decision-tree) | Style catalog and hosting selection guide. |
| [Google Cloud Architecture Center](https://cloud.google.com/architecture), [Google Cloud architecture blog](https://cloud.google.com/blog/products/architecture) | Reference architectures. |
| [AWS reliability pillar](https://docs.aws.amazon.com/wellarchitected/latest/reliability-pillar/welcome.html), [Azure reliability](https://learn.microsoft.com/en-us/azure/well-architected/reliability/), [Google Cloud reliability](https://cloud.google.com/architecture/framework/reliability) | Per-cloud reliability checklists used as review prompts. |
| [Azure landing zones](https://learn.microsoft.com/en-us/azure/cloud-adoption-framework/ready/landing-zone/), [AWS Control Tower](https://docs.aws.amazon.com/controltower/latest/userguide/what-is-control-tower.html), [Google Cloud landing zones](https://cloud.google.com/architecture/landing-zones) | Account and organization structure guidance. |
| [AWS pricing calculator](https://calculator.aws/), [Azure pricing calculator](https://azure.microsoft.com/en-us/pricing/calculator/), [Google Cloud pricing calculator](https://cloud.google.com/products/calculator) | Where the user confirms cost estimates. The skill never states a price as fact. |
| [Cloudflare developer docs](https://developers.cloudflare.com/) | Edge platform (Workers, R2, and others). |
| [Kubernetes concepts](https://kubernetes.io/docs/concepts/overview/), [CNCF landscape](https://landscape.cncf.io/) | Orchestration and cloud-native tooling map. |
| [Terraform](https://developer.hashicorp.com/terraform), [OpenTofu](https://opentofu.org/) | Multi-cloud infrastructure as code. |
| [Fowler: Serverless](https://martinfowler.com/bliki/Serverless.html) | Definition and trade-offs of serverless. |

## 9. Open verification tasks

- Confirm skill directory conventions for GitHub Copilot and other agents from their own
  documentation before the README claims support (see build guide, section 10). Cursor, Gemini CLI,
  and Antigravity directories were confirmed from vendor docs and re-checked on 2026-12-22.
- Confirm which agents read `AGENTS.md` natively, from each vendor's docs rather than from blogs.
- Service map cross-check (done 2026-12-01 by text search of the three comparison pages): all names
  found except AWS MemoryDB, MSK, OpenSearch Service; Azure Cache for Redis, Durable Functions,
  Azure CDN; Google Cloud Infrastructure Manager. Those stay flagged "verify" in `cloud-mapping.md`.
  Equivalence quality (features, limits) was not assessed.
- Re-check every number in `docs/knowledge-inventory.md` marked "rule of thumb" against a primary
  source or label it as an estimate in the skill's output.
