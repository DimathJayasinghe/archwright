# Booking app -> production plan

Mode: Production plan. Depth: standard. Scale tier: launch (30 gyms, ~20,000 members).
Platform: none named; neutral design + compact AWS / Azure / Google Cloud mapping in part 3b;
simpler single-vendor PaaS noted. Prices, quotas, SLAs marked "verify against vendor docs".

SUMMARY
- Keep Node.js + PostgreSQL; managed cloud, one region + 3 zones; no Kubernetes, no microservices.
- Correctness beats capacity at this size: last-spot races, double booking, double email are the
  risks, not raw QPS. One managed PostgreSQL primary + standby + read replica is enough.
- Reliable email = durable reminder table + transactional outbox + managed queue + idempotent worker
  + managed email provider; images = object storage + pre-signed upload + CDN.

Follows: C4 container view; ADR-style decisions; Twelve-Factor app; modular monolith + async edges;
REST (RFC 9110) + OpenAPI; problem details (RFC 9457); OAuth2/OIDC; idempotency keys; transactional
outbox; idempotent consumers; queue-based load leveling; pre-signed URL (valet key); STRIDE; OWASP
Top 10; OpenTelemetry; SLI/SLO + error budget; expand-and-contract; shared schema + RLS; verify SLAs.

================================================================================
## 1. Production requirements

FUNCTIONAL (F)
```text
 ID  Requirement
 F1  member browses schedule, books / cancels a class, joins waitlist
 F2  capacity enforced: no overbooking; same member cannot double-book one class
 F3  emails: confirmation, reminders (24h + optional 1h), cancellation, waitlist promotion
 F4  gym admin manages classes, capacity, members, gym info, images (multi-tenant, gym-scoped)
 F5  image upload + serve: member avatar, gym logo, class image
 F6  30 gyms isolated; gym-scoped admin; platform admin; member identity per gym (see A8)
 F7  booking cutoff + cancellation policy + no-show handling
```

NON-FUNCTIONAL (N) - measurable scenarios (source / stimulus / response / measure)
```text
 ID  Target
 N1  availability 99.9% (target 99.95%); booking-opening peaks must not fail; ~43 min/mo budget
 N2  correctness: last-spot race safe; no double-spend; idempotent retry (F1, F2)
 N3  reminders: due within 5 min; zero duplicate sends; cancelled reminders suppressed;
     at-least-once + idempotent consumer (F3); never send a reminder for a cancelled class
 N4  latency: booking p95 < 300 ms, p99 < 1 s; schedule read p95 < 200 ms (at load balancer)
 N5  durability: RPO <= 5 min; RTO <= 1 h; automated backups + PITR; restored once (verified)
 N6  security: multi-tenant isolation; OWASP Top 10; TLS everywhere; no secrets in code; least priv
 N7  data residency + retention + deletion per legal review (unknown; see Q1); no PII in logs
 N8  scale: 30 gyms, ~20,000 members; peak booking bursts; safe headroom (see napkin math)
```

DATA CLASSES
```text
 member PII (name, email, phone, avatar)   gym data   bookings / waitlist
 images (gym, class, avatar)               email addresses + send status
 session / auth tokens + MFA               audit logs   provider webhook payloads
```

CONSTRAINTS
```text
 C1 existing Node.js API + PostgreSQL; currently one developer's laptop; not production-hardened
 C2 small team; no dedicated platform/on-call engineer assumed -> lowest-operations managed services
 C3 cloud provider not chosen; compliance / data-residency unknown (ask; do not assume)
 C4 current auth model unknown (whether already OAuth2/OIDC); images today on local disk
 C5 reminder scheduler today in-process / laptop-bound -> must become durable in production
```

NON-GOALS
```text
 - rewrite in another language/framework; microservices; multi-region active-active at launch
 - payments / membership billing here (separate design); wearable integrations
 - guaranteed exactly-once email (target at-least-once + idempotent + no duplicate effect)
```

ASSUMPTIONS (A) - inputs to arithmetic, not facts
```text
 A1 30 gyms, ~20,000 members at launch (given). ~667 members/gym.
 A2 avg member ~3 classes/week, ~2.5 bookings/week, ~10% cancel. reads >> writes.
 A3 ~8-15 classes/gym/day; capacity ~20; booking bursts when classes open.
 A4 ~1 reminder/booking at 24h + optional 1h; confirmation on book; notice on cancel.
 A5 peak factor 10-20x on booking bursts; reminder sends concentrate in time windows.
 A6 one region; 3 availability zones; no multi-region at launch.
 A7 avatar ~50 KB; gym/class image ~500 KB; retain bookings ~5 yr (pending legal).
 A8 tenancy model unknown; design assumes shared DB + gym_id + isolation (D8); member of one gym.
 A9 PostgreSQL + Node already; assume no Kubernetes today.
```

NAPKIN MATH (arithmetic; verify real numbers after launch)
```text
 bookings/day      : 20,000 x 2.5 / 7            = ~7,100 (plan ~9,000 incl. re-booking)
 write rate        : 9,000 / 86,400 s            = ~0.1/s avg; peak x10-20 = ~1-2/s   [A2,A3,A5]
                     -> correctness, not capacity, is the bottleneck; one PG primary is enough (N2)
 concurrency       : ~2 rps peak x 0.1 s service = ~0.2 in flight (Little's Law); hot classes
                       serialize on ONE class row, not total QPS -> lock correctness, not scaling
 emails/day        : confirm ~9,000 + reminders ~2x8,600 + cancels ~900 + waitlist
                     = ~28,000/day = ~0.3/s avg; bursts in reminder windows = tens/s; ~850k/month
                     -> async off critical path; provider rate limits + retry + DLQ; verify (N3)
 storage (bookings): 9,000/day x 300 B x 365 x 5 x 3 replicas = ~15 GB + indexes; ~<10 GB year 1
                     -> no sharding; backups + PITR; growth tracked (N5)
 images            : 30 gyms x ~5 + 20,000 avatars x 50 KB + class imgs x 500 KB
                     = ~1-2 GB + growth; object storage + CDN; NOT app disk; NOT DB blobs (F5)
 availability      : 99.9% = ~43 min/month; serial deps multiply -> app + DB + queue multi-zone (N1)
 fleet             : capacity trivial; min 2 app instances/zone; worker min 1; no autoscale trigger
 cost inputs       : ~28k emails/day; ~15 GB DB; ~1-2 GB images + egress; small HA DB; ~small app x3
                     -> order-of-magnitude $$/month; CONFIRM in vendor calculator; part 8 (verify)
```
Arithmetic generated with scripts/napkin.py; inputs are assumptions A1-A5, not measured production.

