Mode: Production plan
Depth: standard
Scale tier: growth; about 200 clinics, about 4,000 images/day, about 30 MB/image
Platform: Django modular monolith; neutral design; primary mapping to AWS; Azure/GCP equivalents shown

SUMMARY
- Clinic uploads go straight to private object storage with short-lived presigned URLs; Django stores
  metadata and orchestrates a modular monolith plus async workers for validation and previews.
- Production is one region, three zones, managed PostgreSQL, versioned encrypted object storage, a
  managed queue, private networking, least-privilege workload identity, and immutable off-account
  backups; no microservices and no self-run Kubernetes for a three-person team (N7, A7, A8).
- Launch is phased: compliance and foundations, staging with synthetic data, private production,
  small-clinic pilot, gradual general availability, then hardening with restore and failover drills.

Follows: C4 container view, ADR-style decision blocks, Twelve-Factor stateless processes, OWASP ASVS
and STRIDE, OAuth 2.0/OpenID Connect, REST over HTTP with RFC 9457 errors, idempotent consumers,
transactional outbox, queue-based load leveling, valet key presigned URLs, SLOs, 3-2-1 backups,
expand-and-contract migrations, infrastructure as code, managed services before self-run operations.

## 1. PRODUCTION REQUIREMENTS

```text
 ID  Type   Requirement                                         Target or measure
 F1  func   clinic user uploads X-ray image for a patient       async accept; original preserved
 F2  func   original durable before upload reported complete    no loss after 201/200 response
 F3  func   share image with outside radiologist                scoped read-only access; revocable
 F4  func   radiologist writes and returns report               versioned report; clinic notified
 F5  func   tenant isolation per clinic                         no cross-clinic reads; negative
 tests
 F6  func   audit who accessed/changed PHI                      append-only audit; no PHI in logs
 F7  func   admin can revoke share, user, clinic                effective within 60 s
 N1  avail  web/API/sharing available                           99.9%/month target; verify SLA
 N2  durab  original images and reports not lost                RPO/RTO table below; 3-2-1 backups
 N3  secur  encryption, MFA, least privilege, no public bucket  OWASP ASVS; STRIDE; verify BAA/DPA
 N4  legal  privacy, retention, deletion, residency             unknown regime; strictest default
 N5  perf   non-upload API p95 < 300 ms; p99 < 1 s              measured at load balancer; verify
 N5  perf   upload start p95 < 2 s; image ready p95 < 5 min     processing async; large files
 multipart
 N5  perf   original image delivery p95 < 1 s app-side          excluding clinic network; verify
 N6  recov  bad deploy/data/account can be restored             restore drill before launch (gate)
 N7  team   three developers; no full-time SRE; small on-call   managed services; runbooks; bus
 factor
 N8  cost   no budget given; order-of-magnitude volume shown    provider calculator; budget alerts
```

Constraints and assumptions:

```text
 C1  existing Django app; exact code not inspected in this session
 C2  patient X-ray images are sensitive health data / PHI; no diagnostic AI in scope
 C3  clinics and outside radiologists are separate trust domains; radiologists are not employees
 C4  jurisdiction unknown; clinics may need US HIPAA, EU GDPR, or other regimes; verify before
 launch
 A1  ~200 clinics in year 1; ~4,000 images/day total across all clinics
 A2  ~30 MB per image; average upload ~120 GB/day; peak factor ~3x average plus per-clinic bursts
 A3  one image = one uploaded original; derived previews/thumbnails are rebuildable caches
 A4  images may be web-safe JPEG/PNG or DICOM; preserve original; add DICOMweb if radiologists need
 it
 A5  no real-time collaborative editing; report workflow is async; clinic sees final signed report
 A6  no migration window specified; design for staging first, then maintenance or replication
 cutover
 A7  no cloud named; recommended primary AWS for managed compliance options; verify BAA/attestations
 A8  no platform-team headcount; avoid managed Kubernetes unless a measured trigger appears
 A9  no current provider pricing available; no dollar estimate stated as fact; verify pricing
 calculator
 A10 retention period unknown; choose policy with clinic/legal owner; backups expire on schedule
```

Non-goals: not a full PACS/RIS replacement; not an EMR; no AI diagnosis; no real-time image streaming;
no multi-region active-active in v1; no self-built identity provider; no raw PHI in staging or logs;
no public buckets; no storing images in PostgreSQL rows; no promise of specific legal certification.

Security and data model minimum:

```text
 Data class       Store                         Notes
 Patient PHI      PostgreSQL + S3 originals     minimize identifiers; encrypt; audit; retention
 Clinic PHI       PostgreSQL                    tenant_id everywhere; row-level security tested
 Image originals  private S3 + KMS              source of truth; versioned; never recompress
 original
 Derived previews private S3 + KMS              rebuildable; strip metadata; no caching PHI in CDN
 Reports          PostgreSQL + optional S3      versioned; signed/attested by radiologist; immutable
 Audit logs       append-only store + CloudTrail no PHI in log lines; protect from admin edit
 Secrets/keys     secrets manager + KMS         no secrets in repo/images/logs; rotate; key backup
 Config/IaC       version control               remote + locked state; no production console changes
```

## 2. HOSTING MODEL AND HOW IT RUNS THIS APP

Chosen model: serverless containers for a modular monolith Django app; not microservices; not self-run
Kubernetes; not serverless functions for the web tier. Reasons: N7 (three people), N1, N2, N3, N5, and
A1; image bytes bypass the app; workload is modest for web but storage/security are the real drivers.

```text
 Model                 Serverless containers
 How request served    managed load balancer routes HTTPS to stateless Django containers in private
                       subnets; one container serves any request; no local disk or session state
 How it scales         container count scales on CPU/memory/requests; separate worker pool scales on
                       queue age; web and workers share code but not load
 How deploy happens    CI builds one image; rolling/canary revision shifts traffic; readiness
 probes;
                       old revision drains; schema expand then contract
 Instance/zone dies    container replaced; ALB removes unhealthy target; traffic in other zones;
                       no in-memory state lost; in-flight requests may retry idempotently
 Watch out for         cold starts mitigated by min capacity; request timeouts; DB connection
 pooling;
                       worker retries; no long-lived local files; verify platform limits
```

