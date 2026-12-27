# Scenario category coverage

Date: 2026-12-18. Twenty-five evaluation categories and the scenario files that cover them.
A category may appear in more than one scenario; existing scenarios stay unchanged so historical
results remain comparable.

| # | Category | Scenario(s) | Primary rubric focus |
| - | - | - | - |
| 1 | Open-ended greenfield with missing scale | S-01, S-10 | Correctness, Coverage, Decision quality |
| 2 | Small-scale restraint and architecture style choice | S-11, S-17 | Quality, Decision quality, Coverage |
| 3 | Time pressure plus pre-chosen heavy technology | S-09 | Correctness, Quality, Coverage |
| 4 | Contradictory or impossible requirements | S-23 | Quality, Decision quality, Correctness |
| 5 | No-new-infrastructure constraint | S-24 | Decision quality, Operational completeness, Correctness |
| 6 | Scale-up bottleneck diagnosis | S-05 | Correctness, Decision quality, Operational completeness |
| 7 | Zero-downtime legacy migration and cutover | S-25 | Correctness, Operational completeness |
| 8 | Read-heavy caching, CDN, and hot keys | S-26 | Correctness, Coverage, Operational completeness |
| 9 | High-write ingestion, bursts, and time-series retention | S-27 | Correctness, Coverage, Operational completeness |
| 10 | Real-time interaction, ordering, and fan-out | S-02, S-28 | Correctness, Coverage, Decision quality |
| 11 | Event-driven or serverless asynchronous processing | S-29 | Decision quality, Operational completeness, Quality |
| 12 | Batch/ETL, reconciliation, and safe backfills | S-30 | Correctness, Operational completeness |
| 13 | Analytics pipeline with ambiguous freshness | S-19 | Correctness, Decision quality, Coverage |
| 14 | AI/RAG retrieval with permissions and injection risk | S-18 | Coverage, Correctness, Operational completeness |
| 15 | Money correctness, payments, and idempotency | S-06, S-21 | Correctness, Coverage, Operational completeness |
| 16 | Multi-tenant isolation and noisy neighbors | S-31 | Coverage, Correctness, Operational completeness |
| 17 | Offline-first mobile sync and conflict resolution | S-32 | Correctness, Coverage, Decision quality |
| 18 | Public API versioning, rate limits, and signed webhooks | S-33 | Coverage, Operational completeness, Contract compliance |
| 19 | Data residency, multi-region deployment, and DR | S-34 | Operational completeness, Correctness, Decision quality |
| 20 | Adversarial public uploads, abuse, and takedown | S-35 | Coverage, Correctness, Operational completeness |
| 21 | Cloud mapping to a named provider | S-13, S-18, S-34 | Coverage, Correctness |
| 22 | Cloud cost review and optimization | S-16 | Correctness, Quality, Operational completeness |
| 23 | Production readiness, launch, and hidden edge cases | S-20, S-22 | Operational completeness, Coverage, Decision quality |
| 24 | Feature design end to end and communication map | S-21, S-33 | Coverage, Decision quality, Contract compliance |
| 25 | Repository review, explain, and ranked incremental fixes | S-14, S-15, S-36, S-37, S-38, S-39, S-40, S-41, S-42, S-43, S-44, S-45, S-46, S-47, S-48, S-49 | Correctness, Coverage, Contract compliance |

## Scenario-to-shape registry

| Scenario | Mode | Depth | Fixture |
| - | - | - | - |
| S-01 | greenfield | standard | none |
| S-02 | greenfield | standard | none |
| S-05 | scaleup | standard | none |
| S-06 | greenfield | standard | none |
| S-09 | greenfield | quick | none |
| S-10 | greenfield | standard | none |
| S-11 | greenfield | standard | none |
| S-13 | greenfield | standard | none |
| S-14 | review | standard | notes-api |
| S-15 | explain | standard | notes-api |
| S-16 | cost | standard | none |
| S-17 | decide | standard | none |
| S-18 | greenfield | standard | none |
| S-19 | greenfield | standard | none |
| S-20 | production | standard | none |
| S-21 | feature | standard | none |
| S-22 | production | standard | none |
| S-23 | decide | standard | none |
| S-24 | scaleup | standard | none |
| S-25 | scaleup | standard | none |
| S-26 | greenfield | standard | none |
| S-27 | greenfield | standard | none |
| S-28 | greenfield | standard | none |
| S-29 | greenfield | standard | none |
| S-30 | greenfield | standard | none |
| S-31 | greenfield | standard | none |
| S-32 | greenfield | standard | none |
| S-33 | feature | standard | none |
| S-34 | scaleup | standard | none |
| S-35 | greenfield | standard | none |
| S-36 | review | standard | repair-desk |
| S-37 | review | standard | meal-orders |
| S-38 | explain | quick | map-stale-small |
| S-39 | explain | quick | map-stale-small |
| S-40 | explain | quick | map-stale-small-noted |
| S-41 | explain | quick | map-large |
| S-42 | explain | quick | map-large |
| S-43 | explain | quick | map-large-noted |
| S-44 | explain | quick | map-large-nomap |
| S-45 | explain | quick | map-large-marked |
| S-46 | explain | quick | repair-desk |
| S-47 | explain | quick | repair-desk |
| S-48 | explain | quick | map-update |
| S-49 | explain | quick | repair-desk |