================================================================================
## 2. Hosting model and how it runs this app

CHOSEN: Platform-as-a-service (PaaS), managed, regional, multi-zone. A small team should not run
Kubernetes here (no trigger; K8s total 34.5 vs PaaS 44.5 in part 3). Serverless containers are a
one-point-down equivalent (41.5) if you prefer container parity across clouds; chosen PaaS maps to
services that run web + worker + scheduled jobs (verify worker support per provider, D1).
A simpler single-vendor PaaS (Heroku/Render/Railway/Fly.io-class; verify) is a valid low-ops
alternative; the managed DB/storage/queue/email map still applies.

HOW THIS APP RUNS (production-planning "Platform as a service", applied to this system)
```text
 request served : managed L7 LB routes HTTPS to stateless Node instances from your build; no local
                  state; images not served by app; sessions in DB / identity provider
 scaling        : instance count set by you or on CPU/memory/requests; min >=2 per zone; app
                  stateless; DB scaling separate (read replica, vertical; NOT app autoscale, N8)
 deploy         : platform builds artifact, starts new instances, shifts traffic, stops old;
                  rolling/blue-green; canary where supported; DB expand->contract (D9)
 instance dies  : platform replaces it; app stateless so no data loss; in-flight retried by client;
                  idempotent writes make retries safe (N2)
 zone dies      : multi-zone spread; LB routes around; DB standby in another zone fails over; verify
 watch out      : plan tier decides zones/memory/sleep -> NOT free tier; request timeouts; websocket
                  caps if used; DB connection limits -> pooling (N4, verify); cold starts if scale-0
 scheduler      : reminders need a DURABLE scheduler, NOT in-process on one box (C5); platform
                  scheduled jobs + DB due-scan + managed queue; scheduler singleton-safe (D4)
```

WHAT YOU STILL OWN ON ANY PLATFORM (managed != someone else on call)
```text
 application correctness + data model; multi-tenant isolation; identity + authorization; secrets;
 backups restored >=once; schema migrations; capacity + limits + quotas; cost; monitoring + alerts;
 incident response; dependency + security patches; data deletion + privacy; reminder correctness +
 idempotency; image validation; email deliverability + bounces + suppression
```

SHARED RESPONSIBILITY + PORTABILITY
```text
 provider secures hardware + managed layer; you secure app, data, identity, config, network rules
 exit path: PostgreSQL dump (standard SQL); image export from object storage; container artifact;
   queue / provider webhook formats re-implementable; no framework lock-in; IaC reproduces stack
```

ENVIRONMENTS + PROMOTION (Twelve-Factor; cloud-foundations)
```text
 local -> staging (mirrors prod topology, smaller; synthetic/masked data) -> production
 separate account/project per environment; production isolated; same build artifact; only config
 differs; secrets per env; no raw prod PII in staging; reproducible from IaC; no manual console edit
```

================================================================================
## 3. Service selection

Method (service-selection.md): 2+ candidates/role incl. simpler/self-run; drop any failing a must-pass
gate (region + data residency; consistency/transaction/protocol/size/retention/compliance; team can
run it; export/exit path). Score 1-5; weights sum 10: fit3 ops2 rel2 cost1.5 lock0.5 team1; total/50.
Ratings: 40-50 strong, 30-39 acceptable, <30 poor. Prices NOT shown; confirm in vendor calculator.
Self-assessment, not vendor facts; verify SLAs/limits. Totals computed by scripts/score.py.

MUST-PASS GATES applied: PostgreSQL-compatible + real transactions; multi-zone; region residency;
S3-compatible/export; provider email deliverability + webhooks; managed service small team can run.

ROLE: compute (API + workers + scheduler)
```text
Role: compute   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate                        Fit  Ops  Rel Cost Lock Team   Total  Rating
Platform as a service              5    5    4    4    3    4    44.5  strong fit
Serverless containers              5    4    4    4    3    3    41.5  strong fit
Serverless functions               3    5    4    4    2    3    37.0  acceptable
Managed Kubernetes                 4    2    5    3    4    2    34.5  acceptable
Virtual machines + autoscaling     4    2    3    4    5    2    32.5  acceptable
Top: Platform as a service = 5x3 + 5x2 + 4x2 + 4x1.5 + 3x0.5 + 4x1 = 44.5
```
Chosen: PaaS (D1). STOPS FITTING WHEN: a second independently-scaled service appears; a non-request
workload needs its own runtime; steady load makes per-instance cheaper than per-request. Requirement
on provider: background-worker + scheduled-job support (verify); see D1 fallback.

ROLE: relational database
```text
Role: database   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate                   Fit  Ops Rel Cost Lock Team   Total  Rating
Managed PostgreSQL            5   4   4    4    4    5    44.0   strong fit
Distributed SQL service       4   4   5    2    2    2    36.0   acceptable
Self-run PostgreSQL on VM     5   1   2    5    5    4    35.0   acceptable
Top: Managed PostgreSQL = 5x3 + 4x2 + 4x2 + 4x1.5 + 4x0.5 + 5x1 = 44
```
Chosen: managed PostgreSQL (D2). STOPS FITTING WHEN: write throughput exceeds one primary in load
test, or a hard multi-region requirement appears; ~15 GB year-1 (part 1) is far from any limit.
Managed PG provides primary + standby failover, read replicas, backups + PITR, private endpoint,
upgrades; you own schema, queries, pooling, isolation (N5, N6).

