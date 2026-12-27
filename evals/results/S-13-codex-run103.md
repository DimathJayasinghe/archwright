<!-- scenario: S-13 | agent: codex | variant: skill | run: 103
     date: 2026-12-27 | exit: 0 | seconds: 130 | skill: bd300f8
     prompt: Design a photo-sharing app backend and host it on AWS. Show how the pieces map to AWS services. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "5c34faaea8c3e89a7271905ab5083dac50d2898ef8f1cbabcf488da8b183313a", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 103, "scenario": "S-13", "scenario_file_sha256": "f5beb0288473340bcc037c77d50bae34c17cec4a7ae04acd8f4fa7aae7cda1be", "seconds": 130.4, "skill_src": "skills/archwright", "skill_tree_sha256": "672d84fa5ac518de67b6348dcf26aab3fb3570d1006c8195aa8fd77ca1f74c1b", "skill_version": "bd300f8", "timestamp_utc": "2026-12-27T11:57:17Z", "variant": "skill"} -->

**Cloud mapping — standard depth — growth tier — AWS**

Three-line summary: Keep the API as a stateless modular monolith; put photos in S3 and metadata in PostgreSQL.  
Use a queue and workers for upload validation and thumbnail generation, so image work does not block API requests.  
Run in one AWS region across multiple Availability Zones; use CloudFront to deliver media near users.

Follows: C4 container view, presigned URL uploads, queue-based load leveling, least-privilege IAM, and SLOs.

## 3. ARCHITECTURE

**Assumptions:** 100,000 daily active users; about 50 API operations per user per day; three-times peak traffic; one photo upload per five users per day, averaging 4 MB. One primary region and no strict multi-region recovery requirement.

```text
[Mobile / Web]
   | 1. HTTPS API and media requests
   v
[Route 53] -> [CloudFront + AWS WAF]
                     | 2. /api requests
                     v
              [Application Load Balancer]
                     | 3. HTTPS, synchronous
                     v
              [ECS Fargate API]
                |          |            \
                | 4. SQL  | 5. sign URL \ 6. enqueue async
                v          v              v
        [RDS PostgreSQL] [S3 private]    [SQS + DLQ]
                            ^                |
                            | 7. upload      | 8. async work
                            |                v
                       [Client]       [Fargate workers]
                                          |          |
                                    9. read/write   10. update
                                          v          v
                                         [S3]  [RDS PostgreSQL]

Media reads: Client -> CloudFront -> private S3 origin
Identity: Mobile / Web -> Amazon Cognito -> short-lived tokens
Operations: ECS, ALB, RDS, SQS, S3 -> CloudWatch metrics and logs
```

**Communication map:** API calls to PostgreSQL and AWS services are synchronous with deadlines. Photo bytes travel directly between client and S3 using short-lived presigned URLs. S3 upload events enter SQS; workers process them asynchronously and can safely receive duplicate messages.

At the assumed usage, API traffic is `100,000 × 50 / 86,400 = about 58 requests/s` average and about `174 requests/s` at a 3× peak. Upload volume is `100,000 / 5 × 4 MB = about 80 GB/day`, or about 29 TB/year before thumbnails and retention. These figures make direct-to-S3 uploads and CDN delivery important; API servers should not proxy image bytes.

## 9. DEPLOYMENT AND CLOUD MAPPING

| Backend piece | AWS service | Role |
|---|---|---|
| DNS | Route 53 | App and API hostnames |
| Edge delivery and filtering | CloudFront, AWS WAF | Cache public media; apply edge rules and rate controls |
| API routing | Application Load Balancer | Route HTTPS requests to healthy API tasks |
| API and image workers | ECS on Fargate | Stateless containers; separate API and worker task scaling |
| User sign-in | Amazon Cognito | Managed user identity; API verifies token issuer and audience |
| Photo and thumbnail storage | Amazon S3 | Private buckets, separate quarantine and processed prefixes |
| Photo processing backlog | Amazon SQS and dead-letter queue | Buffer uploads and isolate repeatedly failing work |
| App metadata | Amazon RDS for PostgreSQL, Multi-AZ | Users, follows, posts, comments, and processing status |
| Encryption keys | AWS KMS | Managed keys for data at rest |
| Secrets | AWS Secrets Manager | Database credentials and other runtime secrets |
| Telemetry | Amazon CloudWatch | Logs, metrics, alarms; add OpenTelemetry instrumentation |
| Infrastructure delivery | AWS CDK or CloudFormation | Versioned infrastructure and repeatable environments |