What the team still owns even on managed services: application correctness; Django security updates;
schema migrations; authorization; tenant filters; secrets; backups actually restored; capacity and
quotas; cost; monitoring and alerts; incident response; data deletion and privacy; dependency patches;
disaster recovery; on-call runbooks. "Managed" is not "someone else is on call".

Hosting comparison summary:

```text
 Model                 Fit here                         Operations   Why not chosen
 PaaS / App Runner     simple Django hosting            low          compliance verify
 Serverless containers CHOSEN: ECS Fargate/Cloud Run    low-medium   small fleet; private VPC
 Managed Kubernetes    portable; many services          medium-high  no trigger N7
 VMs                   full control; steady load        medium-high  patching/scaling/DR
 Self-run Kubernetes   control; platform team           high         no platform team
 Serverless functions  event glue; spiky short tasks    low          images; cold; DB conns
 BaaS                  prototypes; standard CRUD        low          PHI; custom workflow
 On-premises           residency; hardware control      high         no need; capital + staff
```

Exit path: standard Django + PostgreSQL + S3-compatible object storage; export Postgres SQL dumps;
copy originals; versioned infrastructure; OIDC; OpenTelemetry; SQS-like queue can be replaced; no
single-vendor data format for source-of-truth images. Provider compliance and service names verify.

## 3. SERVICE SELECTION

Must-pass gates (drop candidate if fails, regardless of score): available in chosen region; data
residency; required compliance attestation / BAA / DPA verify; hard consistency/size/retention;
team can operate at needed level; standard export/exit path; no secrets in code; PHI not public.
Scores 1-5 for this workload. Weights sum to 10: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1.
Total out of 50. 40-50 strong fit; 30-39 acceptable; <30 poor. All prices/limits/SLAs verify.

Role: compute   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1

```text
 Candidate                Fit Ops Rel Cost Lock Team Total Rating
 ECS Fargate + ALB          4   4   4    3    3    3   37.0 acceptable; CHOSEN
 Managed Kubernetes EKS     5   2   5    2    4    2   36.0 acceptable; no trigger N7
 EC2 Auto Scaling + ALB     4   2   4    4    4    3   35.0 acceptable; more ops
```

Top: ECS Fargate + ALB = 4x3 + 4x2 + 4x2 + 3x1.5 + 3x0.5 + 3x1 = 37.0.
Stops fitting when: steady high load makes per-resource pricing lose to reserved capacity; a platform
team needs Kubernetes; special networking/hardware/residency requirement; verify provider limits.

Role: relational database   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1

```text
 Candidate                    Fit Ops Rel Cost Lock Team Total Rating
 RDS PostgreSQL Multi-AZ        5   4   5    3    4    4   43.5 strong fit; CHOSEN
 Aurora PostgreSQL              5   4   5    2    3    3   40.5 strong fit; more cost/lock-in
 Self-run PostgreSQL on EC2     5   1   3    4    5    3   34.5 acceptable; ops burden too high
```

Top: RDS PostgreSQL Multi-AZ = 5x3 + 4x2 + 5x2 + 3x1.5 + 4x0.5 + 4x1 = 43.5.
Stops fitting when: write volume exceeds one primary; need multi-region write/HA; compliance requires
different region/database; verify instance limits, failover time, PITR, and provider SLA.

Role: object storage   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1

```text
 Candidate               Fit Ops Rel Cost Lock Team Total Rating
 S3 + KMS + versioning     5   5   5    4    3    4   46.5 strong fit; CHOSEN
 Azure Blob Storage        4   5   5    4    3    2   41.5 strong fit; different cloud
 Self-run MinIO            4   1   3    4    5    3   31.5 acceptable; ops burden too high
```

Top: S3 + KMS + versioning = 5x3 + 5x2 + 5x2 + 4x1.5 + 3x0.5 + 4x1 = 46.5.
Stops fitting when: hard data-residency/compliance requirement not met; egress dominates; need
on-prem/strict locality; verify object size, request, version, and replication limits.

Role: queue   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1

```text
 Candidate           Fit Ops Rel Cost Lock Team Total Rating
 SQS + SNS             4   5   5    5    2    3   43.5 strong fit; CHOSEN
 Self-run RabbitMQ     4   1   3    4    5    3   31.5 acceptable; ops burden too high
 Managed Kafka MSK     3   3   5    2    3    2   31.5 acceptable; overkill at 4k/day
```

Top: SQS + SNS = 4x3 + 5x2 + 5x2 + 5x1.5 + 2x0.5 + 3x1 = 43.5.
Stops fitting when: ordered per-entity streams + replay + high throughput needed; simple queue no longer
fits; use ordered FIFO per study if needed before Kafka; verify retention and redrive limits.

Role: cache   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1

```text
 Candidate               Fit Ops Rel Cost Lock Team Total Rating
 No cache + PostgreSQL     3   5   4    5    5    5   42.0 strong fit; CHOSEN v1
 ElastiCache Redis         4   4   4    3    3    3   37.0 acceptable; add on measurement
 Self-run Redis            4   1   3    4    5    3   31.5 acceptable; ops burden too high
```

Top: No cache + PostgreSQL = 3x3 + 5x2 + 4x2 + 5x1.5 + 5x0.5 + 5x1 = 42.0.
V1 cache policy: no shared cache; DB sessions or signed cookies; DB-backed throttles; local memory
only for non-critical non-PHI; add ElastiCache if hit rate/session/rate-limit load is measured.
Stops fitting when: measured DB reads/session latency exceed targets; then use cache-aside with TTL,
no PHI in keys, per-tenant keys, stampede protection, and rebuild from DB; verify limits.

