<!-- scenario: S-16 | agent: codex | variant: skill | run: 3
     date: 2026-12-02 | exit: 0 | seconds: 46
     prompt: Our cloud bill doubled in three months while traffic grew 30 percent. We run a web API, a Postgres database, a queue with workers, and store user uploads. Where should we look first? -->

Cost review — start with **which line items added the most dollars**, then investigate those components.

Assuming “traffic” means comparable request counts, your cost per request increased by **54%**: `2 / 1.3 - 1 ≈ 0.54`. That signals more work per request, accumulated storage, increased capacity, or changed pricing—not necessarily inefficiency alone.

1. **Compare billing periods on the same basis.** Export daily costs for the last three months, grouped by service, usage type, environment, and region. Rank by absolute dollar increase. Separate usage growth from expired credits, discounts, commitments, and one-time charges. Match the dates of cost jumps to deployments and infrastructure changes.

2. **Inspect API and worker compute.** Look for increased instance sizes/counts, higher minimum replicas, idle staging environments, and autoscaling that never scales back down. Compare CPU/memory and instance-hours against successful requests and completed jobs. For workers, check **jobs per request, runtime per job, retries, and duplicate processing**—30% more requests can create much more than 30% more work.

3. **Check Postgres capacity and query work.** Identify instance upgrades, added replicas, provisioned I/O, storage, and backup growth. Compare query calls and total execution time by query, rows scanned, I/O, and connections. A query regression or missing index may have triggered a costly capacity increase.

4. **Trace upload storage and delivery separately.** Measure stored GB, versions, incomplete multipart uploads, download GB, and requests per object. Storage accumulates even with flat traffic; larger files or repeated downloads can increase bandwidth much faster than request counts. Check internet egress, NAT processing, and cross-zone/region transfer. These are distinct cost drivers in [AWS’s transfer-cost guidance](https://docs.aws.amazon.com/wellarchitected/latest/framework/cost04-bp02.html).

5. **Check logging and forgotten resources.** Debug logs, tracing volume, high-cardinality metrics, snapshots, unattached disks, and abandoned environments can grow independently of user traffic.

Use this inferred flow to locate repeated work and billable data movement:

```text
Client -- requests (sync) --> API -- SQL (sync) --> Postgres
                              |
                              +-- enqueue (async) --> Queue
Queue -- delivery (async) --> Workers
API / Workers -- object reads/writes (sync) --> Upload storage
Upload storage -- downloads (sync; route unknown) --> Client
```

**Prioritize savings by evidence and risk:** remove confirmed idle capacity first; fix retries and expensive queries next; rightsize using peak-load measurements. Storage lifecycle changes need retention and retrieval checks. Buy commitments only after establishing the capacity you actually need.

For each proposed fix, estimate `removed billable units × effective rate`, subtract replacement costs, and verify savings alongside API latency/errors, queue age, and database health. Track cost per successful request, per completed job, and per GB delivered.

Which cloud provider are you using, and which three billing line items increased most? I’ve assumed a provider-neutral setup so far.
