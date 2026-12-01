# Microsoft Azure: design notes

When to read this: the target platform is Azure, or you are mapping a neutral design to Azure in depth. Read
`cloud-foundations.md` first for the provider-neutral rules; this file adds Azure-specific structure and
pitfalls. Compiled from general knowledge on 2026-12-02; service names were cross-checked against the
vendor comparison pages (see `cloud-mapping.md`), behavior and limits were not. Verify against Azure docs.

## Contents
1. Tenant, subscription, and identity structure
2. Network layout
3. Compute choices
4. Data and messaging choices
5. Edge, security, and observability
6. Typical architectures
7. Cost pitfalls
8. Verify list

## 1. Tenant, subscription, and identity structure

- One tenant (directory) with management groups above subscriptions; separate subscriptions per
  environment and workload; policy and role assignments inherited from management groups. The Cloud
  Adoption Framework landing zone guidance is the baseline.
- People sign in through Entra ID with multi-factor authentication and just-in-time elevation. Workloads use
  managed identities, so there are no stored credentials to rotate. Pipelines use workload identity
  federation rather than secrets.
- Send the activity log and resource logs to a central workspace; enforce policy for required tags,
  allowed regions, and encryption.

## 2. Network layout

- Hub-and-spoke virtual networks are the common pattern: a hub with shared services (firewall, gateways,
  DNS), spokes per workload, connected through peering. Smaller systems use one virtual network with
  subnets per tier.
- Use network security groups on subnets, private endpoints for managed data services, and a firewall or
  network virtual appliance for controlled outbound traffic. Zone-redundant resources need regions that
  support availability zones; verify.
- Reserve non-overlapping address ranges before connecting networks.

## 3. Compute choices

| Need | Option | Notes |
| - | - | - |
| Web apps and APIs, least ops | App Service | Plans share compute; deployment slots |
| Containers without managing a cluster | Container Apps | Scale to zero, built on Kubernetes |
| Event glue and small functions | Azure Functions | Hosting plans differ in cold start and limits; verify |
| Kubernetes ecosystem | AKS | Platform and upgrade work |
| Steady load, special needs | Virtual Machines with scale sets | You patch and scale |

## 4. Data and messaging choices

- Relational: Azure SQL Database or managed PostgreSQL or MySQL flexible server with zone-redundant high
  availability where offered; geo-replication for cross-region recovery.
- Globally distributed key-value and documents: Cosmos DB (choose the consistency level and partition key
  deliberately; request units drive cost).
- Cache: managed Redis offering (naming has changed; verify the current product). Storage accounts for
  blobs, files, and queues; lifecycle policies for tiering.
- Messaging: Service Bus (queues and topics with sessions, dead-lettering), Event Grid (event routing),
  Event Hubs (streams, Kafka-compatible endpoint). Workflows: Logic Apps or durable function workflows.

## 5. Edge, security, and observability

- Front Door as global entry with CDN and web application firewall; Application Gateway for regional layer 7
  load balancing; DDoS protection plans for exposed virtual networks.
- Key Vault for secrets, keys, and certificates, accessed through managed identity; Defender plans for
  threat detection (verify scope and cost).
- Azure Monitor with Application Insights for metrics, logs, and traces; OpenTelemetry is supported.

## 6. Typical architectures

```text
Web API (growth tier):
  Front Door -> Container Apps or App Service (zones) -> Azure SQL or PostgreSQL
  async: Service Bus -> worker; files: Blob Storage via SAS tokens; secrets: Key Vault
Serverless API:
  Front Door -> Functions -> Cosmos DB; events: Event Grid -> Functions
Data pipeline:
  sources -> Event Hubs or storage landing -> Databricks or Fabric jobs -> lake or warehouse
```

## 7. Cost pitfalls

Egress and inter-region transfer; premium tiers left on in non-production; Cosmos DB request units sized for
peak all day; App Service plans with idle capacity; log analytics ingestion volume; firewall and gateway
hourly costs; unattached disks and old snapshots; public IPs and private endpoints that bill per hour. Use the
Azure pricing calculator, and say so.

## 8. Verify list

Region and zone support for each service; current names of renamed services (cache, identity, data
platform); quotas per subscription and region; failover behavior and times; limits for functions and
messaging; pricing; SLAs.

Sources: Azure Well-Architected (https://learn.microsoft.com/en-us/azure/well-architected/), Azure landing
zones (https://learn.microsoft.com/en-us/azure/cloud-adoption-framework/ready/landing-zone/), Azure pricing
calculator (https://azure.microsoft.com/en-us/pricing/calculator/).