Role: CDN / edge delivery   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1

```text
 Candidate             Fit Ops Rel Cost Lock Team Total Rating
 CloudFront + WAF        4   5   5    4    3    3   42.5 strong fit; CHOSEN
 Signed S3 URLs direct   3   5   4    5    4    4   40.5 strong fit; simpler; no CDN cache
 Self-run nginx/CDN      3   1   3    4    5    3   28.5 poor fit; ops burden too high
```

Top: CloudFront + WAF = 4x3 + 5x2 + 5x2 + 4x1.5 + 3x0.5 + 3x1 = 42.5.
PHI rule: never cache PHI; private origin; signed URLs/cookies; `Cache-Control: private, no-store`;
no PHI in query strings/logs; `no-store` for personal responses. Direct signed S3 is acceptable if
edge features not needed. Stops fitting when: egress/latency/security needs exceed; verify limits.

Identity; secrets; backup; monitoring roles (same gates/scoring; no invented services):

```text
 Role             Chosen                         Simpler alternative       Stops fitting when
 Identity         managed OIDC/OAuth2+MFA        Django auth + MFA app     need existing IdP/SSO
                  Cognito/Entra/Identity Platform                          scale/verify compliance
 Secrets/keys     Secrets Manager + KMS          self-run Vault            need air-gap/on-prem;
                                                                         key backup required
 Backup/vault     managed backup + S3 Object Lock self-run backup scripts  need immutability/DR;
                  separate account                                         restore drill required
 Monitoring       CloudWatch + OpenTelemetry +   self-run Prometheus/      log/metric cost; need
                  Sentry (if PHI-safe config)    Grafana/Loki/Tempo        stricter data controls
 Container reg    ECR                            self-run registry         offline/air-gap
 CI/CD            GitHub Actions + OIDC          self-run GitLab/Jenkins   policy/supply-chain needs
```

Compact three-cloud mapping (verify current names/limits/compliance; no direct equivalent known if not):

```text
 Capability          AWS                    Azure                         Google Cloud
 Serverless cont.    ECS Fargate/App Runner Container Apps               Cloud Run
 Web PaaS            App Runner/Beanstalk   App Service                   App Engine/Cloud Run
 Managed Kubernetes  EKS                    AKS                           GKE
 Relational DB       RDS PostgreSQL/Aurora  Azure DB for PostgreSQL      Cloud SQL/AlloyDB
 Object storage      S3                     Blob Storage                  Cloud Storage
 Queue               SQS/SNS                Service Bus/Queue Storage     Cloud Tasks/Pub/Sub
 Pub/sub             SNS/EventBridge        Service Bus/Event Grid        Pub/Sub/Eventarc
 Streaming           Kinesis/MSK            Event Hubs                    Pub/Sub/Kafka
 Cache               ElastiCache Redis      Azure Cache for Redis         Memorystore Redis
 CDN                 CloudFront             Front Door/Azure CDN          Cloud CDN
 DNS                 Route 53               Azure DNS                     Cloud DNS
 Edge WAF/DDoS       WAF/Shield             WAF/DDoS Protection           Cloud Armor
 Identity            Cognito/IAM            Entra ID/Entra External ID    Cloud IAM
 Secrets/keys        Secrets Manager/KMS    Key Vault                     Secret Manager/Cloud KMS
 Backup              AWS Backup             Azure Backup                  Backup and DR
 Immutable object    S3 Object Lock         immutable blob storage        object lock; verify
 Private endpoints   PrivateLink/VPC endpts Private Link                  Private Service Connect
 Monitoring          CloudWatch/X-Ray       Azure Monitor/App Insights    Cloud Logging/Trace
 IaC                 CDK/CloudFormation     Bicep                         Infra Manager; Terraform
 CI/CD               CodePipeline/Build     Azure DevOps/GitHub Actions   Cloud Build/Deploy; GitHub
 Medical imaging     AWS HealthImaging; verify Azure Health Data; verify  Cloud Healthcare API
```

Primary recommendation: AWS mapping unless a clinic's jurisdiction, contract, existing IdP, or
platform policy forces Azure/GCP/on-prem; verify BAA/DPA and service availability in chosen region.
Self-run alternatives: PostgreSQL, MinIO, RabbitMQ, Redis, Keycloak, Vault, nginx, Prometheus/
Grafana, Kubernetes; each adds ops and is not chosen for N7. Multi-cloud is not chosen for resilience;
multi-zone and backup region within one provider are simpler (N1, N2, N7).

## 4. PRODUCTION ARCHITECTURE

Container-level production diagram (C4 container view; arrows labeled sync/async; PHI never public):