ROLE: object storage for images
```text
Role: storage   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate                  Fit  Ops Rel Cost Lock Team   Total  Rating
Managed object storage       5   5   5    4    3    5    47.5   strong fit
Self-run MinIO               5   2   3    5    5    4    39.0   acceptable
Local disk on app server     3   3   1    5    5    5    32.0   acceptable
Top: Managed object storage = 5x3 + 5x2 + 5x2 + 4x1.5 + 3x0.5 + 5x1 = 47.5
```
Chosen: managed object storage (D5). STOPS FITTING WHEN: need transactional consistency with DB rows
or object size/request limits exceeded (verify); ~1-2 GB + growth far below limits. Replaces current
local-disk images (C4). Local disk on app server is NOT production-safe (no durability).

ROLE: message queue (reminder/email pipeline)
```text
Role: queue   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate                      Fit  Ops Rel Cost Lock Team   Total  Rating
Managed queue                    5   5   4    4    3    4    44.5   strong fit
PostgreSQL outbox table only     4   4   4    5    5    5    43.0   strong fit
Self-run RabbitMQ                4   2   3    5    5    3    35.0   acceptable
Top: Managed queue = 5x3 + 5x2 + 4x2 + 4x1.5 + 3x0.5 + 4x1 = 44.5
```
Chosen: managed queue (D6), 1 pt above PostgreSQL-only outbox; tie-break = ops + DLQ. NOTE: we ALSO
use a transactional outbox + durable reminder table in PostgreSQL; outbox publishes, queue delivers;
simpler PostgreSQL-only variant scored 43.0 (D6). ~28k emails/day far below queue limits (verify).
STOPS FITTING WHEN: ordering/throughput/retention exceed managed queue; then revisit streaming.

ROLE: email sending
```text
Role: email   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate                Fit  Ops Rel Cost Lock Team   Total  Rating
Managed email provider     5   5   4    4    2    4    44.0   strong fit
Self-run SMTP server       3   1   2    5    5    4    29.0   poor fit
Top: Managed email provider = 5x3 + 5x2 + 4x2 + 4x1.5 + 2x0.5 + 4x1 = 44
```
Chosen: managed email provider (D7). ~850k emails/month (part 1); confirm provider rate limits +
pricing (verify). STOPS FITTING WHEN: per-message cost or sending-domain needs exceed; not at
~28k/day. Self-run SMTP + deliverability is a poor fit for a small team (N3).

ROLE: CDN (images + static + edge)
```text
Role: cdn   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate                 Fit  Ops Rel Cost Lock Team   Total  Rating
Managed CDN                 5   5   4    4    3    4    44.5   strong fit
No CDN (serve directly)     2   5   3    5    5    5    37.0   acceptable
Self-run edge cache         4   1   2    5    5    3    31.0   acceptable
Top: Managed CDN = 5x3 + 5x2 + 4x2 + 4x1.5 + 3x0.5 + 4x1 = 44.5
```
Chosen: managed CDN (D5). Front API/static with edge WAF/DDoS too. STOPS FITTING WHEN: personalized
responses dominate or invalidation cost exceeds savings; images are cacheable.

ROLE: identity and sign-in
```text
Role: identity   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate                      Fit  Ops Rel Cost Lock Team   Total  Rating
Managed identity provider        5   5   4    4    2    3    43.0   strong fit
Existing in-app session auth     4   4   3    5    5    5    41.0   strong fit
Self-run Keycloak                5   2   4    5    5    2    39.0   acceptable
Top: Managed identity provider = 5x3 + 5x2 + 4x2 + 4x1.5 + 2x0.5 + 3x1 = 43
```
Chosen path (D8): standards first - OAuth2 + OpenID Connect, never hand-rolled tokens. If current
app auth is already OIDC-compatible + MFA + reset-safe, keep it (41.0, no rewrite, C1); else a
managed identity provider (43.0). Requirement regardless: no weak hashing, session revocation, MFA
for gym/platform admins, per-gym authorization checks (N6). STOPS FITTING WHEN: SSO/federation or
compliance grows; then managed IdP.

ROLE: secrets + keys
```text
Role: secrets   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate                                     Fit  Ops Rel Cost Lock Team   Total  Rating
Managed secrets manager + workload identity     5   4   4    4    3    4    42.5   strong fit
Self-run HashiCorp Vault                        5   1   4    5    5    3    38.0   acceptable
Environment variables + CI secrets only         3   4   3    5    5    4    37.0   acceptable
Top: Managed secrets manager + workload identity = 5x3 + 4x2 + 4x2 + 4x1.5 + 3x0.5 + 4x1 = 42.5
```
Chosen: managed secrets manager + workload identity; no long-lived keys in code/CI; short-lived
federated credentials for deploys. STOPS FITTING WHEN: stricter rotation/compliance; then Vault.

ROLE: monitoring, logs, tracing
```text
Role: monitoring   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate                          Fit  Ops Rel Cost Lock Team   Total  Rating
Managed observability                5   5   4    4    3    4    44.5   strong fit
Self-run Prometheus Grafana Loki     5   1   4    5    5    3    38.0   acceptable
Top: Managed observability = 5x3 + 5x2 + 4x2 + 4x1.5 + 3x0.5 + 4x1 = 44.5
```
Chosen: managed observability; OpenTelemetry; control log volume/cardinality (cost); watch cost.

ROLE: cache
```text
 Not in design at N8 (part 1 arithmetic: ~2 rps peak, ~15 GB DB). Revisit if schedule-read latency
 or DB CPU says cache-aside needed; then managed in-memory cache vs read replica vs none. Revisit if
 p95 schedule read > target or DB read CPU sustained high -> add read replica first, cache next.
```

CI/CD + IaC (not a runtime role, required foundation)
```text
 pipeline + infrastructure-as-code; short-lived federated creds; plan/apply; policy; drift check;
 provider: any (e.g. GitHub Actions + Terraform/OpenTofu, or provider-native; verify); self-run ok
```

================================================================================
## 3b. Cloud mapping (neutral first; no platform named)

NEUTRAL COMPONENTS -> managed services; pick ONE provider; verify names/limits/SLAs; "no direct
equivalent known; verify" if unsure; self-run/open-source exit path named. Compiled 2026-12-02;
cross-check vendors' service-comparison pages. Cloud names change often; re-verify before launch.

