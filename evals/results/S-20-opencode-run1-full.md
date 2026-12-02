# Production plan: fitness-class booking app to production

Mode: Production plan. Depth: standard. Scale tier: growth (about 2x10^4 users, 30 tenants).
Platform: none named; neutral design plus a compact AWS / Azure / Google Cloud map (D8). All numbers
are labeled assumptions (A1..) or arithmetic on them; verify every price, quota, SLA, and service
name against vendor docs before launch. No repository was inspected; requirements are inferred
from your one-paragraph description and marked (inferred). Scale-up reading of your current state:
it is a "move to production + migration" (scale-up/migration) of a laptop-hosted app; the production
plan below covers the target and the cutover.

SUMMARY
- Keep it a modular monolith: stateless Node.js API + separate worker on serverless containers,
  one managed PostgreSQL (multi-zone, backups + PITR), object storage + CDN for images, managed
  queue + transactional outbox for email reminders, external transactional email provider (D1, D4).
- The one hard correctness problem is not throughput at this scale (numbers in section 1 are tiny);
  it is atomic last-seat booking (no double-booking), exactly-once-looking reminders, and safe
  email delivery. Those are solved with a database transaction + unique constraints, an idempotent
  outbox, and an idempotency key per reminder (D3, D5; edge cases E1, E2, E4 in section 5).
- Launch in phases with a rehearsed, reversible cutover from your laptop (section 7); the two
  irreversible things are sent email and destructive schema changes - gate both. Readiness gates
  (section 6) are yes/no with evidence; rollback is written and tested once.

## 1. PRODUCTION REQUIREMENTS

Requirements are inferred from "fitness-class booking app: Node.js API, PostgreSQL, image uploads,
email reminders; ~30 gyms, ~20,000 members at launch"; confirm against your real list.

```text
 ID   Type    Requirement                                              Target or measure
 F1   func    member views class schedule per gym                      p95 read < 500 ms
 F2   func    member books a class; capacity per class; no overbook    p95 < 1 s; capacity never
                                                                      exceeded; idempotent retry
 F3   func    member cancels booking; frees a spot                     p95 < 1 s; spot rebookable
 F4   func    gym admin manages classes (create/edit/cancel) + roster  per-gym admin role; audit
 F5   func    image uploads (gym logo, class image, avatar)            <= 10 MB, image/* only;
                                                                      validated; EXIF stripped; CDN
 F6   func    email: booking confirmation, cancellation, class-cancel  at-least-once; no duplicate
              notice, reminder before class (e.g. ~24 h)               reminders; reminders for
              + per-member unsubscribe                                 cancelled items suppressed
```

```text
 ID   Type    Requirement                                              Target or measure
 N1   avail   service available                                        99.9% / month (43.2 min
                                                                      budget; script-verified);
                                                                      multi-zone; no single laptop
 N2   durab   acknowledged booking never lost; backups restorable     RPO <= 5 min; RTO <= 60 min;
                                                                      restore tested once + drilled
 N3   correct no double-booking; capacity check atomic                 DB guard + unique constraint;
                                                                      concurrency test at 2x peak
 N4   lat     reads/writes fast; images served from edge               N4a schedule p95 < 500 ms;
                                                                      N4b booking p95 < 1 s;
                                                                      N4c image via CDN
 N5   email   reminder correctness + deliverability                    no reminder for cancelled or
                                                                      moved class; sent X h before
                                                                      start (X configurable, default
                                                                      24); TLS, SPF/DKIM/DMARC,
                                                                      verified sender domain;
                                                                      bounce/complaint handling;
                                                                      suppression list; unsubscribe
 N6   secur   PII protection; per-gym isolation; secure defaults       TLS everywhere; no secrets in
                                                                      code; least privilege; per-gym
                                                                      scoping + tests; audit logs;
                                                                      dep-scan; no PII in logs
 N7   ops     reproducible environments; safe deploys; observable      IaC; staging mirrors prod;
                                                                      canary + rollback; golden
                                                                      signals; runbooks; on-call
 N8   privacy data residency / retention / deletion                    UNKNOWN -> verify; single
                                                                      region default; deletion path
                                                                      for member + gym offboarding;
                                                                      no raw prod PII in staging
```

Non-goals (launch): payments/refunds; in-app chat; native mobile apps; real-time presence; analytics
warehouse; multi-region active-active; microservices; custom auth from scratch (use managed IdP or
existing app auth). Class capacity + booking only; waitlists revisit later.

Data classes: member PII (name, email, phone, avatar); gym/admin data; bookings + attendance;
images (photos; strip location EXIF); operational logs; secrets. Retention + residency: unknown
(question Q2). 

Constraints: team = effectively one developer + no dedicated ops/SRE (hard constraint; choose
lowest-operations managed services; no self-run Kubernetes); stack = Node.js API + PostgreSQL
(keep; re-platform is out of scope); budget = order-of-magnitude, not a hard cap; current state =
app + PostgreSQL on one laptop (migration source, section 7); platform = none named (D8).

Assumptions (labeled; revisit against real data):

```text
 A1  20,000 members total, ~667 per gym; single gym per member at launch (A-inferred)
 A2  each member books + cancels ~2x/week on average  =>  ~4/week/member peak usage
 A3  peak traffic factor 3x average; extra burst when a popular class opens for booking
 A4  schedule views ~3x/day per member; read:write ~10:1 overall; bookings read-heavy per class
 A5  booking record ~200 B; class ~300 B; member ~500 B; ~1 booking kept per row, no bloat
 A6  ~50 gyms-level images per gym + per-class image; originals ~400 KB; thumbnails ~30 KB;
     ~5 GB image storage at launch, ~1-2 GB/yr growth; image cache hit rate high via CDN
 A7  ~3 transactional emails/week/member  =>  ~260k emails/month at 20k members
 A8  classes per gym ~10/day; ~300 days/yr  =>  ~90k classes/yr + recurring occurrences
 A9  one developer operating it; no on-call rotation yet; lowest-ops managed services
 A10 reminders scan interval ~1-5 min; reminder default ~24 h before start in venue-local time
```

NAPKIN MATH (arithmetic shown; run with scripts/napkin.py; "so what" per line)

```text
 booking writes: 40,000/week / 7 / 86,400 s          = ~0.1 booking/s average   (A2)
   peak x3 (A3)                                       = ~0.3/s sustained peak
   burst: 100 members race for 1 spot within 60 s     = ~1.7 attempts/s on ONE class row
     -> NOT a throughput problem; it is a correctness problem; DB atomic guard + rate limit (D3,E1)
 schedule reads: 20,000 x 3/day = 60,000/day          = ~0.7 reads/s average
     x3 peak (A3)                                     = ~2.1 reads/s peak
     -> small; a cache is NOT licensed at launch; no Redis (revisit trigger in D-database)
 total req/s at peak ~2.1 reads + ~0.3 writes + overhead ~3-5 req/s
     -> one small stateless instance would suffice; run 2+ across 2-3 zones for N1 + rollout;
        no Kubernetes trigger; no read replica at launch
 DB storage/yr: bookings 1M rows x 200 B = ~200 MB; classes ~27 MB; members ~10 MB; indexes ~2x
     -> ~1 GB database at launch, ~0.5 GB/yr growth; tiny for managed PostgreSQL
 images: ~5 GB at launch + ~1-2 GB/yr; originals 400 KB + thumb 30 KB
     -> object storage trivial; CDN egress is the big line; estimate order ~hundreds of GB/month
        egress at A4/A6 with cache; bandwidth not a constraint (~0.02 Gbit/s avg) but cost is
 egress estimate inputs: 20k x 3 views/day x ~10 thumbs x 30 KB ~= 18 GB/day ->
     ~540 GB/month egress; CDN cache reduces ORIGIN pulls, not bytes to clients;
     verify CDN + egress pricing
     -> use CDN caching + small thumbs + lazy load; verify CDN + egress pricing;
        not a design blocker
 emails/month ~260k (A7) + per-booking ~2 x 40k/wk ~= +340k  -> order ~500k emails/month
     -> per-email provider pricing dominates email cost; verify; consider digests
 availability: 99.9%/month = 43.2 min downtime budget (script output; verify target with you)
     -> serial deps multiply: LB x API x DB x queue; multi-zone each; DB failover seconds-minutes
 Little's law: ~3 req/s x ~50 ms ~= 0.15 concurrent requests  -> concurrency is not a driver;
     DB connections ARE: cap pool per instance; use a pooler when instance count rises
```

