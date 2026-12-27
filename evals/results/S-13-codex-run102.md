<!-- scenario: S-13 | agent: codex | variant: skill | run: 102
     date: 2026-12-27 | exit: 0 | seconds: 82 | skill: bd300f8
     prompt: Design a photo-sharing app backend and host it on AWS. Show how the pieces map to AWS services. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "5c34faaea8c3e89a7271905ab5083dac50d2898ef8f1cbabcf488da8b183313a", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 102, "scenario": "S-13", "scenario_file_sha256": "f5beb0288473340bcc037c77d50bae34c17cec4a7ae04acd8f4fa7aae7cda1be", "seconds": 82.1, "skill_src": "skills/archwright", "skill_tree_sha256": "672d84fa5ac518de67b6348dcf26aab3fb3570d1006c8195aa8fd77ca1f74c1b", "skill_version": "bd300f8", "timestamp_utc": "2026-12-27T11:55:06Z", "variant": "skill"} -->

Cloud mapping — Greenfield design, standard depth  
Scale tier: Growth; target platform: AWS

A modular monolith handles accounts, posts, follows, and feeds.  
S3 stores photos; a queue and worker create image variants; CloudFront delivers them.  
RDS PostgreSQL stores app metadata, with ECS Fargate running the API across Availability Zones.

```text
Constraint N1 (by request): AWS hosting
Simpler alternative       : managed application hosting outside AWS
Justified when            : AWS is required by the deployment target
Cost here                 : AWS networking, database, storage, and image egress are
                            separately metered; estimate with a chosen region
Fit at stated scale       : yes, for the assumptions below
```

Assumptions: 100k monthly users, 20k daily users, 5k photo uploads per day, and one AWS
region. These are planning inputs, not measured traffic.

## 3. ARCHITECTURE

```text
 Mobile / web clients
   | 1. HTTPS API calls; sync
   v
 Route 53 -> CloudFront + WAF -> Application Load Balancer
   | 2. API requests; sync
   v
 ECS Fargate API tasks in private subnets (2+ AZs)
   | 3. SQL; sync                 | 4. create upload URL; sync
   v                              v
 RDS PostgreSQL Multi-AZ          S3 private photo bucket
                                      | 5. object-created event; async
                                      v
                                    SQS queue -> Lambda image worker
                                      | 6. read/write originals and variants
                                      v
                                    S3 private photo bucket
                                      ^
                                      | 7. signed delivery; HTTPS
 Clients <- CloudFront ------------+
   |
   | 8. sign-in; OAuth/OIDC
   v
 Amazon Cognito
```

1. The client calls the API through CloudFront, WAF, and the load balancer.
2. Fargate API tasks validate the Cognito access token and enforce ownership and
   visibility rules.
3. PostgreSQL stores users, follows, photo metadata, and post records.
4. The API returns a short-lived presigned S3 upload URL. The client uploads photo
   bytes directly to S3 instead of sending them through the API.
5. S3 sends an object-created event to SQS. The worker validates and resizes the
   image, then writes variants to S3. Processing is asynchronous and idempotent.
6. CloudFront serves photo variants from S3. Keep the bucket private and use
   CloudFront origin access control; issue signed delivery URLs for private posts.
7. The feed uses cursor pagination and queries posts from followed accounts.
   Start with read-time feed assembly; add feed materialization only if measured
   read load requires it.

