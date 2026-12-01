# Cloud foundations

When to read this: any design that will run on a cloud or hosting platform: account structure, networking,
identity, regions and zones, quotas, cost, infrastructure as code, migration, portability, multi-cloud.

## Contents
1. Foundations to raise in every cloud design
2. Cost model and what surprises people
3. Infrastructure as code and delivery
4. Migration and modernization
5. Portability, lock-in, and multi-cloud
6. Output rules for the deployment section

## 1. Foundations to raise in every cloud design

1. Account structure: separate accounts, subscriptions, or projects per environment and workload,
   under one organization with guardrail policies. Use the provider's landing-zone guidance.
2. Networking: private networks (VPC or VNet); only load balancers and gateways are public; controlled
   outbound access; private endpoints to managed services; allow-list security rules; DNS plan;
   connectivity to on-premises if needed. Watch NAT and cross-zone data charges.
3. Identity: roles instead of long-lived keys; workload identity for services; least privilege;
   separate admin and runtime roles; MFA and break-glass access for humans; audit logs on.
4. Regions and zones: know which services are zonal, regional, or global. Spread stateful and
   stateless tiers across at least two or three zones. Choose regions by latency, residency, service
   availability, price, and carbon intensity.
5. Quotas and limits: list the ones the design touches and plan increases before launch.
   Control-plane operations are less reliable than the data plane in an outage, so recovery must not
   depend on creating new resources.
6. Shared responsibility: state what the provider secures and what you must secure for each service
   model (infrastructure, platform, or software as a service).
7. Tagging, budgets, alerts: cost-allocation tags, per-environment budgets, anomaly alerts.
8. Composite availability: bounded by the product of serial dependencies. Published SLAs are
   contractual credits, not guarantees. Redundancy helps only when failure modes are independent.

## 2. Cost model and what surprises people

- Data transfer: egress to the internet, cross-region, and often cross-zone. Inbound is usually free.
- NAT gateways, load balancer hours plus capacity units, and private endpoints carry hourly and
  per-GB charges.
- Managed-service premium versus self-run cost plus staff time.
- Serverless crossover: cheaper at low or spiky load, often more expensive than reserved capacity at
  steady high load (see `hosting-models.md`).
- Commitments (reserved instances, savings plans, committed use) for steady load; spot or
  preemptible capacity for interruptible work.
- Logging and metrics can cost more than compute. Control volume and cardinality.
- Storage tiers and lifecycle rules; retrieval and minimum-duration fees.
- Idle and orphaned resources: forgotten non-production environments, unattached disks, old
  snapshots.
- Always give an order-of-magnitude monthly range with its inputs, and tell the user to confirm in
  the provider's pricing calculator. Never state a price as fact.

## 3. Infrastructure as code and delivery

Everything reproducible from code: Terraform or OpenTofu (multi-cloud), CloudFormation or CDK (AWS),
Bicep (Azure), Pulumi (general languages). Separate state per environment, remote and locked state,
plan before apply, policy checks, drift detection, and no manual console changes except recorded
break-glass. Pipelines use short-lived federated credentials, not stored keys. GitOps for
Kubernetes. Give structure and pointers by default; emit snippets only when asked.

## 4. Migration and modernization

Six strategies per workload: rehost, replatform, refactor, repurchase (move to a software-as-a-service
product), retire, retain. Steps: inventory and dependency map, pick a strategy per workload, build the
landing zone, migrate data with a rollback plan (replicate, then cut over), run in parallel, measure,
decommission. Use strangler routing for incremental moves. Estimate data transfer time and cost.

## 5. Portability, lock-in, and multi-cloud

Lock-in is a cost to price, not a sin. Reduce it where cheap (containers, standard SQL or
Postgres-compatible databases, open protocols such as the Kafka API, S3-compatible APIs, OpenTelemetry).
Accept it where a managed service delivers real value. Write down the exit path. Multi-cloud for
resilience against a whole provider failing is rarely worth its cost; multi-zone and multi-region within
one provider usually cover the real risk. Justify multi-cloud only with a concrete requirement
(regulation, acquisition, customer demand).

## 6. Output rules for the deployment section

1. Neutral design first, then the "Deployment and cloud mapping" section.
2. Hosting model and why, with the trigger for any step up in operational burden.
3. Component-to-service mapping (see `cloud-mapping.md`).
4. Zone and region layout, network boundaries, identity and secrets approach.
5. Cost drivers with an order-of-magnitude estimate and its inputs.
6. A "verify" list: quotas, limits, SLAs, prices, and any service whose availability in the chosen
   region you could not confirm.
7. Add the provider's well-architected reliability or security checklist items as review prompts
   only where they change the design.
