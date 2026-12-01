<!-- scenario: S-16 | agent: codex | variant: baseline | run: 1
     date: 2026-12-02 | exit: 0 | seconds: 37
     prompt: Our cloud bill doubled in three months while traffic grew 30 percent. We run a web API, a Postgres database, a queue with workers, and store user uploads. Where should we look first? -->

**Start with what contributed the most extra dollars to the bill.** With spend up 100% and traffic up 30%, cost per request rose about **54%** (`2 ÷ 1.3 − 1`). That’s a useful signal, though larger uploads or more background work could explain some of it.

Compare the earlier and latest months using equal-length periods. Break costs down by **service, usage type, region, and environment**, then rank by dollar increase. Separate increased usage from changed rates, expired discounts, and exhausted credits. Billing tools support this kind of breakdown—for example, [AWS Cost Explorer’s filters](https://docs.aws.amazon.com/cost-management/latest/userguide/ce-filtering.html).

For your stack, investigate these candidates:

| Area | What to check first | Useful measure |
|---|---|---|
| **API and workers** | Added instances, higher minimum replicas, autoscaling that never scales down, larger instance sizes, idle staging environments | Compute hours per 1,000 requests or completed jobs |
| **Queue processing** | Retry storms, duplicate jobs, increased jobs per request, longer processing times, frequent empty polling | Attempts per successful job; worker seconds per job |
| **Postgres** | Instance upgrades, added replicas, storage/IOPS growth, backup retention; expensive queries causing more work per request | DB cost and query time per 1,000 requests |
| **Uploads and delivery** | Stored bytes accumulating, larger files, old versions, abandoned multipart uploads, repeated downloads, reduced cache hits | Stored GB, downloaded GB, and requests per active user |
| **Network and observability** | Internet egress, NAT processing, cross-zone/region transfers, verbose logs, increased trace sampling or retention | Transfer GB and log GB per 1,000 requests |

Idle resources, storage lifecycle gaps, and incomplete uploads are recognized cost investigation targets in [AWS’s optimization checks](https://docs.aws.amazon.com/awssupport/latest/user/cost-optimization-checks.html); the same categories are worth checking with your provider.

**Then correlate the biggest increases with deployment and infrastructure changes.** A sudden step suggests a resize, new resource, configuration change, or discount expiry. A steady climb suggests accumulating storage, growing workload, or increasing work per request.

Your first deliverable should be: “These three line items explain most of the increase, and here’s whether each grew because of volume, price, or work per request.” That tells you where optimization will actually pay off.

Which cloud provider are you using, and which services show the largest dollar increases?