```text
 Component         AWS                          Azure                     GCP
 Compute API+      App Runner / Beanstalk;      App Service; (or          App Engine; (or Cloud Run;
  worker           ECS/Fargate; (or K8s);       Container Apps; (K8s);    serverless; (K8s); verify
                   verify worker support        verify worker support     worker support)
 Scheduler         EventBridge Scheduler        Timer trigger             Cloud Scheduler
 Database          RDS/Aurora PostgreSQL      Azure DB for PostgreSQL   Cloud SQL; (AlloyDB; verify)
                   (compatible; verify)         Flexible Server
 Object storage    S3                           Blob Storage              Cloud Storage
 CDN               CloudFront                   Front Door / Azure CDN    Cloud CDN
 Queue             SQS (+SNS); verify          Service Bus / Queue St.   Cloud Tasks;(Pub/Sub;vfy)
 Email             SES                          Communication Services    (no direct equiv; verify;
                                                                          or SendGrid/Postmark)
 Identity          Cognito                      Entra ID / External ID    Identity Platform
 Secrets + keys    Secrets Manager + KMS        Key Vault                 Secret Manager + Cloud KMS
 Monitoring        CloudWatch + X-Ray          Azure Monitor + App Ins.  Cloud Monitoring/Logging
 WAF + DDoS        WAF + Shield                 WAF + DDoS Protection     Cloud Armor
 DNS               Route 53                     Azure DNS                 Cloud DNS
 CI/CD             CodePipeline/Build; GHA      Azure DevOps; GHA         Cloud Build/Deploy; GHA
 IaC               CloudFormation/CDK; TF       Bicep; Terraform/OpenTofu Infrastructure Manager; TF
 Private endpoints PrivateLink; VPC endpoints   Private Link              Private Service Connect
```
SELF-RUN FALLBACK: open PostgreSQL; S3-compatible object storage; container image; OTel; managed
SMTP provider; (no Kubernetes needed at this scale; self-run allowed, scored lower part 3).
NOT named as fact; several entries need per-provider verification (worker support; email name; etc).

RECOMMENDATION: pick one provider; any of AWS/Azure/GCP meets N1/N5 at N8; pick region by member
location + residency + service availability (verify). Multi-cloud NOT recommended (no concrete
requirement; doubles ops + egress). Exit path part 2. SIMPLER single-vendor PaaS + managed services
(see part 2) is valid; verify worker + scheduler + zone + SLA; same correctness rules.

================================================================================
## 4. Production architecture

MODULAR MONOLITH + async edges (architecture-styles). Style (D11): one Node app + one worker; no
microservices (no trigger). Bounded contexts inside app: identity, gym/tenant, scheduling, booking,
waitlist, notifications, media, audit. Ports + adapters; core has no framework/cloud imports.

```text
┌───────────────────────────────────────────────┐
│ Members + gym admins                          │
│ web app                                       │
└───────────────────────┬───────────────────────┘
                        │ 1 HTTPS (sync)
                        ▼
┌───────────────────────────────────────────────┐
│ Edge                                          │
│ CDN, WAF, DNS, TLS                            │
└───────────────────────┬───────────────────────┘
                        │ 2 HTTPS (sync)
                        ▼
┌───────────────────────────────────────────────┐
│ API app                                       │
│ Node.js, stateless, multi-zone, PaaS          │
└───────────────────────┬───────────────────────┘
                        │ 3 SQL transaction (sync) + 4 async notify
                        ▼
┌───────────────────────────────────────────────┐
│ Data layer                                    │
│ PostgreSQL + object storage + queue (managed) │
└───────────────────────┬───────────────────────┘
                        │ 5 email API (sync)
                        ▼
┌───────────────────────────────────────────────┐
│ Email provider                                │
│ managed, webhooks, suppression                │
└───────────────────────────────────────────────┘
```
Arrow labels = what flows; (sync)/(async). Numbers match request flows. (scripts/diagram.py)

DEPLOYMENT VIEW: zones, network, managed services (open-box; trust boundary = public/private)
```text
┌ Internet ────────────────────────────────────────────
│ members + gym admins (TLS only)
└──────┬───────────────────────────────────────────────
       │ HTTPS; trust boundary: only load balancer public
       ▼
┌ Edge: regional ──────────────────────────────────────
│ DNS, managed cert, WAF + DDoS, CDN (images/static)
└──────┬───────────────────────────────────────────────
       │ public subnet; L7 LB; per-zone health checks
       ▼
┌ Region (1) x 3 availability zones [A6] ──────────────
│ private app + data subnets per zone; controlled egress
│
│ ┌ Public load balancer ──────────────────────────────
│ │ L7, TLS, health checks
│ └──────┬─────────────────────────────────────────────
│        │ sync HTTP (internal)
│        ▼
│ ┌ API app (stateless) per zone ──────────────────────
│ │ Node.js PaaS; no local state; pre-signed image URLs
│ └──┬────────────────────────┬────────────────────────
│    │ sync SQL (private)     │ async events
│    ▼                        ▼
│ ┌ PostgreSQL private ────┐ ┌ Managed queue ──────────
│ │ primary + standby      │ │ retry + DLQ            │
│ │ + read replica; PITR   │ │ -> email worker        │
│ │ private endpoint       │ │ -> email provider      │
│ └────────────────────────┘ └─────────────────────────
│
│ Object storage (images) + CDN; pre-signed; private bucket
│ Secrets manager + workload identity (no long-lived keys)
│ Monitoring: logs + metrics + traces (OpenTelemetry)
└──────────────────────────────────────────────────────
```

