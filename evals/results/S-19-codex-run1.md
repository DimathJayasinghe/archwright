<!-- scenario: S-19 | agent: codex | variant: skill | run: 1
     date: 2026-12-02 | exit: 0 | seconds: 127 | skill: f17d284
     prompt: Our e-commerce site has about 2 million page views a day. Marketing wants real-time analytics
dashboards on user behavior. Design the data pipeline. -->

Mode: Greenfield design · Standard depth

**Use a managed event log, short batch processing, and an analytics store.**
Target dashboards that update within 60 seconds; keep analytics off the checkout path.
Preserve raw events so incorrect metrics can be rebuilt.

**1. REQUIREMENTS AND NFRS**

- **F1:** Track page views, product views, searches, cart actions, checkout steps, and purchases.
- **F2:** Show traffic, active sessions, conversion funnels, and revenue by campaign, device, and product.
- **N1:** Proposed freshness target: 95% of accepted events visible within 60 seconds.
- **N2:** Proposed dashboard target: p95 queries under 2 seconds; collection availability 99.9%.
- **N3:** Retries must not inflate counts. Purchases come from the backend; browser tracking is best effort.

Assumptions: **A1:** five events per page view; **A2:** peak traffic is 10× average; **A3:** events average 1 KB; **A4:** retain seven days in the log, 90 days of raw events, and 13 months of daily aggregates; **A5:** approximately 20 dashboard viewers.

Subsecond personalization, fraud detection, and financial reporting are outside this pipeline’s initial scope.

**2. NAPKIN MATH**

```text
Page views     2,000,000 / 86,400                 = 23/s average
Events         2,000,000 × 5                     = 10 million/day
Event rate     10,000,000 / 86,400               = 116/s average
Peak           116 × 10                         = 1,160 events/s
Ingress        1,160 × 1 KB                      = 1.16 MB/s peak
Raw storage    10 million × 1 KB                 = 10 GB/day
90-day archive 10 GB × 90                        = 900 GB uncompressed
7-day log      10 GB × 7                         = 70 GB logical
3 log replicas 70 GB × 3                         = 210 GB physical, if configured
30-day detail  10 million × 30                   = 300 million rows
Dashboard load 20 viewers × 8 panels / 15 seconds = 10.7 queries/s uncached
```

These are estimates, excluding indexes and storage overhead. Compression should reduce archive size, but measure it.

**Ingestion is modest; repeated scans of hundreds of millions of events are the likely bottleneck.** Precomputed dashboard aggregates matter more than a large ingestion cluster.

**3. ARCHITECTURE**

The access patterns are append-only events, deduplication by event ID, session-level funnels, and time-range aggregations by a few dimensions. Those favor an analytical store separate from the commerce database.

```text
Browser SDK                         Order database + transactional outbox
    │ 1 async HTTPS events              │ 2 async relay; authenticated
    └─────────────────┬─────────────────┘
                      ▼
              Collection API
                      │ 3 sync durable append; then acknowledge
                      ▼
              Managed event log
                 │                 │
  4 async consume│                 │5 async independent archive consumer
                 ▼                 ▼
       Micro-batch worker       Raw object storage
       validate + deduplicate       │
                 │                 │6 async replay, same transformations
                 ◀─────────────────┘
                 │ 7 async publish clean events + aggregates
                 ▼
            Analytics store
                 ▲
                 │ 8 sync bounded queries
             BI dashboard
```

Use one ingestion application and one worker deployment. Managed infrastructure avoids operating a broker cluster solely for this workload.

**4. DATA MODEL AND API**

```text
event:
  event_id, schema_version, event_type
  occurred_at, received_at
  anonymous_id, session_id, consent_state
  user_id? (pseudonymous), product_id?, order_id?
  campaign_id?, device_type?, page_path
  properties (allowlisted and size-bounded)

clean_events:
  logical unique key = event_id
  partition = event_date; organize for event_type and session queries

minute_metrics:
  key = minute + campaign_id + device_type + event_type
  values = event_count, order_count, revenue_by_currency

session_facts:
  key = session_id
  first_seen, last_seen, campaign, funnel milestones
```