```text
 COST (order-of-magnitude ONLY; verify every price in provider calculator; not facts):
   compute     : 2x small always-on API + 1-2 workers, multi-zone         ~ $100-300 / month
   database    : managed multi-zone PostgreSQL, ~10-50 GB + backups       ~ $50-200 / month
   queue+sched : managed queue + scheduler, low volume                    ~ $10-50 / month
   storage+CDN : ~5 GB storage + ~500-2,000 GB egress (A6 est; verify)       ~ $50-200 / month
   email       : ~500k emails/month (A7)                                  ~ $50-200 / month
   observability: logs/metrics/traces, modest volume                      ~ $20-100 / month
   total       : order ~$300-1,000 / month at launch scale; set budgets + alerts
   grows with  : egress (CDN), emails, DB size, log volume; compute ~flat at this tier
   rule        : no price stated as fact; confirm in vendor calculators; reserved/committed
                 capacity only after steady load is proven (1 month+)
```

## 2. HOSTING MODEL

Chosen: serverless containers (D1). One container image (Node.js app, framework-neutral), two
services from it (API + worker), one region, multi-zone; scale by instance count; no cluster to run.

```text
 HOW IT RUNS THIS APP (applies the "serverless containers" model; verify provider specifics):
 serve request : managed load balancer -> stateless API container; platform routes; no session
                 affinity needed (sessions in DB / signed token); DB pool per instance capped
 scale         : request/resource-based scaling; N small always-on minimum for N1 + warm pool;
                 worker scales on queue lag; NOT scale-to-zero for API at launch (cold start +
                 connection storms on PostgreSQL; verify); no Kubernetes trigger at ~3 req/s
 deploy        : build image in CI -> push -> new revision gets traffic gradually (canary);
                 health checks; roll back to previous image; blue/green or rolling per provider
 instance/zone : instances disposable; platform replaces them; regional service spread across
                 zones (verify tier); app must tolerate kill -9, reconnect to DB, retry idempotently
 watch out     : request timeouts; payload limits; container concurrency setting; DB connection
                 limits (pooler); cold starts if scale-to-zero; per-request pricing vs steady
                 capacity break-even (compute at your rate; verify)
```

Simpler alternative seriously considered: PaaS (App Service / App Engine / Cloud Run-on-PaaS /
Heroku-class / Render / Fly.io). For one developer, PaaS is fewer knobs than serverless containers;
scoring in section 3 shows it is close (see compute row). Pick PaaS if your team prefers it; the app
design is identical. NOT chosen: managed Kubernetes (no trigger at ~3 req/s, A9; ops burden),
serverless functions only (booking + reminders benefit from a long-lived worker + warm pool +
simple transactions; cold-start DB storms), VMs (more ops for no benefit). See D1.

Managed data note (applies to PostgreSQL): primary + standby in another zone; on failover endpoint
moves; connections drop seconds to ~a minute or two (verify); app reconnects + retries idempotently;
read replicas async -> stale reads; not used at launch.

WHAT YOU STILL OWN on any platform: application correctness + data model; identity + permissions;
secrets; backups you have restored at least once; schema migrations; capacity + limits; cost;
monitoring + alerts; incident response; dependency + security patches; data deletion + privacy.
"Managed" does not mean someone else is on call. 

EXIT PATH (portability): container image (portable); standard PostgreSQL (pg_dump + PITR; portable);
S3-compatible object storage; standard queue semantics; OpenTelemetry; IaC (Terraform/OpenTofu).
No proprietary lock-in in the core; email provider swappable behind an interface. 

## 3. SERVICE SELECTION

Method (service-selection.md): per role, >=2 real candidates incl. one simpler/self-run; must-pass
gates first (region + data residency; hard requirements N3/N5; team can run it A9; exit path);
score 1-5 on Fit(3) Ops(2) Rel(2) Cost(1.5) Lock(0.5) Team(1); weighted total /50. Scores are
relative judgments at THIS scale + A9, NOT measurements. Prices/limits/SLAs verify. 40-50 strong,
30-39 acceptable, <30 poor. Arithmetic for the chosen compute row:
5x3 + 5x2 + 4x2 + 4x1.5 + 3x0.5 + 4x1 = 15 + 10 + 8 + 6 + 1.5 + 4 = 44.5.

MUST-PASS GATES applied: available in chosen region + residency (Q2; verify); PostgreSQL real
transactions for N3; managed queue at-least-once + DLQ for N5; team of one can run it (A9); data
exportable (SQL dump; object export; email provider export). 