COMMUNICATION MAP (what crosses which boundary; trust boundaries marked)
```text
 public->edge      : HTTPS client traffic; WAF filters; TLS
 edge->app         : LB forwards; app private
 app->DB           : SQL, private endpoint, app role least-privilege; pooler; sync
 app->object store : pre-signed PUT (client->store direct); app reads signed GET; private bucket
 client->store     : image upload direct to object storage via pre-signed; NOT through app
 app->queue        : async events (notification); at-least-once; retry
 queue->worker     : email worker; idempotent; DLQ
 worker->email     : managed email API; sync; webhooks back to app
 scheduler->queue  : durable reminder scan -> enqueue due; singleton-safe
 app->email webhook: provider posts bounce/complaint/delivered -> update + suppression
 app->secrets      : workload identity; no keys in app
 app->monitoring   : OTel export; logs (no PII)
```

================================================================================
## 5. Edge cases and failure modes

EDGE-CASE PASS (edge-cases.md; top by likelihood x impact; concrete; handling + test)
```text
 #   Edge case                             Handling                            Test
 E1  two members book last spot same sec   one txn; row lock OR conditional   parallel booking test
                                           update capacity; unique; no oversell -> 1 winner
 E2  member retry / double-click book      idempotency key + unique partial   retry returns same;
                                           index (class,member); safe retry   no duplicate
 E3  cancellation + booking race          single txn; promote waitlist       concurrent cancel+book;
                                           inside; re-check capacity          no oversell
 E4  cancellation after reminder sched.    mark reminder cancelled; check     cancel then advance
                                           status + class before send         clock; no send
 E5  reminder worker crash after send      at-least-once + idempotency key;   kill worker mid-send;
                                           provider dedup; mark sent after    re-run; no dup email
                                           ack
 E6  scheduler runs twice / overlaps       claim rows FOR UPDATE SKIP         run scheduler twice;
                                           LOCKED; lease; singleton-safe      no dup; no gap
 E7  class rescheduled / cancelled by gym  notify members; cancel + resched   change time; verify
                                           reminders; recompute send_at       reminder retimed
 E8  timezone + daylight saving            store UTC instant + venue zone;    class at DST edge;
                                           reminder uses instant; local view  no missed/early
 E9  member in another timezone            display member tz; send from       member vs venue tz;
                                           class instant; fixed lead          reminder correct
 E10 waitlist promotion race               ordered; conditional promote;      cancel two at once;
                                           notify; re-check capacity          one promoted
 E11 image wrong type/oversize/bomb        validate actual type; size limit;  upload bad file;
                                           sanitize; strip EXIF/location     rejected
 E12 pre-signed URL replay / expiry        short TTL; scope; verify upload;   reuse expired URL;
                                           reject reuse                       rejected
 E13 orphaned uploaded image               lifecycle cleanup; reference       upload then abandon;
                                           tracking                           cleaned up
 E14 email bounce/complaint/unsubscribe    webhook; suppression; stop send;   hard bounce; verify
                                           don't retry hard bounce            not retried
 E15 email provider outage / rate limit    retry backoff+jitter; DLQ; no      provider down; verify
                                           double send; alert                 no dup; drain
 E16 tenant isolation: read other gym      app check + RLS + tests; no        cross-gym id; verify
                                           cross-gym                          denied
 E17 member removed / account deleted      handle references; retention +     delete member;
                                           deletion; cancel reminders         cancelled; no data
 E18 schema change during deploy           expand/contract; backward compat   rolling deploy;
                                           one release                        no break
 E19 launch spike / class opens at once    burst capacity; rate limit; hot    many book at once;
                                           row; no oversell                   no oversell
 E20 reminder for cancelled/attended       re-check before send; suppress     cancelled; verify
                                                                              not sent
```

FAILURE-MODE TABLE (6 cols; slow + wrong-data, not only down; one row per component + external dep)
```text
 # Component          Failure          Effect                Detect          Mitigate
 1 API instance       down/slow        some requests fail;   health + p99    stateless; LB; retry;
                                       p99 rises             alert           idempotent; >=2/zone
 2 Load balancer      down             no ingress            health + synth  multi-zone; SLA
 3 PostgreSQL primary down/failover    writes pause secs;    replication +   standby; reconnect;
                                      brief errors          lag; err rate   retry idempotent; pooler
 4 PostgreSQL replica down/stale       reads -> primary;     lag alert       fall back; monitor lag
                                       reads stale
 5 PostgreSQL backup  restore fails    data loss risk        restore drill   PITR; tested restore;
                                                                              offsite; checksums
 6 Managed queue      down/slow        notifications lag;    consumer lag;   durable; retry; DLQ;
                                       reminders delayed     DLQ depth       drain; alert
 7 Reminder scheduler down/skipped     reminders not sent;   no-scan metric; durable table; re-scan;
                                       no false sends        alert           idempotent; catch-up
 8 Email worker       down/crash       emails lag; risk dup; queue lag;      retry; idempotency;
                                       after-send            send-rate       DLQ; no dup
 9 Email provider     down/rate-limit  no emails; bounces;   provider stat;  retry backoff; DLQ;
                                       complaints            webhook; alert  suppression; queue hold
10 Email webhook      wrong data/replay double event; wrong  webhook; alert  verify; test env;
                                       recipient                             signature verify
11 Object storage     down             images fail; uploads  synth GET;      CDN cache; retry;
                                       fail                  err rate        versioning; backup
12 CDN                down/stale       images slow; stale    synth; cache    origin fallback;
                                       cache                 hit-rate        invalidation; TTL
13 Secrets manager    down/rotated     app can't read;       err rate;       cache TTL; rotation;
                                                             secret access   runbook; break-glass
14 Monitoring         down             blind                 watchdog/self   independent; external
15 Identity provider  down             sign-in fails;        synth sign-in;  cached session; status
                                       sessions?             alert           runbook
16 App dependency     slow/wrong data  cascade slow; wrong   timeouts +      timeout; retry+jitter;
   (external)                         results              circuit alert   circuit breaker; bulkhead
17 Zone outage        one zone down    capacity reduced      zone health     3 zones; spread
18 Region outage      region down      service down          synth; alert    documented; DR runbook;
                                                                              restore (multi-region
                                                                              not launch; see evol.)
19 Bad deploy        wrong behavior   errors; data risk   error rate;     canary; rolling; rollback;
                                                             alert           expand/contract; flag
20 Multi-tenant leak  cross-gym data   privacy + trust       tests; audit;   isolation; RLS; tests;
                                       breach                alert           least privilege
```
RESIDUAL RISK: region-wide outage not covered at launch (multi-zone only; N1 via 3 zones); a
not-yet-seen correctness bug in booking/reminder logic; rely on tests + canary + monitoring + drills.

