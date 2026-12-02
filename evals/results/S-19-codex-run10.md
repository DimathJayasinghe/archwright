<!-- scenario: S-19 | agent: codex | variant: skill | run: 10
     date: 2026-12-02 | exit: 0 | seconds: 93 | skill: 394033f
     prompt: Our e-commerce site has about 2 million page views a day. Marketing wants real-time analytics
dashboards on user behavior. Design the data pipeline. -->

Mode: greenfield design, standard depth.

Use a managed event stream, small micro-batches, and a columnar analytics store.
Target **under 60 seconds from event collection to dashboard visibility**.
Keep analytics independent of checkout, and retain raw events for recovery.

**1. Requirements and assumptions**

- **F1:** Show traffic, active visitors, product views, cart additions, checkout funnels, and conversions by campaign, device, and product.
- **F2:** Support historical analysis and replay after tracking or transformation bugs.
- **N1:** Proposed targets: p95 freshness below 60 seconds; p95 dashboard queries below 2 seconds; collection availability of 99.9%.
- **N2:** Analytics failures must not block shopping or checkout.
- **A1:** Five tracked events per page view, including the page view itself; peaks reach 10× average.
- **A2:** Events average 1 KB. Keep seven days in the stream, 30 days of queryable event detail, and 90 days of raw archive. Retention needs business approval.
- **A3:** Up to 50 simultaneous dashboard users; cloud and existing analytics stack unspecified.

Subsecond personalization and financial reporting are outside this design.

**2. Capacity**

```text
Page views        2,000,000 / 86,400             ≈ 23/second
Events            2,000,000 × 5                  = 10 million/day
Average ingestion 10,000,000 / 86,400            ≈ 116 events/second
Peak ingestion    116 × 10                      ≈ 1,160 events/second
Peak bandwidth    1,160 × 1 KB                   ≈ 1.2 MB/second
Daily data        10 million × 1 KB             ≈ 10 GB
Stream retention  10 GB × 7                     ≈ 70 GB logical
Queryable detail  10 GB × 30                    ≈ 300 GB before compression/indexes
Raw archive       10 GB × 90                    ≈ 900 GB before compression
Dashboard load    50 users × 8 charts / 15 sec   ≈ 27 chart queries/second
```

For illustration, three storage replicas would turn 300 GB into 900 GB before compression and indexes; managed-service billing varies.

**Ingestion is modest. Repeated dashboard scans are more likely to become the first bottleneck.** Precompute common metrics and avoid scanning event history for every chart refresh.

**3. Architecture**

```text
 Browser SDK                         Commerce backend
     │ (1) async HTTPS batch              │ (2) async transactional outbox
     ▼                                    ▼
 ┌────────────────────────────────────────────────┐
 │ Collector                                      │
 │ Validate and acknowledge durable acceptance    │
 └────────────────────────────────────────────────┘
     │ (3) durable publish; wait for acknowledgement
     ▼
 ┌────────────────────────────────────────────────┐
 │ Managed event stream                           │
 │ Replay retention: 7 days                       │
 └────────────────────────────────────────────────┘
     ├── (4) async archive ──▶ Object storage: raw events
     │
     │ (5) async batches every 5–10 seconds
     ▼
 ┌────────────────────────────────────────────────┐
 │ Micro-batch loader                             │
 │ Deduplicate and checkpoint after durable write │
 └────────────────────────────────────────────────┘
     │ (6) idempotent writes and aggregate refresh
     ▼
 ┌────────────────────────────────────────────────┐
 │ Analytics store                                │
 │ Canonical events + minute aggregates           │
 └────────────────────────────────────────────────┘
     ▲ (7) synchronous queries through authenticated API/BI
     │
 Dashboard: refresh every 15 seconds
```

The archive has an independent consumer checkpoint. Backfills read the archive through the same transformation logic into replacement tables.

**4. Data model and API**

Define the event contract before selecting the database:

```text
Event:
  event_id, schema_version, event_type
  occurred_at, received_at
  anonymous_id, user_id?, session_id
  page_path, product_id?, campaign_id?, device_class
  order_id?, amount_minor?, currency?
  consent_state, source

Canonical event key: (source, event_id)
Minute metric key:  (minute, campaign_id, device_class, event_type)
Order fact key:     order_id; retain versioned payment/refund events
```

Partition event storage by date; choose clustering or sort keys from actual time-range and campaign queries. Store money as integer minor units and never sum different currencies together.