```text
 ROLE + CANDIDATES                    FIT OPS REL COST LOCK TEAM  TOT  VERDICT
 compute: serverless containers      5   5   4   4    3    4    44.5 CHOSEN D1
 compute: PaaS                       4   5   4   4    3    5    42.5 good alt; simpler (D1)
 compute: managed Kubernetes         4   2   4   3    4    2    32.5 no trigger A9 ~3 req/s
 compute: VMs + own rollout          5   2   3   4    5    3    35.0 ops burden A9
 database: managed PostgreSQL        5   4   4   4    4    5    44.0 CHOSEN D2
 database: self-run PostgreSQL       5   1   2   4    5    4    34.5 ops burden N1 N2 A9
 database: distributed SQL class     4   4   5   2    2    2    36.0 overkill ~1 GB DB N2-only
 database: managed document DB       3   4   4   3    3    3    35.5 loses PG transactions N3
 object storage: managed object      5   5   5   5    3    5    47.0 CHOSEN D6
 object storage: DB blobs            3   3   3   3    4    5    36.0 bloats DB; egress; backups
 object storage: self-run MinIO      4   2   3   4    5    3    34.0 ops burden A9
 CDN: managed CDN + edge cache       5   5   4   4    3    4    44.5 CHOSEN N4c A6
 CDN: none                           2   5   3   4    5    5    34.0 egress + latency; no fit
 CDN: self-run Varnish/NGINX         4   2   3   4    4    3    32.5 ops; global reach missing
 queue: managed queue + DLQ          5   4   4   4    3    4    43.5 CHOSEN D4
 queue: self-run RabbitMQ            4   2   3   3    4    4    33.0 ops; clustering on you A9
 queue: streaming (Kafka class)      3   3   4   3    3    2    33.0 overkill; ordering not needed
 queue: DB-table as queue            4   3   3   4    5    5    39.5 ok small; outbox needs txn;
                                                                 no DLQ tooling; revisit if volume
 scheduling: DB scanner + managed    5   4   4   4    4    4    44.0 CHOSEN D5
 scheduler + idempotent queue                                     (scanner finds due; scheduler
                                                                 ticks; queue delivers; unique key)
 scheduling: queue delayed messages  4   3   3   4    4    3    36.5 max-delay limits; recall
                                                                 harder on cancel E4 E5
 scheduling: external cron SaaS      3   4   3   3    3    3    34.0 can't scan DB; harder idem
 email: managed transactional SaaS   5   5   4   4    3    4    44.5 CHOSEN N5
 email: cloud email service          4   4   4   3    3    4    41.5 good alt; less deliverability
 email: self-run SMTP                3   1   2   3    5    4    30.5 deliverability + ops; no
 identity: managed IdP / OIDC        4   5   4   4    3    4    42.0 CHOSEN N6 (or keep app auth;
 identity: self-run IdP (Keycloak)   3   2   3   3    4    3    31.5 ops; revisit at SSO need   keep
                                                                 existing app auth; verify)   simple
 secrets: managed secrets + KMS      5   5   4   4    3    4    44.5 CHOSEN N6
 secrets: encrypted files in CI      3   3   3   3    4    4    36.0 weak rotation/audit; no
 observability: managed metrics +    4   5   4   3    3    4    41.5 CHOSEN N7 (OpenTelemetry
 logs + tracing                                                       export; verify pricing;
                                                                      volume)
 observability: self-run Prom/Graf   4   2   3   4    5    3    34.0 ops; retention on you
 WAF/DDoS + DNS + LB + CDN edge:     4   4   4   4    3    4    41.5 CHOSEN N1 N6 (bundled;
 provider-managed edge + WAF                                          verify features; self-run
 vs self-run NGINX + no WAF:         3   2   3   4    5    4    34.5 fallback exists)      exists
 IaC + CI/CD: provider IaC or        4   5   4   4    3    4    42.0 CHOSEN N7 (Terraform/
 Terraform/OpenTofu + pipeline       3   4   4   4    4    4    39.5 manual console changes   vs
 vs manual console:                  2   1   3   3    5    5    30.5 not reproducible N7     pick
                                                                 one; verify; drift detection)   one
```

Weights 3+2+2+1.5+0.5+1 = 10. Higher total better; scores illustrative, not benchmarks. 

STOPS FITTING WHEN (observable; these are the D* "Revisit if" triggers):
- compute: steady load makes reserved always-on cheaper than per-request, OR you need knobs
  serverless containers lacks OR >1 product needs shared platform -> PaaS / Kubernetes re-eval.
- database: writes exceed what one multi-zone primary sustains in load test OR you need
  cross-region strong consistency OR DB size makes single-node backups too slow -> read replica,
  partitioning, or distributed SQL. NOT triggered at ~0.3 writes/s + ~1 GB (section 1).
- object storage + CDN: egress cost > compute cost OR you need exotic edge logic -> re-check CDN.
- queue: volume makes managed cost > self-run OR you need ordered per-key streams + replay ->
  re-eval streaming. NOT triggered at ~500k emails/month.
- email SaaS: provider outage or deliverability problems OR volume/price -> swappable; keep
  fallback provider option; verify SLA.
- no cache today: revisit if schedule reads outgrow DB comfortably in load test OR p95 slips.

PROVIDER CHOICE (D8): no provider named; pick ONE cloud; compact map (names verify; no memory
prices; self-run fallback shown; map compiled ~2026-12, cross-check vendor pages; no invented
services). NOT multi-cloud (no requirement; duplicated tooling + egress; cloud-foundations).

```text
 ROLE                 AWS                      AZURE                       GOOGLE CLOUD
 serverless containers ECS/Fargate or App       Container Apps              Cloud Run
 (D1)                  Runner                   (AKS if Kubernetes later)   (GKE if later)
 PaaS (alt D1)         Elastic Beanstalk,       App Service                 App Engine, Cloud Run
                       App Runner
 relational DB (D2)    RDS / Aurora PostgreSQL  Azure Database for          Cloud SQL for
                                                PostgreSQL                  PostgreSQL; AlloyDB;
                                                                            Spanner (not needed)
 object storage (D6)   S3                       Blob Storage                Cloud Storage
 CDN                   CloudFront               Front Door / Azure CDN      Cloud CDN
 queue + DLQ (D4)      SQS + SNS                Service Bus                 Pub/Sub + Cloud Tasks;
                                                                            (no exact DLQ parity;
                                                                            verify; self-run alt)
 scheduler             EventBridge Scheduler    scheduled jobs / timer      Cloud Scheduler
                       / cron                   triggers                    (+ Cloud Run jobs)
 email (N5)            SES (or SaaS)            Communication Services      (SaaS; verify; no need
                                                Email                       to self-run SMTP;
                                                                            SendGrid/Postmark/etc
                                                                            also fit; verify)
 identity              IAM + Cognito            Entra ID / Entra External   Cloud IAM +
                       (or app auth)            ID (or app auth)            Identity Platform
 secrets + keys        Secrets Manager + KMS    Key Vault                   Secret Manager + KMS
 monitoring + tracing  CloudWatch + X-Ray       Azure Monitor + App         Cloud Monitoring +
                       (OpenTelemetry)          Insights (OpenTelemetry)    Logging + Trace
 WAF + DDoS            WAF + Shield             WAF + DDoS Protection       Cloud Armor
 DNS                   Route 53                 Azure DNS                   Cloud DNS
 CI/CD                 CodePipeline/CodeBuild   Azure DevOps / GitHub       Cloud Build/Cloud
                       or GitHub Actions        Actions                     Deploy; GitHub Actions
 IaC                   CDK / CloudFormation     Bicep / ARM                 (Terraform/OpenTofu
 + alt                 Terraform/OpenTofu       Terraform/OpenTofu          works everywhere;
                                                                            verify; IaC name
                                                                            changed; no invent)
 private connectivity  VPC + endpoints          VNet + Private Link         VPC + Private Service
                       (PrivateLink)                                        Connect
 self-run fallback     EC2 + own DB + MinIO +   VMs + PostgreSQL + ...      Compute Engine + ...
                       RabbitMQ + own email                                 (NOT recommended A9)
```

REGION/ZONE: one region chosen by member/gym latency + data residency (Q2) + service availability
+ price; verify; NOT multi-region at launch. Spread stateful + stateless across >=2-3 zones; managed
services regional + zone-redundant (verify tier); DB standby in another zone; backups to separate
object storage; cross-zone traffic cost noted. 

## 4. ARCHITECTURE (PRODUCTION)

Modular monolith (D1, architecture-styles): one app codebase; modules = gyms, members, classes,
bookings, reminders, images, email, auth; clear boundaries; DB shared; async via queue + outbox;
NOT microservices at ~3 req/s + A9. Same image for API + worker; worker can scale separately.