Define revenue and attribution explicitly: for example, paid orders net of subsequent refunds, grouped by currency, with session-entry campaign attribution. Do not sum distinct-user counts across minute buckets; compute distincts for the requested range or merge sketches.

`POST /events` accepts bounded batches and returns success only after durable acceptance. Partial failures return per-event status. Clients retry failed or uncertain events with their original IDs, exponential backoff, and jitter. Invalid schemas return validation errors; throttling returns `429`.

Dashboards are eventually consistent and show both “data through” time and provisional status.

**5. REQUEST FLOWS**

```text
Track:
SDK → collector → durable log → acknowledgement
                    ↓
             worker → clean data → refreshed aggregates

Purchase:
order transaction → order + outbox row committed together
outbox relay → collector → log → deduplicated purchase metric

Read:
dashboard → analytics query → published aggregate snapshot → result + freshness
```

Start with processing every 15 seconds and dashboard refresh every 15 seconds. Keep the remaining freshness budget for collection, processing, and queries; verify the complete path under load.

Process by **event time**, retaining ingestion time for diagnostics. Recompute affected recent buckets for late events; accept routine lateness up to an assumed 24 hours. Older arrivals trigger partition repair. Sessions remain provisional until an assumed 30-minute inactivity timeout.

**6. DECISIONS**

```text
D1  Short batches
    Context   : N1 permits 60-second freshness.
    Options   : (a) per-event stateful streaming (b) 15-second micro-batches
    Chosen    : (b)
    Because   : roughly 1,160 peak events/s does not require complex streaming state.
    Gave up   : subsecond results; recent metrics remain provisional.
    Revisit if: freshness must be below 5 seconds → evaluate stream processing.

D2  Durable log and raw archive
    Context   : N3 requires safe retries; transformations must be recoverable.
    Options   : (a) collector writes directly to analytics (b) log plus archive
    Chosen    : (b)
    Because   : A4 provides seven days of fast replay and 90 days for rebuilding.
    Gave up   : additional storage and two independently monitored consumers.
    Revisit if: outages approach seven days → extend retention before data expires.

D3  Analytical serving with aggregates
    Context   : F2 requires multidimensional queries across 300M monthly events.
    Options   : (a) query commerce database (b) separate analytical store
    Chosen    : (b), with minute and daily aggregates
    Because   : A5 produces about 11 panel queries/s; aggregates bound scan work.
    Gave up   : another data copy and eventual consistency.
    Revisit if: p95 exceeds 2 seconds under expected load → tune tables,
                isolate query compute, then consider a dedicated serving engine.
```

**7. FAILURE MODES**

```text
#  Component    Failure          Effect             Detect             Mitigate
R1 SDK          blocked/offline  missing behavior   coverage trends    bounded retry buffer
R2 Collector    down/overloaded  delayed/lost data  errors, latency    replicas, rate limits
R3 Event log    unavailable      cannot accept      append failures    retry; never false-ack
R4 Worker       crash/duplicates inflated counts    uniqueness checks  idempotent merge
R5 Analytics    slow/down        stale dashboards   freshness, p95     log buffering; cap queries
R6 Archive      export failure  replay gap          archive lag        retry before log expiry
R7 Schema/code  wrong data       misleading metrics quality checks     quarantine; rebuild
R8 Outbox relay stopped         missing purchases  outbox age         retry; order reconciliation
R9 BI layer     stale cache      old results        displayed timestamp expire cache; stale badge
```

Residual risks: browser events cannot be complete because of consent choices, blocking, and device loss. A regional outage can interrupt collection; multi-zone deployment alone does not provide regional disaster recovery.

**8. SECURITY AND ABUSE**