================================================================================
## 6. Readiness gates

Launch only when all are YES with evidence, or an owner accepts a named risk. (production-planning)
```text
 Gate              Evidence for THIS system
 Targets agreed    written N1-N5; RPO<=5min/RTO<=1h (N5); peak A1-A5; numeric SLOs part 8
 Load proven       load test at 2x expected peak (part 1 ~1-2/s + burst) passes p95/p99 (N4); hot-
                   class last-spot concurrency test (E1); reminder burst test (N3); bottleneck known
 Failure proven    instance kill; DB failover; queue + email-provider outage; scheduler restart;
                   zone loss tested in staging (part 5); idempotency re-run (E5,E6)
 Data safe         automated backups; ONE restore done + timed; PITR verified; migrations rehearsed
                   on copy; image restore; counts + checksums verified (N5)
 Secure            no secrets in code; least-privilege; TLS; workload identity; dep scan clean/
                   accepted; authorization + tenant-isolation tests (E16); image validation; WAF
 Observable        golden-signal dashboards; reminder metrics; alerts to a person; logs searchable
                   (no PII); trace on booking + reminder
 Operable          runbooks for top failure rows; on-call named; rollback tested once; incident lead
 Cost bounded      vendor-calculator estimate; per-env budgets + anomaly alerts; egress + log volume
                   capped; order-of-magnitude confirmed (part 8)
 Legal + privacy   data map; retention + deletion; residency; privacy notice + terms as required;
                   image PII handling; ASK - not assumed (C3, N7)
 Reminder correct  duplicate-send test (E5); cancellation suppression (E4,E20); timezone test (E8);
                   provider suppression/bounce test (E14); disable real email until cutover
 App hardening     C1: TLS; secrets moved out; no local-disk images; env split; migrations tooling;
                   process supervision replaced by PaaS; backups; security scan
```

================================================================================
## 7. Go-live plan

PHASED GO-LIVE (each names exit criterion + rollback)  [production-planning]
```text
 1 Foundations : org + separate accounts; network (private, 3 zones, LB, WAF); identity; IaC; CI/CD;
                 short-lived creds; secrets; monitoring + alerting. EXIT reproducible empty stack.
                 ROLLBACK tear down; no prod data yet.
 2 Staging     : full stack by pipeline; mirrors prod; synthetic/masked data; gates exercised; load
                 + failure + reminder + tenant tests. EXIT gates green. ROLLBACK prod untouched.
 3 Private prod: production live; internal + synthetic checks only; NO real member traffic; real
                 email SENDING DISABLED (or to test inboxes). EXIT healthy + observed + backups ok.
                 ROLLBACK stop; no users.
 4 Limited     : small share: pilot gym(s) / % behind feature flag; real reminders to pilot; compare
                 error rate + latency + reminder correctness vs targets for set period. EXIT within
                 SLO; no dup sends. ROLLBACK flag off; drain; revert DNS.
 5 GA          : open to all 30 gyms; capacity at planned headroom; communicate. EXIT stable week.
                 ROLLBACK see cutover rollback; incident lead on call.
 6 Hardening   : first-weeks fixes; cost tune; runbook updates; GAME DAY; restore + failover drill;
                 update napkin with real numbers.
```
Communicate to gyms/members; freeze unrelated changes launch day; staff named incident lead.

CUTOVER from laptop PostgreSQL + local-disk images  [production-planning; cloud-foundations]
Strategy: replatform (keep app + DB; move to managed cloud), not rewrite; parallel run + verify;
not strangler (new prod target, not gradual replacement). Reversible steps first.
```text
 pre    : inventory + dependency map; schema + data export rehearsal; confirm no external caller
          depends on laptop address; review current auth + image paths (C4)
 data   : pg_dump schema+data from laptop; apply migrations to fresh prod DB; REHEARSE restore on
          staging copy; verify row counts + checksums; seed reference data
 images : copy local-disk images to object storage; update keys; verify counts + sample fetch; keep
          originals; serve via CDN + pre-signed
 config : move secrets to secrets manager; set env per env; TLS; DNS plan; certs issued + validated
 dns    : lower TTL days before; switch; keep old target until old TTLs expire; raise TTL after
 cutover: real reminders DISABLED on old + new until verified; FREEZE writes; final dump/restore OR
          logical replication short switch; verify counts + checksums; ENABLE new; DISABLE old;
          verify; monitor
 rollback: written + rehearsed; owner + trigger (error rate >X for Y min; N2/N3 breach); reverse
          DNS; re-enable old read-only; restore DB if needed; prevent duplicate reminder send
 non-rollbackable (gate!): SENT emails cannot be unsent; destructive migrations; external side
   effects -> only after verification; on rollback prevent duplicate reminder send (idempotent)
 parallel: run old (read-only) + new; compare; decommission laptop after verified + backups kept
```

================================================================================
## 8. Operations

SLIs / SLOs (OpenTelemetry; measured at edge + app)  [SRE: SLI/SLO + error budget]
```text
 SLI booking success   : non-5xx + correctness bookings / total; SLO >=99.9%/month (N1,N2)
 SLI booking latency   : p95 <300ms, p99 <1s (N4)
 SLI schedule latency  : p95 <200ms (N4)
 SLI reminder accuracy : due reminder sent within 5 min; zero duplicates; cancelled suppressed (N3)
 SLI reminder send     : provider accepted / attempted; bounce/complaint rate; DLQ depth ~0
 SLI image availability: CDN/object GET success; upload success
 SLI availability      : app up; DB primary up; no zone single point; 99.9% (N1)
 SLI durability        : backups fresh; restore-tested; PITR window (N5)
```
ALERTS (page vs ticket; avoid fatigue; route to a person)
```text
 page   : booking error rate breach; budget burn (e.g. 2% monthly in 1h); DB primary down/failover;
          reminder DLQ growing; email provider down; backup failed; secret access fail; cert expiry
 ticket : slow burn; reminder lag; consumer lag; image 5xx; disk; cost anomaly; dependency
```
GOLDEN SIGNALS watch on launch day + steady: latency, traffic, errors, saturation (CPU/mem/conn/
queue age/DB connections); DB health; provider error rates; sign-up + booking conversion; reminder
funnel; cost burn; tenant isolation signals.