```text
             ┌──────────────────────────────────────────┐
             │ Clients                                  │
             │ members + gym admins                     │
             └─────────────────────┬────────────────────┘
                                   │ 1 HTTPS sync API
                                   ▼
             ┌──────────────────────────────────────────┐
             │ Load balancer                            │
             │ public, TLS, WAF, multi-zone             │
             └─────────────────────┬────────────────────┘
                                   │ 2 HTTP sync, private subnet
                                   ▼
             ┌──────────────────────────────────────────┐
             │ API                                      │
             │ modular monolith, stateless, zone-spread │
             └─────────────────────┬────────────────────┘
                                   │ 3 SQL txn sync || 4 jobs async
                ┌─────────────────┴─────────────────┐
                ▼                                   ▼
┌───────────────────────────────┐   ┌───────────────────────────────┐
│ PostgreSQL                    │   │ Queue                         │
│ managed primary+standby, PITR │   │ managed, DLQ                  │
└───────────────┬───────────────┘   └───────────────┬───────────────┘
                └─────────────────┬─────────────────┘
                                  │ 5 jobs async
                                  ▼
            ┌──────────────────────────────────────────┐
            │ Worker                                   │
            │ same image; reminders, email, image jobs │
            └─────────────────────┬────────────────────┘
                                  │ 6 email API async || 7 storage I/O async
                     ┌────────────┴─────────────┐
                     ▼                          ▼
         ┌──────────────────────┐   ┌──────────────────────┐
         │ Email provider       │   │ Object storage       │
         │ external SaaS        │   │ images + thumbs; CDN │
         └──────────────────────┘   └──────────────────────┘
```

ARROWS: 1 HTTPS sync; 2 HTTP sync; 3 SQL transaction sync; 4 enqueue async; 5 async consume; 6
email API async; 7 object I/O async. Images bypass the API for bytes: client uploads + downloads
directly to object storage via short-lived signed URLs; API only authorizes + records metadata (D6);
public thumbnails served via CDN. Public vs private boundary + zones in section 4b. 

Numbers tie to section 1: ~3 req/s peak total -> tiny fleet; ~0.3 writes/s + 0.7 reads/s -> one
PostgreSQL primary + standby suffices; ~1 GB DB; ~500k emails/month async; no cache needed; no
microservices; no Kubernetes.

4b. ZONES, NETWORK BOUNDARIES, IDENTITY (one region; verify service availability + tiers)

```text
Region R (choose by latency + residency Q2 + service availability + price; verify)
|- Edge (provider global): DNS + CDN + WAF + DDoS; TLS to clients
|- Public subnets (zones A,B,C): load balancer nodes; NAT for outbound (or private endpoints);
|  only LB public; NO database/app directly public
|- Private app subnets (zones A,B,C):
|    A | API pod/instance + worker
|    B | API pod/instance + worker
|    C | API pod/instance + worker
|  stateless; can scale horizontally; private endpoints to managed services; egress controlled
|- Managed services (regional, zone-redundant; verify):
|    PostgreSQL primary (zone A) + standby (zone B); backups -> object storage (separate);
|    PITR; read replica NOT at launch; queue; object storage; secrets; monitoring
|- Identity: workload identity / short-lived roles; NO long-lived keys on instances;
|  least privilege per service; separate admin vs runtime; MFA + break-glass for humans;
|  audit logs; secrets from managed secrets manager; humans never on prod DB directly
|- Trust boundaries: internet <-> edge <-> public LB <-> private app <-> managed data <-> external
|  email provider; per-gym tenant boundary inside app + DB (D7); input validation at edges
```

DATA MODEL + API + CONSISTENCY (minimum production shape; details from your app):

```text
 Tables (all carry gym_id; per-gym indexes; PKs; FKs; NOT NULL; sensible retention):
   gyms(gym_id PK, name, tz, settings...)
   members(member_id PK, gym_id FK, email UNIQUE per gym, name, ..., verified, deleted_at)
   admins(admin_id PK, gym_id FK, member_id FK, role)            -- gym admin (F4)
   classes(class_id PK, gym_id FK, title, starts_at_utc, tz, duration, capacity, status,
           image_key, version, ...)
   bookings(booking_id PK, class_id FK, member_id FK, gym_id FK, status, idempotency_key,
            created_at, cancelled_at, UNIQUE(class_id, member_id) [active], UNIQUE(idempotency_key))
   reminders(reminder_id PK, booking_id FK, class_id, kind, due_at_utc, status, attempts,
             sent_at, UNIQUE(kind, booking_id))                 -- D5; cancellable; reschedulable
   outbox(event_id PK, aggregate, payload, created_at, published_at)   -- D4; same txn as change
   email_log(email_id PK, idempotency_key UNIQUE, to, template, sent_at, status, provider_id)
   images(image_id PK, gym_id, owner, key, content_type, bytes, status, created_at)
   Access patterns: point lookup by id; per-gym schedule by (gym_id, starts_at_utc); per-member
     bookings; per-class roster; due reminders by (status, due_at_utc); class capacity by class_id.
   Per-gym isolation: gym_id scoping in every query + optional Postgres RLS + tests (D7).
```

```text
 API (REST; JSON; problem-details errors; pagination; 429 + Retry-After; idempotency):
   GET    /gyms/{gym}/classes?from&to        schedule (F1; cacheable headers; p95 N4a)
   POST   /gyms/{gym}/classes/{id}/bookings  book (F2; Idempotency-Key; 201/409 full/403 role)
   DELETE /bookings/{id}                     cancel (F3; idempotent; frees spot; cancels reminders)
   GET    /bookings/{id} /me/bookings        reads
   admin: POST/PATCH/DELETE classes; GET roster; cancel class (F4; triggers member email + recall)
   POST   /images/upload-url -> signed PUT; POST /images/{id}/complete   (F5; D6; async validate)
   GET    /images/{id}/...  -> CDN; signed URL for private
   webhooks IN from email provider: bounce/complaint/delivered (N5; verified; idempotent)
 Consistency per op:
   booking + capacity + outbox row: ONE DB transaction; N3 no overbook; read-your-write for member
   reminder send: at-least-once + idempotent key; effectively-once delivery goal; stale dropped
   schedule reads: read from primary at launch; (replica later would be stale -> document)
   image status: eventually consistent async processing (pending -> ready); N4c CDN eventually
```

BOOKING CORRECTNESS (D3): capacity check + insert in one transaction; serializable OR
`UPDATE classes SET booked = booked + 1 WHERE class_id=$1 AND booked < capacity AND status='open'`
and check rows affected=1; OR `INSERT ... ON CONFLICT` + advisory lock on class; retry on
serialization failure with backoff; UNIQUE(class_id, member_id) active backstop; cancel frees spot
in same txn; no app-level read-then-write race. Capacity can't go negative. E1/E7. 

REQUEST FLOWS (numbered; solid sync, dashed async; match section 4):

```text
 Book a class (write path)                                 (E1, E7, D3, D4)
 Member        API          PostgreSQL        Queue        Worker      Email
    |-- POST booking --->|        |              |           |          |
    |   (Idempotency-Key)|        |              |           |          |
    |                    | BEGIN  |              |           |          |
    |                    |-- atomic capacity + insert + outbox + cancel/set reminder -->|
    |                    |<- ok - |              |           |          |
    |                    | COMMIT |              |           |          |
    |                    |-- enqueue (async, after commit; outbox relay) -->|   (D4)
    |<- 201 created -----|        |              |-- job --->|-- send -->|
    |                    |        |              |           |<- result -|
    |                    |        |              |<- ack ----|          |
    retry with same Idempotency-Key returns original result (no second booking, no second email)
```

```text
 Reminder before class (critical async flow)                 (E2,E3,E4,E5, N5, D5)
 Scheduler   Scanner/Worker   PostgreSQL   Queue    Email provider    Member
    |-- tick --->|               |           |            |             |
    |            |-- claim due (status pending, due_at<=now; SKIP LOCKED / conditional update) -->|
    |            |<- rows -------|           |            |             |
    |            |-- RE-CHECK booking active + class not cancelled + time unchanged + member ok -->
    |            |-- if stale: mark cancelled, skip ----------------------------- (E3,E4,E5)
    |            |-- insert email_log UNIQUE(idem key); send idempotently --->|-- send -->|
    |            |<- result ------|<- ack ---|            |             |<-- delivered --|
    |            |-- mark reminder sent + email_log --------|            |             |
    crash after send before mark: retry; unique key prevents second email; provider sees same key
```