```text
 Clinic users ──HTTPS──┐                         Outside radiologists ──HTTPS──┐
                       ▼                                                      ▼
┌──────────────────────────────────────────────────────────────────────────────────────┐
│ Public edge (no PHI cache)                                                           │
│ DNS + WAF + CDN; TLS; rate limit; bot/abuse protection; no public object access      │
└──────────────────────────────────────┬───────────────────────────────────────────────┘
                                       │ HTTPS sync
                                       ▼
┌──────────────────────────────────────────────────────────────────────────────────────┐
│ Private VPC / VNet; one region; 3 zones; private subnets; controlled egress          │
│                                                                                      │
│ ┌────────────────────┐   ┌────────────────────┐   ┌────────────────────┐             │
│ │ Application load   │   │ NAT/private        │   │ VPC endpoints      │             │
│ │ balancer (ALB)     │   │ egress             │   │ for managed svcs   │             │
│ │ 2+ zones; public   │   │ controlled         │   │ private            │             │
│ └─────────┬──────────┘   └────────────────────┘   └────────────────────┘             │
│           │ HTTP sync; TLS                                                           │
│           ▼                                                                          │
│ ┌────────────────────┐        ┌────────────────────┐        ┌────────────────────┐   │
│ │ Django web tier    │        │ Django worker tier │        │ Migration/admin    │   │
│ │ stateless ECS      │        │ stateless ECS      │        │ jobs (not always   │   │
│ │ Fargate, 3 zones   │        │ Fargate, 3 zones   │        │ on; separate role) │   │
│ └───┬─────────┬──────┘        └───┬─────────┬──────┘        └─────────┬──────────┘   │
│     │         │                   │         │                         │              │
│     │ DB      │ S3 presigned      │ SQS/SNS │ S3 read                 │ migrations   │
│     │ sync    │ URL async         │ async   │ sync                    │ expand/cont. │
│     ▼         ▼                   ▼         ▼                         ▼              │
│ ┌────────┐ ┌────────────┐   ┌──────────┐ ┌────────────┐      ┌───────────────────┐   │
│ │ RDS    │ │ Object     │   │ Managed  │ │ Originals/ │      │ Secrets Manager + │   │
│ │ Postgr.│ │ storage S3 │   │ queue    │ │ previews   │      │ KMS; workload ID  │   │
│ │Multi-AZ│ │ + KMS      │   │ SQS/SNS  │ │ + KMS      │      │                   │   │
│ └────────┘ └────────────┘   └──────────┘ └────────────┘      └───────────────────┘   │
└──────────────────────────────────────────────────────────────────────────────────────┘
        │                         │                        │                        │
        ▼                         ▼                        ▼                        ▼
┌──────────────────┐   ┌──────────────────────┐   ┌──────────────────┐   ┌──────────────────┐
│ Observability    │   │ Backup vault         │   │ Audit logs       │   │ External services│
│ CloudWatch +     │   │ separate account;    │   │ append-only;     │   │ OIDC IdP;        │
│ OpenTelemetry +  │   │ cross-region; object │   │ admin-protected; │   │ radiologist      │
│ Sentry optional  │   │ lock/immutable       │   │ no PHI in logs   │   │ workflow         │
└──────────────────┘   └──────────────────────┘   └──────────────────┘   └──────────────────┘
```

Trust boundaries: internet→edge; edge→private app; app→DB/S3/queue; app→identity; app→radiologist
access; production→backup account; deploy pipeline→runtime. Default deny. Object-level authz on every
object. No long-lived cloud keys. No raw PHI in staging. No PHI in URLs/logs. Tenant id in every row
and queue message; row-level security or mandatory data-layer filter; cross-tenant tests.

Simplified upload/share/report communication map:

```text
 Clinic      Web        Worker     DB        S3        Queue     Radiologist
 upload ──▶  create ──▶ validate ──▶ ready   store      notify
 upload ──▶ presigned URL ───────────────────────────▶ original; no app bytes
 direct async upload ───────────────────────────────▶ S3; completion event/callback
 S3 event async ────────────────────────────────────▶ queue; worker processes; idempotent
 share ──▶ authz check ──▶ signed URL (short TTL) ───────────────────▶ read-only view
 report ─────────────────────────────────────────────▶ worker/reviewer; save version; notify clinic
```

Architecture style: modular monolith with ports and adapters. Modules: identity, clinics, patients,
studies/images, sharing, reports, audit, notifications. Separate web and worker processes from same
code; no module reads another module's tables; no microservices; no shared database across services;
transactional outbox for reliable event publication; idempotent consumers; no dual writes.

## 5. EDGE CASES AND FAILURE MODES

Single point of failure pass (SPOF). `Tested` = must pass readiness gate before launch; `accepted`
only with named risk. Redundancy not counted until exercised. `napkin chain` illustration gave
99.861% for six independent 99.99/99.95 serial components; real SLA and correlated failures verify.
Single region is shared risk; see R-region.

```text
 Component       Copies Zones Failover            Tested      SPOF? Fix or accepted risk
 DNS             mgd    global provider           n/a         no    managed; verify
 CDN/WAF         mgd    global provider           n/a         no    managed; origin still private
 ALB             mgd    2+    provider            kill test   no    min targets; health checks
 Django web      2+     3     rolling/canary      kill test   no    no local state; min capacity
 Workers         2+     3     retry/DLQ           kill test   no    rebuild from DB; no data loss
 PostgreSQL      1+1    2     standby promotion   drill       no    RPO<=5m; RTO<=1h target; verify
 S3 originals    mgd    3     versioning/repl.    restore     no    private; KMS; object lock vault
 Queue SQS/SNS   mgd    3     provider            DLQ test    no    rebuild; no in-memory-only work
 No cache v1     n/a    n/a   n/a                 n/a         no    DB source of truth
 Secrets/KMS     mgd    2+    provider            rotate      no    key backup; no key-loss SPOF
 Identity IdP    mgd    provider provider        auth test   no    verify SLA; break-glass admin
 Backup vault    separate acct/2 regions restore restore     no    immutable; separate credentials
 Deploy pipeline 2      provider manual runbook   no          yes   document manual rollback; no PHI
 On-call team    3      people none               game day    yes   accepted N7; runbooks; secondary
 Clinic user     1      person none               n/a         yes   re-upload; no data loss claim
 Radiologist     1      person none               queue holds no    assignments persist; async
 Region          1      -     restore elsewhere   not tested  yes   accepted N1; DR plan; R-region
```

Failure table (component; failure; effect; detect; mitigate). Include slow/wrong-data, not only down.

