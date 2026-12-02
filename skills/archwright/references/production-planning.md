# Production planning: how hosting works and how to go live

When to read this: the user wants to take a system to production, asks where or how to host it, asks how
a hosting model behaves under load or failure, or needs a launch, cutover, or go-live plan. Pair it with
`service-selection.md` for choosing services and `edge-cases.md` for the edge-case pass.

## Contents
1. What a production plan answers
2. How each hosting model runs your code
3. What you still own on any platform
4. Environments and promotion
5. Readiness gates
6. Phased go-live
7. Cutover: data, DNS, and traffic
8. Launch day and the first weeks
9. Output shape for a production plan

## 1. What a production plan answers

A senior architect's plan answers six questions, in this order, with numbers:
1. What must be true in production (targets, data to protect, compliance, budget, team on call)?
2. Where does it run, and how does that platform actually behave when load rises or a part dies?
3. Which service fills each role, scored against criteria, and where does that choice stop fitting?
4. What has to be proven before launch (the readiness gates)?
5. How does traffic and data move from today's setup to production, and how do we back out?
6. What do we watch on launch day, and what happens in the first weeks?

## 2. How each hosting model runs your code

Explain the chosen model in these terms, so the user knows what happens at 3 a.m.:

| Model | How a request is served | How it scales | How a deploy happens | When an instance or zone dies | Watch out for |
| - | - | - | - | - | - |
| Platform as a service | A managed load balancer routes to app instances the platform runs from your build | Instance count set by you or by rules on CPU, memory, or requests | Platform builds a new version, starts new instances, shifts traffic, stops old ones | Platform replaces the instance; multi-zone only on some tiers (verify) | Plan tiers decide zones, memory, and sleep; long requests and websockets may be capped |
| Serverless containers | Requests go to container instances started on demand from your image | Per-request concurrency setting; scales out in seconds, can scale to zero | New revision receives a share of traffic, then all of it | Instances are disposable; regional services spread across zones (verify) | Cold starts when scaled to zero; request timeouts; connection limits to the database |
| Serverless functions | Each event invokes a function instance; idle instances are reused for a while | One invocation per instance at a time (often); scales by adding instances | Upload a new version, move an alias | Platform retries some event types, not HTTP | Cold starts, duration and payload limits, connection storms on the database, cost at steady high load |
| Managed Kubernetes | Ingress controller routes to pods placed on nodes by the scheduler | Pod autoscaler adds pods; cluster autoscaler adds nodes (minutes) | Rolling update replaces pods behind readiness probes | Scheduler moves pods; node and zone spread needs explicit rules | Upgrades, node patching, networking, and cluster add-ons are your job |
| Virtual machines | Your load balancer routes to processes you run on VMs | Autoscaling groups start VMs from an image (minutes) | You build the image or ship code; you script the rollout | Group replaces the VM; you design zone spread | Patching, images, disks, and process supervision are your job |

Managed data services behave similarly: a primary with a standby in another zone. On failover the endpoint
moves; connections drop for seconds to a minute or two (verify the provider's figure). Applications must
reconnect and retry idempotently. Read replicas are asynchronous: reads can be stale.

## 3. What you still own on any platform

The provider runs hardware and the managed layer. You still own: application correctness and data model;
identity and permissions; secrets; backups you have restored at least once; schema migrations; capacity
settings and limits; cost; monitoring and alerts; incident response; dependency upgrades and security
patches in your code and images; data deletion and privacy obligations. Say this plainly; teams often
assume "managed" means "someone else is on call".

## 4. Environments and promotion

At least: local, a shared staging environment that mirrors production topology at smaller size, and
production. Separate accounts or projects for production. The same build artifact moves from staging to
production; only configuration differs. Infrastructure is code. Database changes are versioned migrations
that are backward compatible for one release (expand, migrate, contract). Seed staging with synthetic or
masked data, never raw production personal data.

## 5. Readiness gates

Each gate is a yes or no with evidence. Launch only when all are yes or an owner accepts a named risk.

| Gate | Evidence |
| - | - |
| Targets agreed | Written SLOs, RPO and RTO, peak load assumption |
| Load proven | Load test at 2x expected peak passes the latency target; first bottleneck known |
| Failure proven | Instance kill, database failover, and dependency outage tested in staging |
| Data safe | Automated backups; one restore done and timed; migrations rehearsed on a copy |
| Secure | No secrets in code; least-privilege roles; TLS; dependency scan clean or accepted; authorization tests |
| Observable | Dashboards for the four golden signals; alerts routed to a person; logs searchable; trace on the main path |
| Operable | Runbooks for the top failure rows; on-call named; rollback tested once |
| Cost bounded | Estimate from the pricing calculator; budget alerts set |
| Legal and privacy | Data map, retention, deletion path, terms and privacy notice as required (ask; do not assume) |

## 6. Phased go-live

1. Foundations: accounts, network, identity, infrastructure code, pipelines, secrets, monitoring.
2. Staging: full stack deployed by the pipeline; gates exercised there.
3. Private production: production stack live, internal users and synthetic checks only.
4. Limited launch: a small share of real users (a few customers, a region, or a percentage behind a flag);
   compare error rate and latency against targets for a set period.
5. General availability: open to all; capacity at the planned headroom.
6. Hardening: first-weeks fixes, cost tuning, runbook updates, a game day.

Each phase names its exit criterion and its rollback.

## 7. Cutover: data, DNS, and traffic

- Data: for a new system, load reference data and verify counts. For a migration, choose a dump and restore
  in a maintenance window (small data, downtime allowed) or replication with a short switch (larger data,
  little downtime). Freeze writes, verify row counts and checksums, then switch.
- DNS: lower the record TTL days before; switch; keep the old target alive until old TTLs expire; raise TTL
  after.
- Certificates: issue and validate before the switch; automate renewal; alert on expiry.
- Traffic: shift gradually when the platform allows (weighted routing, canary revision).
- Rollback: written, rehearsed, with the decision owner and the trigger ("error rate over X for Y minutes").
  Know which steps cannot be rolled back (sent emails, charged cards, destructive migrations) and gate them.

## 8. Launch day and the first weeks

Watch: error rate and latency against the SLO, saturation (CPU, memory, connections, queue age), database
health, third-party error rates, sign-up and key-flow conversion, cost burn. Staff a named incident lead.
Freeze unrelated changes. After launch: review alerts that fired or should have, tune autoscaling and
limits from real traffic, compare real numbers with the napkin math and update it, run a restore drill and
a failover drill within the first month.

## 9. Output shape for a production plan

Mode line "Production plan", then a "Follows:" line. Then these parts, in order, each as a
numbered heading:
1. Production requirements: targets, data classes, constraints, numbers (with arithmetic).
2. Hosting model and how it runs this app: the table row from section 2 applied to this system.
3. Service selection: the scored table from `service-selection.md`, one row per role, plus where each
   choice stops fitting.
4. Production architecture: text diagram with zones, network boundaries, and managed services.
5. Failure: the single point of failure table (`design-review-checklist.md`), the failure table, and
   the edge cases from `edge-cases.md`.
6. Data protection: the table from `data-management.md` (backup method, copies and places, RPO,
   RTO, tested), following 3-2-1 with an immutable copy.
7. Readiness gates: the table in section 5, filled for this system.
8. Go-live plan: phases with exit criteria and rollback; the cutover steps.
9. Operations: SLOs, alerts, on-call, cost budget; first-weeks plan.
10. Decisions: six-field blocks for the hosting model, the database, and any choice the user may
    question.
Mark every price, limit, and SLA "verify against provider docs".