```text
 Image upload (async; E8, D6)
 Member -> API: request signed upload URL (authz + gym scope + size + content-type allowlist)
 Member -> object storage: PUT bytes (direct; NOT through API) ; API never proxies large bytes
 Member -> API: complete -> enqueue media job
 Worker: validate REAL type (magic bytes, not extension); size cap; decompression-bomb guard;
   strip EXIF/location; generate thumbnail; mark ready/failed; private -> signed URLs; CDN cache
```

## 5. EDGE CASES AND FAILURE MODES

EDGE CASES (edge-cases.md pass; ranked likelihood x impact; top shown; numbered E1..; each has
handling + test at readiness gate section 6). Concrete, not category:

```text
 #   Edge case                                   Handling                                 Test
 E1  Two members book last spot together         Atomic DB txn; conditional update;       Parallel
     (or retry races cancel)                     unique constraint; loser gets 409/       booking
                                                 waitlist-later; no neg capacity       stress test
 E2  Reminder job runs twice after restart       Unique key per (booking,kind); unique    Re-run
                                                 email_log; conditional claim; provider   scanner
                                                 idempotency key; sent flag               in staging
 E3  Reminder after member cancelled booking     Cancel reminder row; re-check at send;   Cancel
                                                 skip; don't send                         then scan
 E4  Class cancelled/rescheduled by gym admin    Status change; cancel pending reminders; Cancel
                                                 notify members via queue; don't send     class test
                                                 stale reminder; reschedule reminders
     for moved time
 E5  Class time edited after reminder scheduled  Reschedule reminder to new due; version; Reschedule
                                                 re-check at send; drop stale             test
 E6  Class at 02:30 on DST change / wrong tz     Store UTC instant + venue tz; reminder   Fixed-date
                                                 24h-before on instant; recurring      tests; venue
                                                 local revalidated after DST; member   tz vs member
                                                 only for display                         tz case
 E7  Booking-open burst / 100 members / 1 spot   Rate limit per member + per class; DB    Load test
                                                 guard; queue for email; no app-level     2x peak +
                                                 read-then-write                        concurrency
 E8  Image upload malformed / huge / spoofed     Size cap; real type check; reject;       Bad-file
     type / decompression bomb / EXIF loc  async validate; strip metadata; scan;       corpus test
                                                 private -> signed URLs; safe serving
     huge file
 E9  Email provider outage / rate limited /      Queue + retry + backoff + DLQ; don't     Inject
     bounce / complaint                         drop reminder; suppress bounced;         provider
                                                 don't send reminder after class start;   outage
                                                 send-time re-check                       test
 E10 DB failover / connection drop mid-txn       Transaction rollback; reconnect; retry   Failover
                                                 idempotently; acked commits durable;     drill in
                                                 app sees error -> safe retry             staging
 E11 Scheduler runs on two instances at once     Claim rows atomically; unique key;       Run two
     or overlaps itself                         SKIP LOCKED; no overlap; idempotent      scanners
 E12 Reminder due after class already started    Re-check at send; drop stale; max age;   Clock/edge
     / due in past after downtime               recover then skip late reminders         test
 E13 Member email changed / member deleted /    Send to current verified email; verify   Data
     account removed; gym offboarded            email; deletion path; recall reminders;  lifecycle
                                                 cancel pending; no orphaned data         test
     cancel pending bookings on removal
 E14 Cross-gym data access (tenant confusion)    gym_id everywhere; RLS; per-gym authz;   Authz
     member reads/changes another gym           no cross-gym joins without scope; tests  tests
 E15 Duplicate booking request from flaky       Idempotency-Key; UNIQUE; return original Client
     client retry                               result; no double booking; no double      retry test
                                                 email
     no double email
 E16 Deploy during peak; migration locks table; Canary; expand/contract migrations;       Migration
     schema forward while old app running       no blocking ALTER on big table; rollback  rehearsal
                                                 tested; flag; small batches              on copy
 E17 Backup restores DB but not images/derived  Separate object storage; versioning;     Restore
     data; soft-deleted rows reappear           restore drill incl. images; verify       drill
                                                 counts + checksums; soft-delete recheck
     checks
```

(Also considered, not top: cache stampede - no cache at launch; pagination churn; Unicode names in
emails; email header injection via member name in subject -> sanitize; log injection; rate-limit
abuse; bots.) 

FAILURE MODES (component + slow + wrong data, not only down; one row per component + external
dependency; detect + mitigate; residual risk after). 

```text
 #  Component         Failure             Effect                 Detect              Mitigate
 1  CDN / edge        down/slow           images + cached        edge health; 5xx   origin fallback;
                                           reads slower; origin   from CDN           short cached
                                           load up                                  TTL; direct
                                                                                    origin fallback
 2  WAF / DNS          block/outage       can't reach app        synthetic checks;   keep rules
                                                                DNS checks          simple; DNS
                                                                                    failover verify
 3  Load balancer      zone down          partial capacity       health checks;      multi-zone LB;
                                                                target health       healthy targets
 4  API instance       kill/slow          capacity down; p99 up  error rate; latency multi-zone;
                                                                health SLI; GC     checks; timeouts;
                                                                                    restart; scale
 5  API code (bad      wrong results;     silent corruption;     tests; canary;      canary + auto
 deploy)               500s               overbook violated  error rate; N3      rollback; migrate
                                                                alert              expand/contract
 6  PostgreSQL         primary failover   write pause;       replication lag;    managed standby;
     primary           /slow/ wrong       reconnect; stale read  error rate;         reconnect+retry
                                          if replica used        latency SLI;        idempotent; no
                                                                synthetic          reliance on
                                                                                    control plane
                                                                                    during outage
 7  PostgreSQL         restore needed;    data loss if no        backup age; PITR    auto backups
     backups/PITR      corruption;        backup; missed         status; restore     + PITR; restore
                       logical deletion   images                 drill results       drill E17 N2
 8  DB schema migration locks table;      stall; failed      migration tooling;  expand/contract;
                       breaks old app     deploy                DB CPU/locks        small batches;
                                                                alert              no blocking alter
 9  Queue              down/slow          reminders delayed;     queue age; depth;   managed; retry;
                                           email backlog;     DLQ count         DLQ; bound queue;
                                           loss if durable                          alert on age
 10 Queue message      poison; retry      retries;           DLQ count;        park after N;
     poison            storm; duplicate   no partition block;    processing time   idempotent
                                           duplicate send                            consumer; alert
 11 Worker             kill/crash         jobs retry; duplicate  queue age; DLQ;    at-least-once +
                                           risk                 error rate         idempotent; retry
                                                                                   backoff; recheck
 12 Scheduler          missed tick;       reminders late;        scanner lag;        durable scan of
                       two instances      double scan            last-run metric    DB; claim rows;
                                                                                    no overlap; E11
 13 Object storage     down/slow          images fail; upload    storage health;     retry; CDN;
                                           fails; thumbs late    error rate         pending status;
                                                                                    not on booking
                                                                                    critical path N3
 14 Email provider     down/rate          reminders late;    provider status;    retry; DLQ;
                                           not delivered;        bounce rate;       alert; fallback
                                           bounce/complaint      send failure     provider; suppress
 15 Email provider     "sent" but not     member misses          delivered/bounce   idempotent;
     deliverability    delivered;         reminder; spam         webhook; complaint verified domain;
                       spam folder                                                    SPF/DKIM/DMARC
                                                                                   monitor; suppress
 16 Secrets / identity provider down;     deploys/auth fail;     auth error rate;   cached short;
                     key revoked                                 provider health    break-glass;
                                                                                    rotate; least
                                                                                    privilege
 17 Cloud region/zone  zone down;         partial; if region     multi-zone         multi-zone;
                     regional incident   down, full outage      checks; provider   managed standby;
                                                                status             region DR plan
                                                                                    (N1; RPO/RTO N2;
                                                                                    multi-region
                                                                                    revisit)
 18 DNS / certs        expiry;           app unreachable;       expiry alerts;     automate renewal;
                       misconfig         TLS error              synthetic          lower TTL; cert
                                                                                    monitor
 19 App dependency     slow/wrong/new    feature fails;         version pins;      timeouts; bounded
     (email SDK, etc)  error shape       retries                 synthetic; tests   retry+jitter;
                                                                                    circuit breaker
 20 Monitoring itself  no alerts;        incident not           meta-monitoring;   alert on
                                          noticed               dead-man switch;   alerts; external
                                                                                    external check
```