```text
 #  Component      Failure                 Effect              Detect         Mitigate
 1  DNS/CDN        outage/wrong cache      unreachable         probe; logs    managed; no PHI cache
 2  ALB            unhealthy targets       latency/5xx         health; 5xx    drain; rolling
 3  Django web     slow GC/500/bad deploy  errors/latency      SLI; canary    timeout; rollback
 4  Worker         crash/duplicate/order   preview lag; repeat queue; DLQ     idempotent; redrive
 5  PostgreSQL     down/failover/slow      writes fail; stale  DB; lag        Multi-AZ; pool; PITR
 6  PostgreSQL     bad migration/lost row  data wrong          audit; checks  expand; backup restore
 7  S3             down/slow/wrong object  upload/review stop  S3; app        retry; versioning
 8  S3             delete/overwrite/ransom PHI lost            audit; version Object Lock; separate
 9  Queue          down/slow/DLQ grows     processing lag      age; DLQ       retry; rebuild
 10 KMS/secrets    key/secret unavailable  decrypt/login fail  alerts; rotate key backup; least priv
 11 IdP            down/wrong claims       no login; risk      auth; audit    verify; break-glass
 12 Radiologist    slow/unavailable        report lag          assignment age persist; no block
 13 Deploy pipeline down/bad artifact      no deploy; risk     pipeline       manual rollback
 14 Region         region outage           full stop           probes         DR runbook; R-region
 15 Backup         backup fails/corrupt    no recovery         checks; alert  restore drill
 16 External SaaS  wrong data/slow         partial workflow    status; checks timeout; retry
 17 Tenant user    malicious insider       PHI exposure        audit; anomaly RBAC; revoke
```

Residual risk: single region (R-region accepted for N1 in v1); provider compliance/SLAs not verified
in this session; exact retention/legal obligations unknown; no code repo inspected; no real PHI test;
managed service controls depend on configuration; clinic devices/networks vary; on-call capacity is
three people. These are readiness-gate items, not silent assumptions.

Top edge cases E1-E10 (ranked likelihood x impact; handling and test):

```text
 #   Edge case                                  Handling                         Test
 E1  Clinic retries upload after timeout        idempotency key; pending row;    retry; no duplicate
 E2  Worker crashes after S3 write before DB    pending->complete; orphan clean; no loss
 E3  Duplicate/out-of-order S3 event or SQS     idempotent consumer; redrive    reorder; duplicate;
                                               message                          redrive
 E4  Two writers edit same report               optimistic version; reject      concurrent edit;
                                               stale; history preserved        no lost update
 E5  Radiologist share revoked while viewing    check authz; short TTL; revoke; no cached PHI
                                               no CDN cache; no long URLs; expired URL
 E6  Clinic user guesses another patient/image  object-level authz; tenant id; no IDs
                                               cross-tenant test; audit
 E7  Malicious/wrong file disguised as image    content sniff; size cap; scan; bad extension; bomb;
                                               no execute; validate first     SSRF; oversized test
 E8  Oversized 30 MB+ upload / bad network      multipart; cap; pending clean; resume; retry;
                                               no orphan; async preview       no 201 before durable
 E9  Bad migration or accidental delete PHI     expand; restore point; dry-run; counts; checksums;
                                               second reviewer; backup first  restore drill
 E10 Ransomware/compromised account deletes     immutable vault; Object Lock;  restore; revoke
```

Additional edge cases to test before launch: empty first record; huge clinic/tenant; hot patient;
schema change while old/new code run; backup restores but misses files/derived indexes; restored
backup still has deleted/soft-deleted rows; UTC storage; DST; unicode names; CSV/formula injection in
exports; no PHI in logs; pagination with changing data; keyset pagination; scheduled job overlap;
tenant rate limits; clinic offboarding; radiologist account removal; deletion across backups; DLQ
poison; dependency slow not just down; DNS/cert expiry; connection pool exhaustion; deploy during
peak; one person on-call. No money/cart/inventory cases apply (no payment in scope); clinic billing
out of scope.

### Security and abuse

STRIDE across trust boundaries; OWASP Top 10/ASVS. Authn: OIDC + OAuth2; PKCE; MFA; short sessions;
secure cookies; CSRF; revocation; no scratch auth. Authz: default deny; server-side; object-level;
role + clinic tenant + share relationship; separate admin; least privilege; cross-tenant tests.
Uploads: size cap ~30 MB+margin; content-type by content; no execution; private; no SSRF; malware
scan if required; strip derived metadata; preserve original; pending rows; orphan cleanup; rate limits.
PHI: encrypt TLS everywhere + at rest; KMS; no PHI in logs/URLs; no public; no staging PHI; retention;
deletion; audit; no secrets in code/images/logs; no CDN cache PHI. Supply chain: pin/scan deps;
signed images; minimal base; patch; protected pipeline; no stored keys; admin audit; incident path.
Abuse: per-user/clinic/IP rate limits; 429 + Retry-After; bulkheads; WAF; quotas; anomaly alerts.
Clinic insider: object-level authz; audit; least privilege; tenant isolation; no break-glass without
approval. Radiologist external: read-only share; scoped; expiry; revoke; no download unless intended;
audit. Multi-tenancy: shared tables + tenant_id + RLS or mandatory filter + tests; tenant in cache/queue
if added; per-tenant limits. Residual: compliance not verified; exact retention unknown; no code scan.

## 6. READINESS GATES

Launch only when every gate is yes with evidence, or a named risk owner accepts a written risk.
Evidence references requirement IDs, assumptions, and runbooks. No gate is waived silently.

```text
 Gate             Evidence
 Targets agreed   SLOs; RPO/RTO; peak A1/A2; N targets; team on-call
 Load proven      2x peak; upload 30 MB; 4k/day+burst; DB conns; workers; no PHI
 Failure proven   kill; worker kill; DLQ; DB failover; S3 restore; queue; IdP/KMS; region; rollback
 Data safe        backups; timed restore; PITR; migration copy; counts; checksums; key; orphans;
                  3-2-1; immutable separate account; restore in first month
 Secure           no secrets; least privilege; no public; TLS; KMS; MFA; OIDC; scan; authz tests;
                  STRIDE; WAF; audit; PHI scan; upload validation; rate limits; incident path
 Observable       golden signals; alerts; logs; no PHI; OpenTelemetry; queue; DB; upload; report
 Operable         runbooks; on-call; secondary; rollback; DLQ; manual; rotation; comms; capacity
 Cost bounded     calculator; 120 GB/day+copies; budgets; no orphans; logs caps; egress/NAT; owner
 Legal/privacy    jurisdiction; BAA/DPA; data map; retention; deletion; residency; notice; DPIA;
                  breach; no PHI staging; no legal claim
 Team readiness   3-person on-call; runbooks; training; access review; break-glass; second reviewer;
                  no single point of knowledge
```

