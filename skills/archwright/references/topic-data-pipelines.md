# Data pipelines and analytics

When to read this: a design moves or transforms data between systems, serves analytics or reports, ingests
events or telemetry at volume, trains models from application data, or must choose between batch and
stream processing, a warehouse, or a data lake.

## Contents
1. Start from the question the data must answer
2. Batch, stream, or both
3. Ingestion patterns
4. Storage layers
5. Transformation and orchestration
6. Data quality and contracts
7. Serving analytics
8. Governance, privacy, and cost
9. Failure and replay

## 1. Start from the question the data must answer

List the consumers (dashboards, finance reports, machine learning features, customer-facing analytics,
audit) and for each: the freshness needed (minutes, hours, next day), the accuracy needed (exact or
approximate), the history needed, and the volume. Most reporting needs are served well by a nightly or
hourly batch. Choose streaming only when a stated freshness target forces it.

## 2. Batch, stream, or both

| Approach | Fits | Costs |
| - | - | - |
| Batch (scheduled jobs) | Daily and hourly reports, large recomputation, simple operations | Latency of the schedule; backfills need care |
| Micro-batch | Near-real-time dashboards at modest complexity | Small delay, more moving parts than batch |
| Stream processing | Alerts, fraud signals, live counters, per-event enrichment | State management, ordering, late data, operational skill |
| Lambda style (batch plus stream) | Fresh approximate view plus slow exact view | Two code paths to keep consistent |
| Kappa style (stream only with replay) | One code path; history rebuilt by replaying the log | Needs a durable, replayable log and enough retention |

Default to batch. Add a stream path for the one or two metrics that need freshness.

## 3. Ingestion patterns

- Change data capture (CDC) from a database log: low impact on the source, ordered changes, captures
  deletes. Preferred over polling tables for large or busy sources.
- Event publishing from services through an outbox into a log (see `topic-messaging-and-async.md`).
- Periodic extracts or API pulls for third-party sources, with incremental cursors and rate-limit care.
- File drops to object storage for partners; validate and quarantine bad files.
- Telemetry and device data: a gateway with authentication, buffering, backpressure, and schema versions.
Keep raw data immutable in the landing zone so you can reprocess after a bug.

## 4. Storage layers

Common layout: raw (as received), cleaned (typed, deduplicated), curated (modeled for use). A warehouse
(columnar, SQL, managed) suits curated analytics; a data lake (files in object storage) suits raw and
large or unstructured data; a lakehouse adds table formats with transactions over lake files. Choose the
table format and partitioning for the query patterns: partition by date or tenant, avoid millions of tiny
files, and compact periodically. Do not run heavy analytics on the production database; use a replica
or a copy.

## 5. Transformation and orchestration

Prefer declarative SQL transformations with tests where possible. A scheduler or workflow engine runs jobs
as a dependency graph with retries, alerts, and backfill support. Make each job idempotent and
partition-aware: re-running a day replaces that day's output, never appends duplicates. Track lineage (which
inputs produced which outputs) so changes can be assessed.

## 6. Data quality and contracts

Define a schema contract between producers and consumers; version it; reject or quarantine records that
break it. Check freshness, volume, null rates, uniqueness, and referential rules after each load and alert
on violations. Plan for late and out-of-order events with event time, watermarks, and a policy for very late
data. Deduplicate by event id.

## 7. Serving analytics

Dashboards and ad hoc SQL read from the warehouse; cache expensive queries; use pre-aggregated tables or
materialized views for hot dashboards. Customer-facing analytics need isolation, latency targets, and
often a separate serving store. Machine learning needs point-in-time correct features (no leakage from the
future), a feature store when several models share features, and reproducible training data snapshots.

## 8. Governance, privacy, and cost

Classify data; restrict access by role and column; mask or pseudonymize personal data; apply retention and
deletion (including deletion requests) across raw, curated, backups, and derived data. Audit access. Cost
levers: partitioning and pruning, columnar compression, storage tiers, query limits, scheduled warehouse
scaling, and deleting unused tables. Cost per query and per terabyte scanned are metrics worth watching.

## 9. Failure and replay

Failure rows to include: source unavailable, schema change at the source, duplicate delivery, late data,
job failure midway (partial output), downstream warehouse down, and a bad transformation that corrupts
curated tables. Mitigations: atomic writes (write to a temp location, then swap), idempotent jobs, retained
raw data for replay, backfill procedures with limits, data quality gates before publishing, and alerts on
freshness rather than only on job failure.