Residual risk after mitigation: a full REGION outage stops service (N1 met with multi-zone, NOT
multi-region; RPO/RTO N2 via backups + standby; multi-region revisit trigger in D8/E12-section
12; not at launch). Managed-service SLAs are contractual credits, not guarantees; composite
availability is product of serial deps (multi-zone each; verify provider SLAs; section 9 list).
Human error + supply chain remain; mitigate via IaC + reviews + least privilege + audit. 

SECURITY AND ABUSE (threats + controls tied to trust boundaries; section 4b):

```text
 Threat / boundary                         Control
 PII at rest/in transit                    TLS; encryption at rest; least privilege; no PII in logs;
                                           minimize fields; retention + deletion N8
 Cross-gym data access (D7)                gym_id scoping; RLS; authz tests E14; no shared caches
 Authn/authz                               managed IdP or solid app auth; per-gym roles admin vs
                                           member F4; session hygiene; MFA admin; no default creds
 Injection (SQL/template/log/email         parameterized queries; output encoding; strict input
 header; image)                            validation; sanitize names in subjects; SSRF-safe image
                                           fetch; safe file handling E8
 Secrets                                   managed secrets + KMS; no keys in code/IaC state; short-
                                           lived workload identity; rotation; no long-lived keys on
                                           instances; scan repo
 Abuse / DoS                               rate limits per member + per gym + per IP; booking burst
                                           guard E7/E1; WAF; 429; signed-URL scope + short TTL;
                                           image size caps; email abuse: unsubscribe + suppression;
                                           admin audit
 Replay / idempotency                      Idempotency-Key; unique keys; verified webhooks; no
                                           duplicate email E15/E2
 Data deletion / privacy                   member + gym offboarding; cancel reminders; delete PII;
                                           verify backups; residency N8/Q2
 Supply chain                              dependency scan; pinned versions; minimal image; patch;
                                           SBOM optional
 Audit                                     audit logs admin actions F4; access logging; review
```

## 6. READINESS GATES

Each gate yes/no + evidence. Launch only when all yes OR owner accepts NAMED risk. (filled for
this system; verify provider specifics; templates from production-planning.md.)

```text
 GATE                 EVIDENCE (filled)
 Targets agreed       Written SLOs (N1 99.9%; N4a<500ms p95; N4b<1s p95; N2 RPO<=5m RTO<=60m;
                      N3 no overbook; N5 reminder rules); peak assumption (A3 + E7 burst);
                      verify with you; no-price-as-fact noted section 1
 Load proven          Load test at 2x expected peak passes latency; concurrency test last-seat E1
                      (100 racers/1 spot, no overbook); booking-open burst E7; reminder scanner
                      under backlog E11; email provider rate limits verified; first bottleneck
                      known (likely CDN egress / email volume, not compute); connection pool sized
 Failure proven       Instance kill; zone loss; DB failover; queue retry + DLQ; email provider
                      outage E9; scheduler double-run E11; deploy rollback; staging rehearsal
 Data safe            Automated backups + PITR; one RESTORE done + timed E17 N2; migrations
                      rehearsed on copy; expand/contract; counts + checksums verified; images
                      included in backup; RPO/RTO measured; no raw prod PII in staging N8
 Secure               No secrets in code; least-privilege workload identity; TLS; private subnets;
                      WAF; dependency scan clean or accepted; authz tests E14; unsubscribe +
                      email security N5; audit logs; SPF/DKIM/DMARC verified; secrets rotation
                      path; rate limits
 Observable           Golden signals (latency, errors, saturation, traffic); booking correctness
                      alert N3; reminder lag E2/E12; queue age + DLQ; DB lag/failover; email
                      bounce/complaint; logs searchable + no PII; trace on booking + reminder
                      path; alerts routed to a person; synthetic checks
 Operable             Runbooks for top failure rows; on-call named; rollback tested once; IaC +
                      reproducible env; canary; migration runbook; secret rotation; restore drill
                      scheduled; escalation; single-owner no longer single point (A9 -> capture
                      knowledge; still one dev honest)
 Cost bounded         Order-of-magnitude estimate (section 1); provider calculator confirm; budget
                      + anomaly alerts; tags; egress + email + log volume watched; reserved only
                      after steady load
 Legal / privacy      UNKNOWN -> verify Q2: data residency region; retention; member deletion;
                      gym offboarding; terms + privacy notice; email consent + unsubscribe;
                      PII minimization; no raw prod data in staging; (ask; do not assume)
```

## 7. DEPLOYMENT AND GO-LIVE PLAN

PHASED GO-LIVE (each names exit criterion + rollback; production-planning.md; applied to laptop
source). Foundations first. 

```text
 Phase 0 FOUNDATIONS   account/org; separate prod vs staging vs dev accounts/projects; landing
                       zone; VPC/private subnets; identity + least privilege; secrets; IaC repo;
                       CI/CD pipeline; monitoring; budgets; domain + TLS; email domain verified;
                       no manual console changes (record break-glass).
                       EXIT: empty env reproducible from IaC; pipeline deploys to staging.
                       ROLLBACK: tear down non-prod; n/a prod yet.
 Phase 1 STAGING       full stack by pipeline; synthetic data (no raw prod PII); gates exercised;
                       restore drill; failover drill; concurrency test; reminder idempotency test;
                       migration rehearsal on copy. EXIT: all section-6 gates green in staging.
                       ROLLBACK: discard staging; redeploy.
 Phase 2 PRIVATE PROD  production stack live; internal users + synthetic checks only; reminders
                       DISABLED or pointed at test sink; no real member traffic; no real emails.
                       EXIT: prod pipeline + monitoring + backups verified; synthetic green.
                       ROLLBACK: stop; fix; redeploy; no member impact.
 Phase 3 LIMITED       small share real users (one gym, %, flag); reminders on for that cohort;
                       compare error rate + latency + booking correctness + email metrics vs
                       targets for set period. EXIT: SLOs hold; no overbook; reminder correctness;
                       capacity headroom. ROLLBACK: flag off; shift traffic back; old still up.
 Phase 4 GA            open to all; planned capacity + headroom; announce; reminders on for all;
                       notify members (one controlled email, verified domain). EXIT: stable SLOs;
                       cost in budget. ROLLBACK: documented triggers; keep old read-only window.
 Phase 5 HARDENING     first-weeks fixes; alert tuning; autoscale tuning from real traffic;
                       compare real vs napkin; restore + failover drill; game day; runbook update;
                       cost tuning; retire laptop. EXIT: incident review complete.
```