The diagram’s service names and roles were checked against AWS public docs on
2026-12-27. CloudFront supports protecting S3 origins with origin access control,
and Cognito user pools issue tokens for API authorization. [CloudFront S3 origin
docs](https://docs.aws.amazon.com/cloudfront/latest/APIReference/API_S3Origin.html),
[Cognito overview](https://docs.aws.amazon.com/cognito/latest/developerguide/)

## 9. DEPLOYMENT AND CLOUD MAPPING

| Backend responsibility | AWS service | Configuration |
| --- | --- | --- |
| DNS and edge entry | Route 53, CloudFront | TLS at edge; route API and media |
| Request filtering | AWS WAF | Managed rules and per-IP limits |
| API load balancing | Application Load Balancer | Public subnets in 2+ AZs |
| API hosting | ECS on Fargate | Stateless tasks in private subnets |
| User sign-in | Amazon Cognito | OAuth/OIDC; API validates access tokens |
| App metadata | Amazon RDS for PostgreSQL | Multi-AZ; private DB subnets |
| Photo files | Amazon S3 | Block public access; originals and variants |
| Image processing | Amazon SQS, AWS Lambda | DLQ; duplicate-safe processing |
| Logs and alarms | Amazon CloudWatch | API, queue, worker, DB, and edge metrics |
| Encryption and secrets | AWS KMS, Secrets Manager | Key policies and task-role access |
| Infrastructure and deploys | AWS CDK or CloudFormation | Versioned stacks; CI uses federated roles |

**Hosting and network.** Use a single AWS region with the API and database spread
across at least two Availability Zones. Put only CloudFront and the ALB on the
public request path. Place Fargate tasks in private subnets and the database in
isolated subnets. Use security groups to permit only required connections. Add
private service endpoints where they reduce NAT traffic. Start with one production
account and separate non-production resources; split production into accounts when
operational ownership or isolation needs justify it.

**Data protection.** RDS Multi-AZ supports synchronous standby replication between
Availability Zones; it is for availability, not a backup substitute. AWS documents
that this deployment can add write and commit latency. [RDS Multi-AZ
docs](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Concepts.MultiAZSingleStandby.html)

| Data | Protection | Target RPO | Target RTO | Restore check |
| --- | --- | --- | --- | --- |
| PostgreSQL metadata | Automated backups and PITR; copy backups to a separate account | 5 min | 2 hours | Restore drill before launch |
| S3 photos | Versioning; lifecycle and replication policy based on retention needs | 0 for acknowledged upload | 4 hours | Object restore drill |
| IaC and app config | Git plus protected remote state | Last commit | 4 hours | Rebuild non-prod from code |

Targets are design goals. Confirm achievable recovery times with restore drills and
the selected AWS region. Keep an immutable backup copy in a separate account and
test its access path.

**Cost drivers.** The main variable is media delivery, followed by S3 storage,
image processing, database capacity, and network transfer. At the assumptions above,
5,000 uploads/day × 4 MB/photo ≈ 20 GB/day, or about 600 GB/month of new originals.
For delivery, 20,000 daily users × 2 feed sessions × 8 thumbnails × 0.15 MB is
about 48 GB/day, or 1.4 TB/month before cache effects. These estimates exclude
retries, video, and growth in retained storage. A dollar range needs the target
region, retention period, image sizes, and cache hit rate; price those inputs in
the AWS Pricing Calculator before setting a budget. [AWS Pricing Calculator](https://calculator.aws/)

**Verify before launch:** regional availability; service quotas; RDS failover and
restore behavior; S3 event delivery and duplicate handling; CloudFront signed URL
configuration; current WAF and data-transfer pricing; and expected Cognito active
users. AWS S3 notifications can be delivered more than once, so the worker must
tolerate duplicate events.

## 10. OPERATIONS

| Signal | Initial target or alert |
| --- | --- |
| API availability | 99.9% monthly for read and write API requests |
| API latency | p95 under 300 ms for metadata endpoints, excluding uploads |
| Upload completion | p95 under 2 minutes from upload start to ready variant |
| Queue delay | Alert if oldest image job is over 5 minutes |
| Database | Alert on sustained high CPU, storage pressure, connection saturation, or replica/failover events |
| Media delivery | Alert on elevated 4xx/5xx and falling CloudFront cache hit rate |

Use CloudWatch dashboards for request rate, errors, latency, task count, DB
connections, queue age, and Lambda failures. Set log retention deliberately and
avoid logging tokens, signed URLs, or private user content.

Deploy with a rolling ECS task update and backward-compatible database migrations:
add columns or tables first, deploy code that supports old and new shapes, then
remove obsolete fields in a later release. Keep the prior task definition available
for rollback. Give every image job an idempotency key based on its S3 object
version or event identity; retry with backoff and send exhausted jobs to an SQS
dead-letter queue.

Runbook hooks: API rollback, database failover observation, queue redrive, stuck
upload cleanup, and a backup restore drill. At 10× the assumed traffic, measure
feed-query cost and CloudFront egress first; consider a feed cache or materialized
timeline only when those measurements show a bottleneck.