`POST /events` accepts a bounded batch. Return `202` only after durable stream acceptance, `400` for invalid payloads, `429` for throttling, and `503` for temporary unavailability. Retries preserve event IDs.

Metric definitions belong in a shared semantic layer:

- “Active visitors” means distinct pseudonymous visitors in a trailing five-minute window.
- Funnels follow ordered events within a session; ratios of independent event totals are insufficient.
- Conversion windows still in progress are provisional.
- Revenue uses backend-confirmed payments and refunds. Browser purchase events describe behavior, not authoritative revenue.
- Distinct visitor estimates must be labeled approximate; distinct counts cannot be summed across buckets.

**5. Main flows and correctness**

```text
Capture: Browser → collector → durable stream → acknowledgement
Load:    Stream → validate → canonical write → checkpoint
Read:    Dashboard → authenticated query → minute aggregates → freshness timestamp
Replay:  Archive → same transforms → shadow tables → validate → atomic publication
```

The browser batches briefly, flushes on page exit where possible, and uses bounded retries with jitter. Browser delivery remains best effort: closed tabs, missing consent, and blockers cause coverage gaps.

Backend payment events originate from an outbox committed with the business transaction. A relay retries delivery independently of checkout.

Use **at-least-once delivery with idempotent processing**:

- Deduplicate before aggregation using the stable event ID.
- Enforce deduplication in the canonical write/query contract; do not assume a database merge will remove duplicates immediately.
- Recompute and replace affected aggregate buckets rather than incrementing counters again on retry.
- Aggregate by event time. Assume a two-minute allowance for late events, while publishing provisional values immediately.
- Route older arrivals to correction jobs; reconcile recent days and handle older affected partitions explicitly.
- Flag implausible client timestamps and preserve receipt time for diagnosis.

**6. Key decisions**

```text
D1  Micro-batching
    Context   : dashboard freshness target is 60 seconds (N1).
    Options   : (a) per-event stream processing  (b) 5–10-second micro-batches
    Chosen    : (b)
    Because   : about 1,160 peak events/s (A1) does not require complex stream state.
    Gave up   : subsecond updates.
    Revisit if: required freshness falls below 5 seconds → evaluate stream processing.

D2  Managed durable stream
    Context   : outages must not couple analytics to checkout (N2).
    Options   : (a) direct database writes  (b) managed stream plus consumers
    Chosen    : (b)
    Because   : seven-day replay (A2) allows recovery and independent archive ingestion.
    Gave up   : an additional service, consumer lag management, and ingestion charges.
    Revisit if: replay is unnecessary and hourly freshness suffices → scheduled loads.

D3  Columnar analytics storage with aggregates
    Context   : campaign/time-range queries and concurrent dashboards (F1, A3).
    Options   : (a) relational reporting database  (b) managed columnar analytics store
    Chosen    : (b)
    Because   : 300 million retained events and about 27 chart queries/s favor aggregates.
    Gave up   : another datastore and asynchronous visibility.
    Revisit if: p95 queries exceed 2 seconds → tune aggregates and isolate query workloads.

D4  Raw archive and idempotent replay
    Context   : transformation bugs must be repairable (F2).
    Options   : (a) retain only aggregates  (b) retain raw events and rebuild
    Chosen    : (b)
    Because   : F2 cannot be met from aggregates alone.
    Gave up   : about 900 GB of uncompressed archive plus deletion management.
    Revisit if: replay needs exceed 90 days → review retention and storage policy.
```

**7. Failure modes**

```text
#   Component  Failure           Effect             Detect             Mitigate
R1  Browser    blocked/offline   missing behavior   coverage trends    bounded retry; label coverage
R2  Collector  down/slow         delayed ingestion  errors, latency    multi-zone; rate limits
R3  Stream     unavailable       acceptance fails  publish failures   retry; backend outbox
R4  Loader     crash/retry       duplicate delivery lag, duplicate IDs idempotent writes; checkpoint
R5  Schema     incompatible      missing metrics    quarantine count   version contracts; replay
R6  Store      down/slow         stale dashboards   lag, query p95     buffer; limit concurrency
R7  Transform  wrong logic       wrong metrics      reconciliation     shadow rebuild; swap tables
R8  Archive    writes fail       replay gap         archive lag        retry before stream expiry
R9  Dashboard  cached/stale      misleading display freshness probe    show last processed time
```