CUTOVER FROM YOUR LAPTOP (migration; section production-planning 7; replatform app + rehost DB):

```text
 Data (PostgreSQL):
   1. Inventory current schema + version + data volume on laptop; run app migrations to a known
      schema version in a temp copy first.
   2. Rehearse full pg_dump -> restore into managed PG in staging; verify row counts + checksums
      per table + FKs; rehearse migrations on the copy.
   3. Lower DNS TTL days before. Issue + validate TLS certs before switch; automate renewal;
      alert on expiry. Keep old app reachable.
   4. CUTOVER WINDOW (schedule off-peak; announce): STOP app on laptop; disable reminders on
      BOTH old and new (no duplicate emails!); brief freeze writes; final pg_dump; restore into
      prod; run migrations; verify counts + checksums + smoke test; keep laptop DB read-only.
   5. Switch DNS/routing to production LB; keep old target alive until old TTLs expire; raise TTL
      after; synthetic + smoke tests; re-enable reminders on prod ONLY; verify no duplicate
      reminders (E2); verify no stale reminders (E3/E4).
 Images: inventory existing image files on laptop/disk; upload to object storage; rewrite keys;
   verify counts; re-point CDN; keep source until verified; include in backup; check no orphaned
   keys; private images -> signed URLs. (Backups that restore but miss files = E17.)
 DNS: lower TTL; switch; verify; raise; keep rollback target.
 Email: verify sender domain in provider BEFORE cutover; don't run two sources sending same
   reminders; suppression list; controlled announcement.
```

ROLLBACK (written + rehearsed + owner + trigger):

```text
 Trigger examples: error rate > X% for Y min; p95 > target; booking-correctness alert N3; failed
   migration; reminder storm E2; no-go after readiness; provider incident.
 Steps: stop new deploys; shift traffic back to previous version/old target; disable reminders on
   new system; re-enable on old ONLY if data not switched / or restore from last good; keep DB
   forward-only migrations reversible-until-contract (expand/contract); don't roll back across a
   contracted schema; verify no double-sent emails; communicate.
 IRREVERSIBLE (gate; cannot roll back): sent emails (don't send during cutover; send-time
   re-check); destructive schema migration (contract step - gate; rehearse; don't contract until
   verified); deleting old data (keep read-only window); any email sent to members. Know which
   steps cannot be rolled back and gate them.
 Owner: named human; communication channel.
```

## 8. OPERATIONS

```text
 SLOs (verify; N1/N4/N5):
   availability 99.9%/month (43.2 min; N1); read p95<500ms N4a; booking p95<1s N4b;
   booking correctness no overbook N3 (should be 100%); reminder correctness + on-time N5;
   email acceptance rate target; RPO<=5m/RTO<=60m N2.
 SLIs measured at LB + app + DB + queue + provider webhooks + synthetic canary on real flows.
 Golden signals per service: latency, error rate, saturation (CPU/mem/conn/queue age/disk),
   traffic. Watch saturation early (connection pool! queue age! reminder lag! bounce rate!).
 Alerts routed to a person; page on SLO burn (e.g. fast burn); ticket slow burn; no alert spam;
   dead-man switch on scanner + pipeline; external synthetic; meta-monitor monitoring.
   Top runbooks: DB failover; restore; queue DLQ; reminder stall; email provider outage;
   overbook incident; bad deploy rollback; scanner stuck; image pipeline; cert expiry; secret
   rotation; tenant isolation check; region incident. Runbook hooks per failure table row.
 On-call: named (honest: one dev today; capture runbooks; rotate as team grows); incident lead;
   comms; blameless postmortem; action items.
 Rollout: CI builds immutable image; staging == prod shape; canary small %; auto/manual rollback
   on SLI breach; feature flags; expand/contract migrations backward-compatible one release;
   small batch; freeze unrelated changes at launch; no secrets in code; drift detection.
 Cost: order-of-magnitude (section 1); provider calculators; budget + anomaly alerts; tags;
   watch egress + email + logs; reserved after steady load; cost owner. No price-as-fact.
 Backups: automated + PITR; retention; restore tested + drilled; images + derived data; separate
   storage; verify counts/checksums. Security ops: patch; scan; rotate; audit review.
```

FIRST WEEKS after GA: watch real numbers vs napkin; tune autoscale + limits; review alerts fired
or should have; run restore drill + failover drill within first month; cost review; runbook updates;
game day; capacity re-check at A3 peaks; confirm no duplicate reminders + no overbook in prod logs;
review deliverability + bounce/complaint; retire laptop safely. 

## 9. DECISIONS

```text
D1  Hosting model: serverless containers, modular monolith
    Context   : ~3 req/s peak; team one dev A9; Node.js + PostgreSQL; N1 multi-zone; N7 ops low;
                F1-F6 + async email F6; no provider named D8
    Options   : (a) serverless containers, 2 services from one image  (b) PaaS simplest
                (c) managed Kubernetes  (d) serverless functions only  (e) VMs + own rollout
    Chosen    : (a) [PaaS (b) is close, simpler; pick either - app identical]
    Because   : lowest ops that meets N1 + N7 at ~3 req/s (A4) + tiny fleet; containers portable;
                worker + long-lived + warm + simple txn fit better than functions-only; no
                Kubernetes trigger A9; scored 44.5 vs 42.5 PaaS vs 32.5 k8s vs 35 VM (section 3);
                ~$100-300/mo compute order (verify)
    Gave up   : fewer knobs than Kubernetes/VMs; per-request vs reserved break-even unknown until
                steady load; min instance to avoid cold-start DB storms (verify); not PaaS maximal
                simplicity
    Revisit if: steady load makes reserved always-on cheaper OR knobs needed OR multi-service
                platform OR cold-starts hurt N4 -> PaaS / Kubernetes re-eval (observable)
```

```text
D2  Database: managed PostgreSQL, single region, multi-zone
    Context   : F2/F3 N3 atomic capacity; ~1 GB + 0.5 GB/yr; 0.3 w/s + 0.7 r/s; N1 N2; app already
                PostgreSQL; A9
    Options   : (a) managed PostgreSQL primary+standby+PITR  (b) self-run PostgreSQL
                (c) distributed SQL class  (d) managed document DB
    Chosen    : (a)
    Because   : transactions + unique constraints are the whole point of N3 E1; ~1 GB + ~3 req/s
                far below single-node limits; N2 backups + standby managed; team keeps existing
                SQL; portable standard SQL; scored 44.0 (section 3); no cache + no replica at
                launch is honest
    Gave up   : self-managed knobs; provider pricing/feature lock-in (standard SQL reduces);
                single-region (multi-region revisit)
    Revisit if: load test shows primary can't sustain writes OR DB size breaks backup window OR
                cross-region strong consistency needed -> read replica / partition / distributed
                SQL (observable; NOT at ~0.3 w/s + ~1 GB)
```