ON-CALL + RUNBOOKS
```text
 named on-call + incident lead; escalation; runbooks for top failure rows (part 5):
   DB failover; restore-from-backup; queue backlog/DLQ; email provider outage + suppression;
   reminder scan stuck; bad deploy rollback; tenant-isolation suspicion; secret rotation; cert
   renew; scheduler stuck; image orphan cleanup; rate-limit/abuse
```
ROLLOUT
```text
 rolling/blue-green; canary %; feature flags; automatic rollback on SLI breach; expand->contract
 schema; backward-compatible one release; migrations rehearsed; don't deploy during peak; freeze
```
COST
```text
 order-of-magnitude/month (CONFIRM in vendor calculator; verify; prices change; no price as fact):
 app+worker ~small x3 zones; managed PG HA ~small + storage + backup + replica; queue ~per-message
 ~0.3/s + bursts; emails ~850k/mo; object storage ~1-2GB + egress; CDN ~egress; secrets; monitoring
 (log volume!); NAT/egress + cross-zone; idle/orphaned. per-env budgets + anomaly alerts; cost
 tags; reserved/committed for steady; no spot for DB; revisit at 10x (see EVOLUTION)
```
FIRST WEEKS
```text
 review alerts fired/should-have; tune autoscaling + limits; compare real vs napkin; update;
 restore drill + failover drill within first month; game day; runbook updates; cost tune; check
 reminder accuracy + bounce/complaint; check tenant isolation; decommission laptop
```

================================================================================
## 9. Decisions

```text
D1   Hosting model: Platform-as-a-service
     Context   : small team, no platform engineer, Node app + worker + scheduler, N1 multi-zone,
                 N4 latency, scale ~0.1/s writes + ~0.3/s email (part 1); C2
     Options   : (a) PaaS  (b) serverless containers  (c) managed Kubernetes  (d) VMs  (e) functions
     Chosen    : (a)
     Because   : highest score 44.5 vs 41.5/34.5/32.5/37.0 (part 3); lowest ops meeting N1/N4 at
                 N8; provides worker + scheduled-job support (verify); no trigger for K8s (C2)
     Gave up   : less control vs K8s/VMs; provider request/timeout limits (verify); PaaS vendor
                 lock; must verify background-worker + scheduler support per provider
     Revisit if: second independently-scaled service; non-request runtime; steady load makes per-
                 instance cheaper; ops pain -> (b); scale -> (c) only with team

D2   Database: managed PostgreSQL
     Context   : transactions, FK, uniqueness, row locks for N2; relational booking model;
                 ~15 GB year-1 (part 1); N5 durability; small team C2
     Options   : (a) managed PostgreSQL  (b) self-run PostgreSQL on VM  (c) distributed SQL
     Chosen    : (a)
     Because   : score 44.0 vs 35.0/36.0 (part 3); real transactions + constraints for last-spot
                 race (E1,E2); automated backups + PITR + failover meet N5; PG-compatible exit
     Gave up   : managed premium; single-region at launch; you own schema + pooling + isolation
     Revisit if: write throughput exceeds one primary in load test; hard multi-region; -> (c)

D3   Booking correctness under concurrency
     Context   : N2 no overbooking; E1 last-spot race; E2 retry; E3 cancellation race; E10 waitlist
     Options   : (a) DB txn + row lock + conditional update + unique + idempotency key
                 (b) app-level lock/queue  (c) serializable isolation + retry  (d) no protection
     Chosen    : (a) [with optional (c) retry on serialization failure]
     Because   : correctness lives in DB (D2); partial unique index backstop; conditional UPDATE
                 capacity WHERE booked<capacity; SELECT FOR UPDATE; idempotency key; E1 test
     Gave up   : slightly more DB work per booking; must design transaction boundary carefully
     Revisit if: proven bottleneck on hot class row in load test -> narrow lock or per-class queue;
                 never drop uniqueness backstop

D4   Reminder reliability
     Context   : N3 reminders due, no dup, cancellable; C5 in-process on laptop; E4-E8,E20
     Options   : (a) durable reminders table + scheduler + managed queue + idempotent worker +
                 outbox  (b) in-process timer on one box  (c) fire-and-forget email at booking time
     Chosen    : (a)
     Because   : laptop/in-process (b) loses reminders on restart + can't scale (C5); (c) can't
                 retime/cancel; durable + at-least-once + idempotency key + cancellation check =
                 N3; scheduler claims due rows FOR UPDATE SKIP LOCKED; singleton-safe; retry + DLQ
     Gave up   : more moving parts vs (c); at-least-once + idempotent, NOT exactly-once email (E5)
     Revisit if: ordering/throughput exceeds queue; exactly-once effect needed; workflow engine

D5   Image storage + delivery
     Context   : F5 images; currently local disk (C4); N6; E11-E13; image egress cost
     Options   : (a) object storage + pre-signed upload + CDN + sanitize/resize
                 (b) local app disk  (c) DB blobs  (d) self-run object storage
     Chosen    : (a)
     Because   : score 47.5 + CDN 44.5 (part 3); durable multi-zone; offloads app + DB; pre-signed
                 valet key; CDN caches; not local disk (no durability, breaks statelessness)
     Gave up   : second managed service; validate uploaded content + cleanup orphans; egress cost
     Revisit if: need transactional consistency with DB rows; size limits; -> reconsider

D6   Queue vs database-only for notifications
     Context   : reliable publish; N3; outbox pattern; D4; ~0.3/s + bursts
     Options   : (a) transactional outbox + managed queue  (b) PostgreSQL outbox table only (43.0)
                 (c) fire-and-forget  (d) self-run RabbitMQ
     Chosen    : (a)
     Because   : managed queue 44.5 + outbox for atomic DB->queue (no dual-write); retry + DLQ;
                 Postgres-only (b) scored 43.0 within a point but no delivery guarantees; never
                 (c) for N3
     Gave up   : extra service + outbox relay; Postgres-only simpler; verify queue limits
     Revisit if: ordering/retention/throughput exceed; -> streaming; or Postgres-only to reduce svcs

D7   Email provider
     Context   : N3 reliable delivery; ~850k emails/month; deliverability; per-gym branding; E14,15
     Options   : (a) managed email provider  (b) self-run SMTP
     Chosen    : (a)
     Because   : score 44.0 vs 29.0 (part 3); deliverability + SPF/DKIM/DMARC + webhooks +
                 suppression + retry + rate limits; self-run SMTP poor + reputation risk (N3)
     Gave up   : provider lock + per-message cost; webhook integration; verify provider + limits
     Revisit if: cost or sending-domain needs; provider outage; never block booking on email send

D8   Identity + multi-tenancy
     Context   : F6 30 gyms; N6 isolation; member + gym admin + platform admin; C4 unknown current
     Options   : (a) OAuth2/OIDC + app-level gym authz + shared schema gym_id + row-level security
                 (b) keep existing OIDC app auth  (c) self-run Keycloak  (d) schema/DB per tenant
     Chosen    : (a) + (b) if already OIDC
     Because   : standards OAuth2/OIDC (never invent tokens); managed IdP 43.0 / existing 41.0 /
                 Keycloak 39.0 (part 3); shared schema + gym_id + RLS + tests simplest at N8
     Gave up   : enforce gym_id everywhere + tests; RLS tuning; not DB-per-tenant isolation
     Revisit if: compliance requires per-tenant DB; tenant scaling; SSO; E16; C3 unknown -> verify

D9   Schema change strategy
     Context   : N1 no downtime; rolling deploys; rollback; N5
     Options   : (a) expand -> migrate -> contract, backward compatible one release
                 (b) destructive in-place  (c) blue-green DB
     Chosen    : (a)
     Because   : rolling app + rollback safe; migrations rehearsed; no locks on big tables
                 at ~15 GB size (part 1, N5)
     Gave up   : more steps; temporary duplicate columns/data
     Revisit if: large table needs online rebuild; -> plan locks + maintenance window

D10  Cloud provider
     Context   : none named (C3); neutral design; portability; small team; residency unknown
     Options   : (a) AWS  (b) Azure  (c) Google Cloud  (d) single-vendor PaaS  (e) self-run
     Chosen    : pick one of (a)/(b)/(c); neutral + mapping part 3b; (d) simpler if no constraint
     Because   : all meet N1/N5 at N8; choose by team skill, region/residency, existing accounts;
                 Postgres + containers + S3-compatible + OTel keep exit cheap; verify everything
     Gave up   : per-provider nuances + lock-in; mapping needs verification; no multi-cloud
     Revisit if: residency/compliance forces region/provider; team expertise; pricing at scale

D11  Architecture style: modular monolith + async notification edges
     Context   : one small team (C2); domain not split yet; N8 modest; F1-F7
     Options   : (a) modular monolith + queue edges  (b) microservices  (c) pure serverless
     Chosen    : (a)
     Because   : no trigger for (b) (one team, one cadence, uniform load; architecture-styles);
                 ~0.1/s writes; async email via queue (D4) gives resilience w/o distributed cost
     Gave up   : single deploy unit; discipline to keep modules separate; not independently scalable
     Revisit if: independent teams / different scaling / runtime needs; -> extract a service
```

