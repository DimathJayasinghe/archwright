# Google Cloud: design notes

When to read this: the target platform is Google Cloud, or you are mapping a neutral design to Google Cloud
in depth. Read `cloud-foundations.md` first for the provider-neutral rules; this file adds Google
Cloud-specific structure and pitfalls. Compiled from general knowledge on 2026-12-02; service names were
cross-checked against the vendor comparison pages (see `cloud-mapping.md`), behavior and limits were not.
Verify against Google Cloud docs.

## Contents
1. Organization, project, and identity structure
2. Network layout
3. Compute choices
4. Data and messaging choices
5. Edge, security, and observability
6. Typical architectures
7. Cost pitfalls
8. Verify list

## 1. Organization, project, and identity structure

- One organization with folders and projects; a project per environment and workload is the unit of
  billing, quota, and access. Organization policies set guardrails.
- People sign in through a central identity provider; access is granted to groups through IAM roles at the
  lowest scope that works. Workloads run as service accounts with minimal roles; use workload identity
  federation for pipelines and other clouds instead of exported keys.
- Enable audit logs and route them to a central project or sink.

## 2. Network layout

- VPC networks are global resources with regional subnets. Shared VPC lets a host project own the network
  while service projects own workloads.
- Firewall rules apply at the network level with tags or service accounts as targets. Private access to
  Google APIs and Private Service Connect keep managed-service traffic off the public internet.
- The global external load balancer gives a single anycast entry point with CDN and Cloud Armor in front;
  regional load balancers exist for regional needs. Verify which type fits.

## 3. Compute choices

| Need | Option | Notes |
| - | - | - |
| Containers, least ops | Cloud Run | Scales to zero; request-based or instance-based billing; verify limits |
| Event glue and small functions | Cloud Run functions (formerly Cloud Functions) | Check generation differences |
| Kubernetes ecosystem | GKE (Autopilot or Standard) | Autopilot trades control for less node work |
| Simple web app PaaS | App Engine | Mature; fewer new features |
| Steady load, special needs | Compute Engine with managed instance groups | You patch and scale |

Default for a new HTTP API: Cloud Run behind the global load balancer, with a managed database.

## 4. Data and messaging choices

- Relational: Cloud SQL (PostgreSQL, MySQL) with high availability; AlloyDB for heavier PostgreSQL
  workloads; Spanner for horizontally scalable relational data with strong consistency across regions
  (cost and modeling implications; verify fit).
- Key-value and documents: Firestore for application documents, Bigtable for very high-throughput wide-column
  and time-series access.
- Cache: Memorystore. Object storage: Cloud Storage with storage classes and lifecycle rules.
- Messaging: Pub/Sub (topics and subscriptions, push or pull, dead-letter topics, ordering keys), Cloud
  Tasks (task queues with rate control), Eventarc (event routing), managed Kafka where Kafka compatibility
  matters. Workflows for orchestration.
- Analytics: BigQuery as the managed warehouse (control cost with partitioning, clustering, and query
  limits); Dataflow for batch and stream processing.

## 5. Edge, security, and observability

- Cloud CDN and Cloud Armor (WAF and DDoS controls) on the load balancer; Identity-Aware Proxy for
  internal apps.
- Secret Manager and Cloud KMS; VPC Service Controls to limit data exfiltration from managed services where
  policy requires it (verify scope).
- Cloud Monitoring, Logging, and Trace; OpenTelemetry works. Log sinks and retention drive cost.

## 6. Typical architectures

```text
Web API (growth tier):
  global load balancer + Cloud Armor -> Cloud Run (multi-zone) -> Cloud SQL HA
  async: Pub/Sub -> worker service; files: Cloud Storage via signed URLs
Serverless API:
  load balancer -> Cloud Run functions -> Firestore; events: Eventarc
Data pipeline:
  sources -> Pub/Sub or Cloud Storage -> Dataflow -> BigQuery -> dashboards
```

## 7. Cost pitfalls

Network egress between regions and to the internet; BigQuery scans without partition pruning; minimum
instances left running in non-production; over-provisioned database tiers; logging volume; idle load
balancer forwarding rules and static addresses; Spanner node counts sized for peak all day; uncommitted spend
for steady load. Use the pricing calculator, and say so.

## 8. Verify list

Regional availability and quotas per project; current product naming (functions generations, Kubernetes
modes); failover behavior of managed databases; limits for Cloud Run, Pub/Sub, and Cloud Tasks; pricing; SLAs.

Sources: Google Cloud Architecture Framework (https://cloud.google.com/architecture/framework), Google Cloud
Architecture Center (https://cloud.google.com/architecture), pricing calculator
(https://cloud.google.com/products/calculator).