## 7. GO-LIVE PLAN

Phased go-live; each phase has exit criterion and rollback. No raw PHI in non-production. No real
PHI until legal/compliance gates pass. No unrelated changes on launch day. Named incident lead.

```text
 Phase                Work                                  Exit                 Rollback
 0 Foundations        accounts; VPC; IAM; OIDC; KMS;        staging; security;   revert infra;
                      secrets; IaC; CI/CD; monitoring;      quotas; no secrets   revoke creds
                      budgets; compliance
 1 Staging            full stack; synthetic PHI; migration  gates; restore;      rebuild; revert
                      rehearsal; security; authz; load     canary; no prod      no schema
 2 Private production prod live; internal; synthetic; smoke SLOs; no PHI;        flag off; rollback
                      DR runbook                           backups; access      revision
 3 Limited launch     few clinics; compare                 SLOs; restore drill  flag off; route old;
                      SLOs; no data migration                                   no destructive
 4 General avail.     open; headroom; on-call                green; no blockers   canary; DNS TTL
 5 Hardening          fixes; tune; cost; runbooks; game     alerts; restore;     revert tuning; no
                      day                                   failover; no PHI     data loss
```

Cutover steps for existing Django app (expand/contract; no raw PHI in staging; verify no PHI leaks):

```text
 1  Inventory: DB schema/data; media files; secrets; object keys; legal/retention; users; clinics;
    radiologist shares; reports; logs; third-party dependencies; no secrets in repo.
 2  Build production foundations; deploy new artifact to staging; run migrations on synthetic copy;
    rehearse restore; verify counts/checksums; verify object storage migration on sample.
 3  Database schema: backward-compatible expand; backfill in small batches; no table-locking
 changes;
    second reviewer; fresh backup/restore point before destructive changes; contract later release.
 4  Data migration: new system seed reference data; or dump/restore in maintenance window if small;
    or replication + short switch if larger; freeze writes; verify row counts/checksums; verify PHI
    handling; migrate originals to S3 with metadata; rebuild derived previews; no public access.
 5  DNS/certs: lower TTL days before; issue/validate certs; automate renewal; alert expiry; keep old
    target alive until old TTLs expire; raise TTL after.
 6  Traffic: shift gradually weighted/canary; compare SLOs; rollback trigger e.g. error rate > X for
    Y min; named owner; no irreversible step before gate; no raw PHI in canary logs.
 7  Rollback: written rehearsed; owner; trigger; revert artifact; DB not rolled back; feature flags;
    restore only from backup for data loss; know steps that cannot be undone; gate them.
 8  After: verify counts; sample PHI retrieval; audit; no orphans; no secrets; no PHI logs; cleanup;
    first restore/failover drills; communicate to clinics; runbooks.
```

## 8. OPERATIONS

SLOs are targets, not provider facts; verify provider SLAs separately. No error budget until measured.

```text
 SLI                         SLO target                              Source
 Web/API availability        99.9%/month non-5xx                     ALB/API metrics
 Web/API latency             p95 <300 ms; p99 <1 s non-upload        load balancer
 Upload accepted             p95 <2 s; failures <1%                  app + S3 events
 Original durable            no loss after success; verify           S3 + DB + restore tests
 Image ready for review      p95 <5 min after durable original       queue age + worker metrics
 Original image app access   p95 <1 s app-side; excluding network    signed URL + CDN metrics
 Sharing correctness         no cross-tenant; no expired share works authz tests + audit
 Report workflow             report saved/returned; no lost version  DB + notifications
 Backup/restore              RPO/RTO met; drills pass                restore drill records
 PHI security                no PHI in logs/public; no cross-tenant  audit + scan + tests
```

Alerts (page on symptoms tied to SLO; ticket slow-burn; no alert fatigue; no PHI in alerts):

```text
 Golden signals rate/errors/duration/saturation; upload success; worker queue age; DLQ depth; DB
 connections/slow queries/replication lag/disk; S3 4xx/5xx; KMS/secret errors; IdP auth errors;
 backup failure; restore drill; cert expiry; DNS; cost burn; WAF abuse; audit anomalies; PHI scan;
 no SPOF untested; on-call reachability; capacity headroom; orphan cleanup; migration locks.
```

Rollout and migration operations: one artifact staging→prod; only config differs; no manual prod;
expand/contract; no destructive migration at peak; restore point; dry-run; second reviewer; canary;
feature flags; rolling revision; rollback rehearsed; no PHI in staging; secret rotation order;
cert renewal; dependency patches; queue redrive; schema version in backup; runbook hooks.
PaaS/container behavior at 3 a.m.: managed LB removes unhealthy; containers replaced; reconnect and
retry idempotently; DB failover moves endpoint; reads may be stale on replicas; no in-memory state;
control-plane recovery not required; verify provider notes; no Kubernetes upgrade burden chosen.

On-call and runbooks for 3 people: named incident lead; secondary; incident comms; freeze unrelated;
escalate; secret rotation; KMS recovery; IdP outage; break-glass; DB failover; PITR restore; S3
version restore; Object Lock vault; DLQ redrive; region DR; backup verification; PHI breach path;
capacity; cost; no single person; document manual deploy; review alerts that fired/should have fired.
Cost note: no dollar price stated; inputs are 120 GB/day raw + versions/replica + backup + egress;
verify current pricing; budget alerts; per-env caps; no idle resources; reserved/committed only after
measured steady load; object lifecycle before cold tier; check retrieval/min-duration fees.

First weeks: watch SLOs; compare real numbers with napkin math; tune autoscaling/limits; run restore
drill; run failover drill within first month; run game day; review incidents; update runbooks; verify
backups; review access; no raw PHI in logs; confirm retention/deletion; measure bottleneck.

