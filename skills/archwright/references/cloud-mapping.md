# Cloud service mapping

When to read this: mapping a neutral design to AWS, Azure, Google Cloud, or a self-run equivalent, or
comparing equivalent services across providers.

## How to use this map

- Design neutral first (components and requirements), then map. The map is a starting point, not
  an endorsement: equivalent services differ in features, limits, and pricing. Name the differences
  that matter for the design.
- Service names change often. When web access exists, check the provider's current docs and say
  "checked against public docs on <date>". Otherwise say "verify against vendor docs".
- If you are unsure a service exists in a provider, write "no direct equivalent known; verify" and
  offer the self-run option. Never invent a service name.
- If the user named a platform, map to it in depth and add one line on portability. If not, give a
  compact three-cloud table for the components that matter.
- Compiled 2026-12-01 from general knowledge, to be cross-checked against the vendors' own service
  comparison pages: https://cloud.google.com/docs/get-started/aws-azure-gcp-service-comparison,
  https://learn.microsoft.com/en-us/azure/architecture/aws-professional/services, and
  https://learn.microsoft.com/en-us/azure/architecture/gcp-professional/services.

Cross-check on 2026-12-01: almost every service name below appears on the vendors' own comparison
pages. These names did not appear there and must be verified individually before the answer relies on
them: AWS MemoryDB, MSK, OpenSearch Service; Azure Cache for Redis (may be renamed), Durable
Functions, Azure CDN; Google Cloud Infrastructure Manager.

## Map

| Capability | AWS | Azure | Google Cloud | Self-run or open source |
| - | - | - | - | - |
| Virtual machines | EC2 | Virtual Machines | Compute Engine | KVM, VMware, bare metal |
| Serverless functions | Lambda | Azure Functions | Cloud Run functions (Cloud Functions) | OpenFaaS, Knative |
| Serverless containers | ECS or EKS on Fargate, App Runner | Container Apps | Cloud Run | Knative |
| Managed Kubernetes | EKS | AKS | GKE | Kubernetes distributions |
| Web app PaaS | Elastic Beanstalk, App Runner | App Service | App Engine, Cloud Run | Dokku, Coolify, CapRover |
| Object storage | S3 | Blob Storage | Cloud Storage | MinIO, Ceph |
| Block and file storage | EBS, EFS, FSx | Managed Disks, Azure Files | Persistent Disk, Filestore | Ceph, NFS |
| Relational database (managed) | RDS, Aurora | Azure SQL, Azure Database for PostgreSQL or MySQL | Cloud SQL, AlloyDB, Spanner | PostgreSQL, MySQL |
| Key-value and document database | DynamoDB | Cosmos DB | Firestore, Bigtable | Cassandra, MongoDB, ScyllaDB |
| In-memory cache | ElastiCache, MemoryDB | Azure Cache for Redis (Azure Managed Redis) | Memorystore | Redis or Valkey, Memcached |
| Message queue | SQS | Service Bus queues, Queue Storage | Cloud Tasks, Pub/Sub | RabbitMQ |
| Pub/sub and event routing | SNS, EventBridge | Service Bus topics, Event Grid | Pub/Sub, Eventarc | NATS, RabbitMQ |
| Streaming log | Kinesis Data Streams, MSK | Event Hubs | Pub/Sub, Managed Service for Apache Kafka | Apache Kafka, Redpanda |
| Workflow orchestration | Step Functions | Durable Functions, Logic Apps | Workflows | Temporal, Airflow, Argo |
| Layer 7 load balancer | Application Load Balancer | Application Gateway, Front Door | Cloud Load Balancing | NGINX, HAProxy, Envoy |
| CDN | CloudFront | Front Door, Azure CDN | Cloud CDN | Varnish, NGINX |
| DNS | Route 53 | Azure DNS | Cloud DNS | CoreDNS, BIND |
| API gateway | API Gateway | API Management | API Gateway, Apigee | Kong, Envoy-based gateways |
| Identity and sign-in | IAM, Cognito | Entra ID, Entra External ID | Cloud IAM, Identity Platform | Keycloak, Authentik |
| Secrets and keys | Secrets Manager, KMS | Key Vault | Secret Manager, Cloud KMS | HashiCorp Vault, OpenBao |
| Web application firewall and DDoS | WAF, Shield | WAF, DDoS Protection | Cloud Armor | ModSecurity, Cloudflare (SaaS) |
| Search | OpenSearch Service | Azure AI Search | Vertex AI Search (or hosted Elasticsearch) | OpenSearch, Elasticsearch |
| Data warehouse and query | Redshift, Athena | Synapse, Fabric | BigQuery | ClickHouse, Trino |
| Batch and stream processing | EMR, Glue, Managed Service for Apache Flink | Databricks, Stream Analytics | Dataflow, Dataproc | Spark, Flink |
| Monitoring, logs, tracing | CloudWatch, X-Ray | Azure Monitor, Application Insights | Cloud Monitoring, Logging, Trace | Prometheus, Grafana, Loki, Tempo, OpenTelemetry |
| CI/CD | CodePipeline, CodeBuild | Azure DevOps, GitHub Actions | Cloud Build, Cloud Deploy | GitHub Actions, GitLab CI, Jenkins, Argo CD |
| Infrastructure as code | CloudFormation, CDK | Bicep, ARM | Infrastructure Manager | Terraform or OpenTofu, Pulumi |
| Private connectivity | PrivateLink, VPC endpoints | Private Link | Private Service Connect | WireGuard, service mesh |
| Hosted LLM access | Bedrock | Azure OpenAI in Foundry | Vertex AI | Self-hosted open-weight models |

## Choosing between equivalents (questions that matter)

- Consistency and transaction model (single-region strong vs multi-region eventual).
- Throughput and size limits per item, per partition, per account.
- Scaling model (provisioned vs on-demand) and what it costs when idle or when spiking.
- Portability: open protocols (Postgres, Kafka API, S3-compatible, Redis) lower the exit cost.
- Operational burden: who patches, upgrades, scales, and gets paged.
- Regional availability and data residency.