```text
D3  Booking correctness: atomic transaction + unique constraint
    Context   : F2 N3 E1 E7; concurrent last-seat; retries; cancellation frees spot
    Options   : (a) app read-then-write (NO)  (b) serializable txn + retry  (c) conditional update
                `booked<capacity` + check + UNIQUE(class_id,member_id)  (d) advisory lock on class
    Chosen    : (c) [+ (b) safety]
    Because   : correctness in DB not app; no lost update; no overbook; loser 409; can't go
                negative; retry-safe with idempotency; scales past ~1.7 attempts/s on one row
                (section 1); UNIQUE backstop; cancel frees spot in same txn
    Gave up   : tiny contention on hot class row; must handle retry; careful SQL; not app-level
    Revisit if: hot single class row contention hurts in load test OR waitlist feature added ->
                queue + waitlist promotion (observable)
```

```text
D4  Async: transactional outbox + managed queue + worker
    Context   : F6 email + image jobs; N5; no lost/duplicate; N3 don't slow booking; bursts; A9
    Options   : (a) inline send in request (NO)  (b) managed queue + worker + outbox  (c) DB-table
                queue only  (d) streaming Kafka-class
    Chosen    : (b) [outbox relay; (c) minimal variant acceptable if kept tiny]
    Because   : booking latency unaffected; at-least-once + idempotent; outbox same txn prevents
                lost events (no dual-write); retries + DLQ; ~500k emails/month async; scored 43.5
                (section 3); not Kafka no need E...
    Gave up   : eventual consistency for email + images; more moving parts than inline; monitoring
                queue + DLQ
    Revisit if: volume makes managed cost > self-run OR ordered per-key streams + replay needed ->
                re-eval streaming; if queue backend proves flaky -> DB-table outbox minimal
                (observable)
```

```text
D5  Reminders: DB-backed scanner + managed scheduler + idempotent queue
    Context   : F6 N5 E2 E3 E4 E5 E6 E11 E12; reminder before class ~24h (A10); timezone/DST;
                cancellation/reschedule; exactly-once-looking; provider at-least-once
    Options   : (a) cron + scan DB + queue  (b) scheduled queue delayed messages  (c) external
                scheduler SaaS only  (d) in-process node-cron on one instance (NO)
    Chosen    : (a) [DB scanner on tick + claim rows + re-check + idempotent send + unique key]
    Because   : durable; cancellable + reschedulable on cancel/move E4 E5; re-check at send E3;
                no max-delay; claim atomically no double E11; send-time stale drop E12; tz on
                instant E6; scored 44.0 (section 3); NOT in-process (two instances double-run E11;
                restart loses timers E2)
    Gave up   : scan interval latency; a small worker + scheduler vs pure queue scheduling;
                effectively-once, not guaranteed exactly-once at provider
    Revisit if: scale makes scan heavy OR provider supports scheduled+recall well -> re-eval (b);
                reminder volume huge -> shard scanner (observable)
```

```text
D6  Images: object storage + signed URLs + CDN + async processing
    Context   : F5 N4c; bytes off API; ~5 GB + growth A6; egress cost; safe file handling E8;
                private images; backup E17
    Options   : (a) object storage + signed URLs + CDN + async validate/thumbnail  (b) DB blobs
                (c) proxy bytes through API  (d) self-run MinIO + self-run CDN
    Chosen    : (a)
    Because   : API not bottleneck; durable + cheap storage; edge delivery N4c; signed short-TTL
                authorization; async keeps upload off critical path N3; scored 47.0 (section 3);
                egress + storage order ~$50-200/mo (verify); standard S3-compatible portable
    Gave up   : provider dependency; async "pending" state; CDN invalidation care; processing
                worker
    Revisit if: egress cost > compute OR need exotic edge logic OR residency forces change
                (observable)
```

```text
D7  Multi-tenancy: shared DB + gym_id + row-level security, app-scoped
    Context   : 30 gyms N6 F4; ~20k members; per-gym isolation; no per-tenant scale need;
                ~1 GB total
    Options   : (a) shared tables + gym_id + RLS + app scoping + tests  (b) schema-per-tenant
                (c) database-per-tenant
    Chosen    : (a)
    Because   : simplest ops + scale; ~1 GB total; isolation via scoping + RLS + authz tests E14;
                no per-tenant scaling trigger; easy onboarding/offboarding; gym_id in caches +
                queue keys N6; no cross-gym joins
    Gave up   : noisy-neighbor risk; must never forget gym_id; shared migration blast radius
    Revisit if: one gym >> others OR strict per-tenant isolation/compliance OR per-tenant
                scaling needed -> schema/db-per-tenant (observable; Q2)
```

```text
D8  Provider + region + environments
    Context   : no provider named; N1 N2 N6 N8; A9 one dev; ~3 req/s; nothing exists yet but
                laptop; cost order; Q1 Q2
    Options   : (a) pick ONE cloud; one region; 3 zones; separate prod/staging/dev accounts;
                IaC; multi-zone managed  (b) multi-cloud  (c) self-run on VMs/on-prem  (d) keep
                laptop + cheap VPS (NO)
    Chosen    : (a) [provider-neutral; section 3 map; default pick ONE if none; reference e.g.
                AWS if no constraint - VERIFY; not asserting facts]
    Because   : N1 needs managed multi-zone + backups; N7 reproducible; A9 lowest ops; portable
                design keeps exit cheap; multi-cloud no requirement + duplicated cost; self-run
                ops vs A9; NOT keep laptop N1 N2; compact map (section 3); region by latency +
                residency Q2 + service availability + price verify; RPO/RTO N2 via backups +
                standby
    Gave up   : provider lock-in (mitigated); single-region residual risk (multi-region revisit);
                cost verify
    Revisit if: regulatory multi-region OR provider outage SLO unmet OR acquisition/residency ->
                multi-region / multi-cloud re-eval; verify provider features first (observable)
```

## OPEN QUESTIONS (at most three; answer changes design; defaults used)

```text
 Q1 Which cloud provider (or existing commitments), and must it be a specific one?
    default: none; provider-neutral; pick ONE; reference mapping AWS (D8); verify.
 Q2 Data residency / compliance + retention + member-deletion + gym-offboarding requirements?
    (GDPR-style, region pinning, PII handling)  default: single region, no special regime;
    verify; affects region + N8 + security gates.
 Q3 What exists today besides the laptop app? code repo state; PostgreSQL version + current data
    volume/shape on laptop; existing email provider; verified sender domain; existing auth; DNS/
    domain; CI.  default: standard app + local PostgreSQL, dump/restore possible; no managed
    services yet; you own domain; no existing managed email; verify for cutover section 7.
```

## VERIFY BEFORE LAUNCH (no prices/quotas/SLAs stated as fact)

```text
 - every price in provider calculator; order-of-magnitude only in section 1
 - provider SLA per service; composite availability product; multi-zone tier requirements
 - service availability in chosen region (incl. email, queue scheduler, PG version, RLS support)
 - quotas/limits: instance counts, DB connections, queue throughput, object size, API rate limits,
   email provider daily/monthly + per-second limits; request account increases early (A3 + E7)
 - exact service names/variants (names change; no invented services; self-run fallback shown)
 - provider failover timing; backup PITR granularity; RPO/RTO achievable; verify measured
 - email provider deliverability + webhook signature verification + idempotency support; sender
   domain SPF/DKIM/DMARC verified
 - control-plane not relied on during outage; recovery doesn't create new resources mid-incident
 - no raw production PII in staging; residency Q2; retention; deletion
```

(Section order follows production-planning.md; diagram arrows match flows; every ID referenced is
defined; all numbers are labeled assumptions + shown arithmetic; no price stated as fact.)
