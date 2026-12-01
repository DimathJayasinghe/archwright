# Coverage map

Which skill file covers each baseline topic from `docs/knowledge-inventory.md` Part A, and what is still
thin. Checked 2026-12-02. "Thin" means the topic is named and routed but has no worked depth.

| Topic | Where it lives | State |
| - | - | - |
| A1 How a request travels | `topic-foundations-and-scaling.md` | Covered |
| A2 Latency and throughput | `topic-foundations-and-scaling.md`, `estimation.md` | Covered |
| A3 Napkin math | `estimation.md`, `scripts/napkin.py` | Covered, tested |
| A4 Vertical vs horizontal | `topic-foundations-and-scaling.md` | Covered |
| A5 Load balancing | `topic-foundations-and-scaling.md` | Covered |
| A6 Stateless services | `topic-foundations-and-scaling.md` | Covered |
| A7 Caching | `topic-caching-and-delivery.md` | Covered |
| A8 CDN | `topic-caching-and-delivery.md` | Covered |
| A9 SQL vs NoSQL | `topic-data-stores.md` | Covered |
| A10 Indexes | `topic-data-stores.md` | Covered |
| A11 Storage engines | `topic-foundations-and-scaling.md` | Covered (short) |
| A12 Replication | `topic-data-stores.md` | Covered |
| A13 Sharding | `topic-data-stores.md` | Covered |
| A14 Consistent hashing | `topic-foundations-and-scaling.md` | Covered (short) |
| A15 Unique IDs | `topic-consistency-and-scale.md` | Covered |
| A16 CAP and consistency | `topic-consistency-and-scale.md` | Covered |
| A17 Consensus and leader election | `topic-consistency-and-scale.md` | Covered (use, not internals) |
| A18 Transactions and isolation | `topic-data-stores.md` | Covered |
| A19 Files and media | `topic-caching-and-delivery.md` | Covered |
| A20 REST, RPC, GraphQL | `topic-api-and-operations.md` | Covered |
| A21 Message queues | `topic-messaging-and-async.md` | Covered |
| A22 Pub/sub and events | `topic-messaging-and-async.md` | Covered |
| A23 Real-time updates | `topic-api-and-operations.md` | Thin: one paragraph |
| A24 Redundancy and failover | `topic-reliability.md` | Covered |
| A25 Rate limiting | `topic-reliability.md`, `designs/rate-limiter.md` | Covered |
| A26 Timeouts and retries | `topic-reliability.md` | Covered |
| A27 Observability | `topic-api-and-operations.md` | Covered |
| A28 Monolith vs microservices | `architecture-styles.md` | Covered |
| A29 Service discovery and gateways | `topic-foundations-and-scaling.md` | Covered (short) |
| A30 Sagas | `topic-messaging-and-async.md` | Covered |
| A31 Batch and stream | `topic-data-pipelines.md` | Covered |
| A32 Authentication | `topic-security.md` | Covered |
| A33 Authorization | `topic-security.md` | Covered |
| A34 Encryption and secrets | `topic-security.md` | Covered |
| A35 Testing | `topic-api-and-operations.md` | Thin: test pyramid only |
| A36 CI/CD and deployments | `topic-api-and-operations.md` | Covered |
| A37 HLD and LLD | `workflow.md`, `output-contract.md` | Covered as process |
| A38 URL shortener design | `assets/worked-example.md` | Covered |
| A39 News feed design | `designs/news-feed.md` | Covered |
| A40 Chat design | none yet | Gap: no reference design (the eval runs show the model handles it) |

Beyond the baseline: cloud and hosting (`hosting-models.md`, `cloud-mapping.md`, `cloud-foundations.md`,
`cloud-aws.md`, `cloud-azure.md`, `cloud-gcp.md`), AI systems (`topic-ai-systems.md`), data pipelines
(`topic-data-pipelines.md`), reviews of existing systems (`review-mode.md`), architecture styles
(`architecture-styles.md`).

Known gaps to fill next: a chat reference design; deeper real-time (WebSocket gateway, presence);
testing strategy for distributed systems (contract tests, load tests, failure injection); multi-region
active-active data design; IoT ingestion; mobile and offline sync; infrastructure-as-code snippets;
privacy and compliance regimes (ask the user rather than assume).