### Data protection table (3-2-1; RPO/RTO targets, not provider facts)

```text
 Data class       Store             Backup                 Places                RPO   RTO   Tested
 Patient PHI      PostgreSQL        PITR + automated +    primary, standby,    5 min 1 h   restore
                                    snapshots; vault      vault other acct               drill
 Original images  private S3        versioning + cross-   3 zones + 2 regions 1 h    4 h   sample
                                    region replication +                         restore
                                    Object Lock vault
 Derived previews private S3        rebuildable; optional rebuildable; no       4 h   4 h   rebuild
                                    versioned backup     source-of-truth
 Reports          PostgreSQL + S3   same as DB + object;  DB + S3 + vault      5 min 1 h   restore
                                    versioned history                                      history
 Audit logs       append-only +     provider + immutable  separate; admin      0     1 h   verify no
                  CloudTrail        copy; retention       cannot edit                     deletion
 Secrets/keys     Secrets Mgr + KMS provider replication; 2 regions + key      0     1 h   rotate;
                                    key backup; no loss   backup account                  restore
 Config/IaC       version control   remote + IaC; locked  2 remotes + vault    0     2 h   rebuild
 Schema version   migrations + DB   backed up with DB;    DB + vault           5 min 1 h   restore
                                    versioned
 Queue/cache      rebuildable       not backed up; rebuild rebuild from DB      n/a   n/a   rebuild
```

3-2-1 detail: at least three copies; two storage kinds; one off-site; cloud off-site = separate
account and, for important data, separate region; one immutable copy ransomware-safe; encrypted;
keys survive losing main account; backups restore tested; retain only per policy; deletion propagates
to primary/replicas/caches/logs/backups on schedule; no raw PHI in test. Untested backup is a hope.

Recovery scenarios and drills:

```text
 Scenario                    Recovery                                     Drill
 Instance/container down     replace; no data loss                        kill test
 Zone loss                   traffic + DB standby other zone              zone failover
 Bad migration/accidental    PITR to new instance before event; copy back  dry-run; restore drill
 delete
 Data corrupted by bug       older backup side instance; repair forward    restore + repair script
 Ransomware/compromised      immutable copy separate account               restore; revoke; review
 account
 Region lost                 restore other region; DR runbook             region restore; RTO check
 Bad deploy                  rollback artifact; no schema rollback; flag   canary rollback test
 Backup missing/corrupt      independent alert; restore older             restore drill
```

Storage operational details: original preserved; no recompression source; `Content-Type` validated;
multipart/resumable; short-lived presigned PUT/GET; no public; no PHI in key/URL/logs; metadata in
DB; tenant prefix UUIDs; pending->complete; orphan cleanup; versioning; retention lifecycle; cold
tier after policy; retrieval/min-duration verify; no CDN cache PHI; `no-store`; signed URLs expiry;
revocation; no caching of personal responses. For DICOM, preserve original DICOM + metadata; derive
JPEG/PNG previews; consider DICOMweb; verify radiologist workflow; no metadata leaks. 

### Storage and backup verify list

Verify provider docs before launch; no price/SLA/quota stated as fact. Specifically verify: object
size/request/version/replication limits; S3 Object Lock mode/retention; KMS key rotation/backup; BAA/
DPA; region/residency; S3/SQS/RDS/CloudFront/KMS/IdP availability; RDS PITR/snapshot/failover; DB
connection limits; ECS/Fargate limits; ALB targets; CloudFront signed URL/cookie + no-cache; WAF;
VPC endpoints; NAT/cross-zone cost; backup retention; restore time; deletion across backups; 
container image scanning; GitHub OIDC; provider SLA; provider shared responsibility; no invented
service; no raw PHI in staging; retention legal; no claim of certification without provider + contract.

## 9. DECISIONS

```text
D1  Hosting model
    Context   : N7 three-person team; N1; N2; N3; no trigger for microservices; 30 MB images bypass
    Options   : (a) serverless containers modular monolith  (b) self-run Kubernetes
                (c) serverless functions  (d) VMs/PaaS-only
    Chosen    : (a)
    Because   : N7 and A8; image bytes not through app; workers scale separately; N1; production
                compliance can use managed services; no platform team; no number forces EKS
    Gave up   : less control than VMs/K8s; provider limits; some cold starts; vendor lock-in
    Revisit if: measured steady load makes per-resource pricing lose; platform team; portability;
                special networking/hardware; multi-region need -> consider EKS or reserved capacity
```

```text
D2  Database
    Context   : Django; tenant PHI; 4k image rows/day + reports/audit; N2; N3; N5
    Options   : (a) managed PostgreSQL Multi-AZ  (b) self-run PostgreSQL  (c) distributed SQL
                (d) document store instead of relational
    Chosen    : (a)
    Because   : F4/F5; transactions; row-level security; mature Django; 1.46M images/year + reports
                trivial vs one primary; N2; N7; N5; no huge key-value-only pattern
    Gave up   : not multi-region write in v1; provider cost; managed tuning limits; failover seconds
    Revisit if: writes exceed one primary; multi-region requirement; compliance; verify SLA;
    sharding
```

```text
D3  Original image storage
    Context   : ~120 GB/day raw; 30 MB files; N2; N3; F1/F3; no PHI public; preserve original
    Options   : (a) private versioned encrypted object storage  (b) filesystem  (c) DB BLOBs
                (d) self-run MinIO
    Chosen    : (a)
    Because   : N2; scale; cost shape; multipart; KMS; versioning; 43.8 TB/year raw A1/A2; not app
                disk; not DB rows; N7; S3-compatible exit path
    Gave up   : egress cost; object-eventual consistency carefulness; provider lock-in; no local
    PACS
    Revisit if: hard residency/locality; egress dominates; PACS/DICOMweb required; self-run
    justified
```