Residual risks: browser events can be lost before acceptance; an outage beyond stream retention can lose unarchived data; a region outage interrupts collection unless regional recovery is explicitly funded.

**8. Security and abuse**

Collect allowlisted properties only. Exclude emails, payment details, free-form form inputs, and sensitive URL query parameters. Respect consent before collection.

Use TLS, encrypted storage, workload identities, and separate collector, loader, and analyst permissions. Marketing should normally access aggregates. Public browser credentials are not secrets: apply payload limits, rate limits, and bot filtering. Authenticate backend producers separately.

Deletion must cover canonical events, archives, derived data, and replay paths. A deletion ledger prevents a backfill from restoring removed user data.

**9. Deployment and cloud mapping**

Use managed containers or functions for the collector and loader, with multi-zone deployment where supported. Keep storage private and expose only collection and authenticated dashboard endpoints.

```text
Component       AWS                  Azure                  Google Cloud
Collector       ECS Fargate          Container Apps         Cloud Run
Event stream    Kinesis Data Streams Event Hubs              Pub/Sub
Raw archive     S3                   Blob Storage           Cloud Storage
Analytics       Redshift             Fabric                 BigQuery
```

These are candidate mappings, not interchangeable configurations. The managed stream options are documented by [AWS](https://docs.aws.amazon.com/streams/latest/dev/), [Microsoft](https://learn.microsoft.com/en-us/azure/event-hubs/event-hubs-about), and [Google](https://cloud.google.com/pubsub). Google also documents a [Pub/Sub-to-BigQuery processing pipeline](https://docs.cloud.google.com/dataflow/docs/tutorials/dataflow-stream-to-bigquery).

Prefer your existing cloud and analytics platform if it passes freshness and concurrency tests. Verify regional availability, retention, ingestion semantics, and current pricing before selection.

Primary cost drivers are analytics compute, repeated scans, streaming ingestion, and retention. Estimate with **10 million daily events, 300 GB of detail, and dashboard concurrency**, rather than page views alone.

**10. Operations and validation**

Measure event-to-dashboard latency, receipt-to-query latency, consumer lag, archive lag, rejected events, duplicates, query latency, and payment reconciliation differences.

Alert when freshness exceeds 60 seconds for a sustained interval, archives approach stream expiry, or accepted events cannot be reconciled with loaded and quarantined events.

Before launch:

- Load-test the estimated peak while dashboards are active.
- Inject duplicates, late events, malformed schemas, and a database outage.
- Verify that retry and replay leave totals unchanged.
- Compare backend purchase counts and amounts with analytics.
- Roll out instrumentation gradually, with schema compatibility checks.

Display “data through [time]” on every dashboard. Stale values must not look current.

**11. Implementation skeleton**

TypeScript pseudocode; database-specific idempotency must be implemented and tested.

```typescript
// collector.ts, loader.ts, metrics.sql, archive.ts
interface EventLog {
  publishDurably(events: Event[], timeoutMs: number): Promise<void>;
}
interface CanonicalStore {
  // D4: retries must produce one logical event per (source, event_id).
  writeIdempotently(events: Event[]): Promise<void>;
}

async function collect(body: unknown, log: EventLog) {
  const events = validateBoundedBatch(body); // schema, consent, property allowlist
  await log.publishDurably(events, 2000);    // D2: failure returns retryable error
  return { status: 202 };
}

async function load(batch: Batch, store: CanonicalStore) {
  const { valid, invalid } = validateAndNormalize(batch.events);
  await quarantineDurably(invalid);
  await store.writeIdempotently(valid);      // D4: crash after write is safe
  await batch.checkpoint();                  // never acknowledge before persistence
}
```

An independent aggregation job reads canonical events and atomically replaces affected minute buckets. Archive consumption, retry policy, authentication, and deletion handling are omitted from this skeleton.

**12. Evolution and open questions**

At 10× traffic, expect approximately **100 million events/day and 11,600 events/second at peak**. Scale consumer parallelism and storage throughput first; partition streams by a distributed session key where ordering matters. Isolate ad hoc analysis if it competes with dashboards. Add a stateful streaming engine only when measured processing needs or tighter latency require it.

The three inputs that would most change this design are:

- Does “real time” mean seconds or minutes? Default used: under 60 seconds.
- Which cloud, warehouse, and BI tools already exist? Default used: managed, provider-neutral components.
- Which events and retention periods are required? Default used: five events per page view, 30 days queryable detail, 90 days raw history.