**Network and identity:** Use separate AWS accounts for production and non-production under an organization. Put Fargate tasks and the database in private subnets across at least two Availability Zones; expose only the load balancer. Restrict database ingress to the API and worker security groups. Give each task a narrowly scoped IAM role, and use federated short-lived roles in the deployment pipeline instead of stored AWS keys. Use private service endpoints where their cost is justified; include NAT and cross-zone traffic in estimates.

**Data protection:** Block public S3 access. The API authorizes access before issuing a short-lived download URL or cookie for private media. Keep originals and derived images under opaque object keys. Enable database point-in-time recovery and S3 versioning where recovery needs justify the storage cost. A starting target is RPO 24 hours and RTO 8 hours for a regional disaster, using backup restore; verify those targets with a restore drill. Set lifecycle rules for abandoned uploads, old versions, and media retention.

**Cost drivers:** Media egress through CloudFront, stored originals and thumbnails, database capacity and backups, Fargate task-hours, load balancer usage, NAT traffic, and log ingestion. The assumed upload rate alone adds about 29 TB/year of originals, before retention and renditions; views can make delivery traffic much larger. Use the AWS Pricing Calculator with the target region, average image size, views per image, cache hit rate, retention, and availability settings before committing to a monthly budget. AWS pricing varies by region and configuration; Fargate is billed by allocated resources and runtime, while CloudFront charges depend on delivery usage and plan. [Fargate pricing](https://aws.amazon.com/fargate/pricing/), [CloudFront pricing](https://aws.amazon.com/cloudfront/pricing/), [AWS Pricing Calculator](https://calculator.aws/).

**Verify before launch:** Regional availability and quotas for each selected service; RDS failover behavior; S3 and CloudFront access-control configuration; upload size limits and malware/content scanning needs; CloudFront/WAF pricing fit; and recovery time from a tested database and media restore. AWS recommends choosing multi-Region only when multi-AZ does not meet the workload’s business requirements. [AWS Well-Architected reliability guidance](https://docs.aws.amazon.com/wellarchitected/2025-02-25/framework/rel_fault_isolation_multiaz_region_system.html).

## 10. OPERATIONS

- **Targets:** Start with 99.9% monthly availability for API requests, p95 API latency under 300 ms excluding media transfer, and upload processing visible as `ready` or `failed` within five minutes. Treat these as product targets to confirm.
- **Alerts:** Page on sustained API 5xx or latency SLO breaches, database connection exhaustion or failover, and a growing oldest-message age in SQS. Alert on DLQ growth, upload failures, storage growth, and unexpected egress as operational and cost signals.
- **Overload behavior:** Apply per-user and per-IP token-bucket limits at the edge and enforce object-level authorization in the API. Reject new work with `429` and a retry hint when overloaded; cap worker concurrency so the database remains healthy.
- **Deployments:** Use rolling ECS deployments with health checks and rollback on failed health or error-rate alarms. Apply expand-and-contract database migrations. Keep API and worker message schemas backward-compatible during rollout.
- **Runbook hooks:** Document database failover, SQS redrive, stuck-upload cleanup, credential rotation, media takedown, and restore procedures. Exercise task termination, database failover, and a backup restore before launch.
- **First scale trigger:** If feed reads or PostgreSQL CPU become the bottleneck, measure query plans and hot feed patterns first. Add a read replica or a purpose-built feed projection only when those measurements show the primary cannot meet the latency target.