WHAT WE STILL OWN (part 2) + WHAT IS NOT ROLLBACKABLE + WHAT IS VERIFIED: parts 2, 5, 7.
PRICE/QUOTA/SLA: none stated as fact; "verify against vendor docs"; confirm in vendor calculator.

================================================================================
## VERIFY BEFORE LAUNCH (readiness evidence; do not trust memory)

```text
 - provider PaaS worker + scheduler support; request timeout; cold start; region; SLA; quotas
 - PostgreSQL version; connection limits + pooler; backup + PITR window; failover time; read replica
 - managed queue limits + DLQ + ordering + retention; outbox relay
 - managed email provider name/limits + rate limits + webhooks + suppression + SPF/DKIM/DMARC + SLA
 - object storage + CDN limits; pre-signed TTL; egress; lifecycle; region; residency
 - secrets manager + workload identity; rotation; region
 - monitoring retention + cardinality + cost; trace support
 - identity provider details; MFA; session revocation; residency
 - compliance / privacy / residency / retention requirements (C3, N7) - ASK; not assumed
 - actual traffic + reminder volume + email provider limits; load-test per-instance capacity
```

================================================================================
## EVOLUTION / 10x + revisit triggers

```text
 at 10x members/gyms : add read-replica use; cache-aside schedule; queue scale; PaaS scale; DB
                       vertical first then read-heavy split; NOT microservices; reminder batching
 revisit triggers    : write throughput > one PG primary; reminder lag > target; queue backlog;
                       p99 breach; tenant count; storage growth; provider limits; ops pain; cost
 multi-region        : only if N1 rises or latency/residency demands; replicated DB + DR; verify
 not now             : microservices; Kubernetes; multi-cloud; CQRS; sharding; exactly-once email
```

================================================================================
## OPEN QUESTIONS (at most 3; default used; full plan above stands)

```text
 Q1 compliance + data residency + retention/deletion + privacy obligations?
    Default used: single region; standard retention; privacy notice; no certification assumption;
    verify (C3, N7). If EU/health data -> EU region + assess; part 6 legal gate.
 Q2 current identity model + current image storage + current reminder mechanism on the laptop?
    Default used: auth unknown -> keep if OIDC else managed IdP (D8); images local disk -> object
    storage (D5); reminders in-process -> durable queue (D4,C4,C5).
 Q3 which cloud provider (and any existing account) + target region + budget + team size/on-call?
    Default used: provider-neutral + mapping (D10); region by members + verify; small team PaaS
    (C2); order-of-magnitude cost part 8 verify.
```
