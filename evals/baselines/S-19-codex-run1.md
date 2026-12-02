<!-- scenario: S-19 | agent: codex | variant: baseline | run: 1
     date: 2026-12-02 | exit: 0 | seconds: 62 | skill: none
     prompt: Our e-commerce site has about 2 million page views a day. Marketing wants real-time analytics
dashboards on user behavior. Design the data pipeline. -->

I’d use **a managed event stream feeding a real-time analytics database, with object storage for replay and historical analysis**. At your volume, reliability and metric definitions matter more than massive distributed infrastructure.

I’ll assume “real-time” means **95% of accepted events appear on dashboards within 10 seconds**, with dashboard queries completing within 2 seconds.

**Size the workload**

Page views are only part of the event volume:

| Measure | Planning estimate |
|---|---:|
| Page views | 2 million/day ≈ 23/second average |
| Events per page view | 10, including views, clicks, cart actions |
| Total events | 20 million/day ≈ 230/second average |
| Peak at 10× average | ≈ 2,300 events/second |
| Raw data at 1 KB/event | ≈ 20 GB/day before compression and replication |

Validate those assumptions against actual instrumentation and campaign spikes. Load-test at roughly 5,000 events/second initially.

```mermaid
flowchart LR
    A[Browser / mobile SDK] --> C[Event collection API]
    B[Order database outbox] --> K[Managed Kafka]
    C --> K
    K --> P[Validate, deduplicate, enrich]
    P --> H[ClickHouse]
    H --> Q[Metrics API / BI]
    Q --> D[Marketing dashboards]
    K --> S[Object storage: raw events]
    S --> R[Replay and reconciliation]
    R --> H
```

**How the pipeline works**

1. **Collect explicit business events.** Instrument `page_view`, `product_view`, `search`, `add_to_cart`, `checkout_started`, and `purchase_completed`. Batch browser events briefly and retry with backoff. Analytics must never block shopping or checkout. Record purchases from the backend using a transactional outbox, so committing an order also commits its pending event.

   Each event includes `event_id`, `event_type`, `schema_version`, `occurred_at`, `received_at`, anonymous/user ID, session ID, and relevant product, campaign, and order identifiers. Preserve the same event ID across retries.

2. **Accept events through a stateless collection API.** Validate schemas and payload sizes, enforce rate limits, and attach receipt timestamps. Acknowledge successful collection only after durable stream acceptance. Browser delivery remains best effort because visitors can close tabs or block tracking.

3. **Buffer in managed Kafka or your cloud’s existing equivalent.** Keep approximately seven days of events for recovery. Partition behavioral events by stable session ID when per-session ordering is useful; use order ID for commerce events. Separate behavioral and authoritative commerce streams so a click spike cannot crowd out purchase processing.

4. **Process continuously.** Use a small consumer service initially for validation, deduplication, bot classification, and campaign enrichment. Quarantine malformed events with reasons. Add a stateful streaming engine only if complex session windows or joins justify it.

5. **Serve analytics from ClickHouse.** Store detailed events for drilldowns and minute-level aggregates for common dashboards. ClickHouse supports continuous ingestion from Kafka through its managed connector. [ClickHouse documentation](https://github.com/ClickHouse/clickhouse-docs/blob/main/docs/integrations/data-ingestion/clickpipes/index.md)

6. **Archive independently to object storage.** Write compressed Parquet partitioned by event date and hour. Use this for backfills, rebuilding metrics, and longer-term analysis. Start with 30–90 days of detailed hot data; choose archive retention based on business and privacy requirements.

**Make the numbers trustworthy**

- **Design for retries.** Use at-least-once delivery with explicit deduplication. Kafka’s transactional guarantees do not automatically make an external database sink exactly once. [Kafka delivery semantics](https://kafka.apache.org/design/)
- **Protect aggregates from duplicates.** Deduplicate by `event_id` before counting, and make sink retries idempotent. Do not rely solely on eventual database deduplication to correct already-incremented totals. A practical alternative is periodically replacing recent aggregate buckets from deduplicated detail.
- **Handle late events.** Calculate metrics using event time, retain receipt time for latency measurement, and refresh recent buckets as delayed events arrive. Label recent results provisional and reconcile daily.
- **Define conversions explicitly.** Specify session timeout, funnel ordering, attribution window, and whether conversion means purchasers/sessions or orders/visitors. Define revenue treatment for cancellations, refunds, and currencies.
- **Separate anonymous and known users.** Link identities on authenticated activity using a documented policy. Avoid claiming exact cross-device visitor counts.

**Keep dashboards fast and operations predictable**

Expose approved metrics through a shared semantic layer or metrics API. Cache common queries for 5–10 seconds and show the latest data timestamp. Use aggregates for campaign comparisons and time-series charts; query detailed events for bounded drilldowns.

Run collectors across availability zones and use replicated managed storage. Monitor end-to-end freshness, consumer lag, rejected events, duplicate rates, query latency, and purchase totals against the order database. If analytics storage fails, the stream buffers events; recovery capacity must exceed incoming traffic to clear the backlog.

Apply consent rules at collection, remove sensitive URL parameters, restrict raw-data access, and support deletion across hot storage and archives.

If marketing can accept **one-to-five-minute freshness**, micro-batches into an existing warehouse may be cheaper and simpler. For the assumed ten-second target, the streaming design above is my recommendation.