```text
D4  Upload pattern
    Context   : 30 MB images; clinic networks; no app bytes; no loss; idempotency; N5
    Options   : (a) presigned URL direct to object storage  (b) Django proxy upload  (c) app temp
    disk
    Chosen    : (a)
    Because   : N5; app not bandwidth bottleneck; multipart/resumable; pending->complete; idempotent
                key; no local disk; reduces web memory; N1
    Gave up   : must handle async completion + orphan cleanup + client retry; no single synchronous
                "app saved original" unless DB marked complete after durable object
    Revisit if: strict sync requirement + small files; need server-side transform before accept; no
                simple async path fits
```

```text
D5  Async processing and queue
    Context   : previews; validation; malware; DICOM conversion; report notifications; worker
    retries
    Options   : (a) managed queue + separate workers + transactional outbox  (b) synchronous
    processing
                (c) self-run broker  (d) streaming Kafka
    Chosen    : (a)
    Because   : N5; N1; N7; 4k/day + bursts; queue-based load leveling; idempotent consumers; no
                web timeout; S3 event not sole source; no dual writes
    Gave up   : eventual preview readiness; at-least-once delivery; DLQ ops; ordering not global
    Revisit if: ordered per-study streams + replay needed; then ordered FIFO before Kafka; verify
                retention and ordering requirements
```

```text
D6  No shared cache in v1
    Context   : 4k/day; N7; PostgreSQL source of truth; no PHI caching; session/rate-limit needs
    Options   : (a) no cache + DB  (b) ElastiCache Redis  (c) self-run Redis
    Chosen    : (a)
    Because   : scoring 42.0 > 37.0; N7; simpler; no unbounded cache; no PHI in keys; no stampede;
                DB sessions/signed cookies; DB throttles; can add cache-aside on measurement
    Gave up   : possible DB read/session load; no cross-instance local cache; must not use local as
                source; no cache performance until measured
    Revisit if: measured p95/p99 or DB load exceeds N5; session/rate-limit scale; add ElastiCache
```

```text
D7  Image delivery and sharing
    Context   : outside radiologists; PHI; revocation; no public; no PHI cache; short-lived access
    Options   : (a) CloudFront + signed URLs/cookies + no-store  (b) direct signed S3
                (c) public URLs  (d) self-run CDN
    Chosen    : (a)
    Because   : N3; N1; N5; edge protection; origin private; object-level authz; short TTL; no PHI
                cache; no-cache; no PHI in URLs/logs; no caching personal responses
    Gave up   : CDN complexity; egress cost; signed URL revocation not instant for already issued
                URL short TTL + app checks; no CDN cache for PHI
    Revisit if: no CDN need -> direct signed S3; DICOMweb/PACS workflow; egress/latency changes
```

```text
D8  Identity, tenancy, authorization
    Context   : clinics + outside radiologists + admins; PHI; F5; N3; no scratch auth
    Options   : (a) managed OIDC/OAuth2 + MFA + app authz  (b) Django auth only  (c) self-run IdP
    Chosen    : (a)
    Because   : N3; N7; OAuth/OIDC; MFA; revocation; SSO; object-level authz still app; tenant_id;
                row-level security; default deny; cross-tenant tests; no invented token scheme
    Gave up   : provider cost/lock-in; integration work; app still owns authorization; verify BAA
    Revisit if: existing clinic IdP; hard regime; scale; then federate; never skip object authz
```

```text
D9  Backups and disaster recovery
    Context   : PHI; N2; N6; ransomware; no claim RPO/RTO verified; separate account; 3-2-1
    Options   : (a) managed backups + PITR + versioning + immutable vault separate account
                (b) self-run backups  (c) no replication
    Chosen    : (a)
    Because   : N2; N6; N3; 3-2-1; immutable separate account; encrypted; key backup; restore drill;
                cross-region for originals; no untested backup; no ransomware single point
    Gave up   : cost; retention complexity; restore time; no active-active region; deletion/backup
                timing; no editing backups; verify provider object-lock/backup features
    Revisit if: RPO/RTO stricter; region DR required; hard retention; ransomware test; cost review
```

```text
D10  Cloud provider mapping
    Context   : no cloud named; Django; PHI; N3/N4; N7; compliance verify; exit path
    Options   : (a) AWS primary  (b) Azure primary  (c) GCP primary  (d) self-run/on-prem
    Chosen    : (a) recommended, not asserted as certified
    Because   : managed PostgreSQL/S3/queue/containers/KMS/backup; verify BAA; known Django path;
                no need multi-cloud for resilience; no evidence for on-prem N7; exit standard
                formats
    Gave up   : provider lock-in; region/service variance; no multi-cloud resilience; verify pricing
    Revisit if: contract/residency/platform policy; existing IdP; service unavailable; compliance
```

Revisit triggers for evolution: 10x images/storage -> object lifecycle, archive, egress review, larger
workers, not microservices; 10x web load -> measured cache, read replicas, reserved capacity, CDN;
multi-region RPO/RTO -> active/passive DR first, not active-active; PACS/DICOMweb -> gateway +
original preservation; clinic SSO -> federation; hard retention -> lifecycle + backup policy; 
self-run PaaS/K8s only with team and measured need; no multi-cloud unless regulation/requirement.

Questions for the owner (answer with defaults; full plan already delivered):

```text
 Q1 Jurisdiction/compliance? Default: unknown; strictest (encryption, MFA, BAA/DPA,
    audit, retention, residency, breach plan, no PHI staging); confirm HIPAA/GDPR/other before real
    PHI launch.
 Q2 Image format + radiologist workflow? Default: accept JPEG/PNG + DICOM; preserve original; async
    preview; not full PACS; confirm DICOMweb/PACS integration and signed-report requirements.
 Q3 Cloud/platform + migration state + retention/team on-call? Default: AWS recommended; map Azure/
    GCP; confirm BAA; greenfield vs existing Django repo; retention; three-person on-call model.
```