Collect only allowlisted fields. Strip URL query strings and exclude payment details, emails, and arbitrary form inputs. Honor consent before collection; pseudonymize identifiers.

The public browser endpoint is untrusted: apply payload limits, rate limits, and bot classification. Only authenticated backend producers can emit authoritative purchase events. Protect dashboards with SSO and role-based access; restrict raw-event access. Apply deletion and retention policies to raw, clean, derived, and replayed data.

**9. DEPLOYMENT AND CLOUD MAPPING**

Use your existing cloud, one region initially, and managed multi-zone services where supported. Run replicated collectors behind a load balancer; keep storage private and use workload identities.

```text
Role             AWS                  Azure                  Google Cloud
Event transport  Kinesis Data Streams Event Hubs             Pub/Sub
Raw archive      S3                   Blob Storage           Cloud Storage
Analytics        Redshift             Azure Data Explorer    BigQuery
Compute          Managed containers   Managed containers     Managed containers
```

These are candidate mappings, with different sink and query semantics to validate. Official documentation covers [Kinesis consumption and retention](https://docs.aws.amazon.com/streams/latest/dev/key-concepts.html), [Event Hubs consumer groups](https://learn.microsoft.com/en-us/azure/event-hubs/event-hubs-about), and [BigQuery ingestion options](https://docs.cloud.google.com/bigquery/docs/loading-data).

Use streaming ingestion APIs where appropriate; a 15-second processing cadence need not create a warehouse load job every 15 seconds. Verify quotas, regional availability, and pricing before provisioning.

Main cost drivers: analytics compute and scans, log retention, raw retention, and cross-service traffic. Avoid refreshing every dashboard panel against raw events.

**10. OPERATIONS**

Monitor end-to-end freshness, oldest unprocessed event, archive lag, collection errors, duplicate rates, rejected schemas, query latency, and cost per million events. Reconcile authoritative purchase counts against the order system daily.

Alert when freshness exceeds 60 seconds for five minutes, and separately when backlog threatens retention. Show stale data explicitly.

Roll out events gradually, compare results with existing reporting, and load-test at twice the estimated peak. Inject duplicate delivery, worker crashes after writes, late events, and analytics outages. Backfills use separate capacity and publish only after validation.

**11. CODE SKELETON**

Illustrative TypeScript; modules: `collector`, `worker`, `contracts`, and `storage`.

```typescript
interface Event {
  event_id: string;
  schema_version: number;
  occurred_at: string;
  event_type: string;
}

interface PipelineStore {
  // Atomic, idempotent merge by event_id; marks affected buckets dirty.
  mergeAndMarkDirty(events: Event[]): Promise<void>;
  // Rebuilds from clean events; atomically publishes, then clears dirty state.
  publishDirtyBuckets(): Promise<void>;
}

async function processBatch(
  events: Event[],
  store: PipelineStore,
  checkpoint: () => Promise<void>
) {
  const valid = await validateAndQuarantine(events);
  await store.mergeAndMarkDirty(valid); // D2: safe after crash/redelivery
  await store.publishDirtyBuckets();   // D3: replace totals, never blindly increment
  await checkpoint();                 // advance only after durable publication
}
```

Adapters must implement those atomic boundaries, timeouts, bounded retries, and durable quarantine. Where multi-table transactions are unavailable, publish versioned outputs through a manifest pointer.

**12. EVOLUTION**

At 10× traffic, expect approximately 11,600 peak events/s and 100 GB/day raw. Increase transport and worker capacity, partition processing, and isolate backfills. Introduce stateful streaming only when tighter freshness or complex live session logic requires it.

The three inputs that would most change this design are:

- Does “real-time” mean under 5 seconds, under 60 seconds, or several minutes? Default: 60 seconds.
- Which cloud and analytics tools do you already use? Default: managed services on your existing cloud.
- How many events occur per page, and how long is detailed history needed? Default: five events and 90 days.
