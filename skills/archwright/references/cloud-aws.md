# Amazon Web Services: design notes

When to read this: the target platform is AWS, or you are mapping a neutral design to AWS in depth. Read
`cloud-foundations.md` first for the provider-neutral rules; this file adds AWS-specific structure and
pitfalls. Compiled from general knowledge on 2026-12-02; service names were cross-checked against the
vendor comparison pages (see `cloud-mapping.md`), behavior and limits were not. Verify against AWS docs.

## Contents
1. Account and identity structure
2. Network layout
3. Compute choices
4. Data and messaging choices
5. Edge, security, and observability
6. Typical architectures
7. Cost pitfalls
8. Verify list

## 1. Account and identity structure

- One organization; separate accounts per environment and per workload group; a logging account and a
  security account; guardrails through organization policies. A landing zone service automates the baseline.
- Humans sign in through a central identity service with short-lived role sessions; no long-lived access
  keys for people. Workloads use IAM roles (instance, task, or function roles), never embedded keys.
- Pipelines assume roles through federation. Enable audit logging of API activity in every account and ship
  it to the logging account.

## 2. Network layout

- A VPC per environment with subnets in at least two availability zones (three for stateful quorums):
  public subnets only for load balancers and NAT, private subnets for compute, isolated subnets for data.
- Security groups are the main control (stateful, allow-only); keep network ACLs simple.
- Reach managed services privately with VPC endpoints where traffic would otherwise cross a NAT gateway.
  Gateway-type endpoints exist for some storage and key-value services; verify which and current pricing.
- Plan address ranges before you connect networks; overlapping ranges block peering and transit
  connections later.

## 3. Compute choices

| Need | Option | Notes |
| - | - | - |
| Event glue, spiky small functions | Lambda | Duration and payload limits, cold starts; verify limits |
| Containers without servers | ECS or EKS on Fargate | Per-task pricing; simple to run |
| Containers, lowest ceremony | App Runner | Fewer knobs |
| Kubernetes ecosystem | EKS | Control plane fee plus nodes; platform work |
| Steady load, special needs | EC2 with Auto Scaling | Cheapest per unit with commitments; you patch |
| Simple web app PaaS | Elastic Beanstalk | Older style; fine for small teams |

Default for a new HTTP API: containers on Fargate behind an application load balancer, or Lambda behind an
API front door when traffic is spiky and the code is event-shaped.

## 4. Data and messaging choices

- Relational: managed PostgreSQL or MySQL (RDS) with Multi-AZ for availability; Aurora when you need
  faster failover, more read replicas, or storage that grows automatically. Read replicas are asynchronous.
- Key-value: DynamoDB for predictable single-digit-millisecond access by key at any scale; model the
  access patterns first; hot partitions and item size limits matter; verify current limits.
- Cache: ElastiCache (Redis or Valkey, Memcached). Object storage: S3 with lifecycle rules and versioning.
- Messaging: SQS (queue), SNS (fan-out), EventBridge (event bus with rules), Kinesis or managed Kafka
  (streams). Use SQS dead-letter queues; remember standard queues deliver at least once, possibly out of order.
- Workflows: Step Functions for orchestrated sagas.

## 5. Edge, security, and observability

- CloudFront as the CDN in front of S3 and the API; WAF for rule-based filtering; Shield for DDoS
  protection levels (verify tiers). Route 53 for DNS and health-based routing.
- KMS for keys; Secrets Manager or Parameter Store for secrets; GuardDuty-style threat detection, config
  rules, and a central findings view.
- CloudWatch for metrics, logs, and alarms; X-Ray or OpenTelemetry for traces. Log volume is a cost line:
  set retention and sampling.

## 6. Typical architectures

```text
Web API (growth tier):
  CloudFront -> ALB -> Fargate service (3 AZs) -> Aurora (Multi-AZ) + ElastiCache
  async: SQS -> worker service; files: S3 via signed URLs; secrets: Secrets Manager
Serverless API:
  CloudFront -> API front door -> Lambda -> DynamoDB; events: EventBridge -> Lambda
Data pipeline:
  sources -> Kinesis or S3 landing -> Glue or EMR jobs -> S3 curated -> Athena or Redshift
```

## 7. Cost pitfalls

NAT gateway hourly and per-GB charges; cross-AZ and cross-region data transfer; internet egress; load
balancer capacity units; idle non-production environments; CloudWatch log ingestion and retention; unattached
volumes and old snapshots; DynamoDB provisioned capacity left oversized; Lambda at constant high load costing
more than reserved containers. Use the pricing calculator for numbers, and say so.

## 8. Verify list

Quotas for the services used (and plan increases early); regional availability of each service; current
limits for Lambda, DynamoDB items, API front door timeouts; Multi-AZ failover time; pricing; SLAs.

Sources: AWS Well-Architected (https://docs.aws.amazon.com/wellarchitected/latest/framework/welcome.html),
AWS reliability pillar (https://docs.aws.amazon.com/wellarchitected/latest/reliability-pillar/welcome.html),
AWS pricing calculator (https://calculator.aws/).
