<!-- scenario: S-20 | agent: opencode | variant: skill | run: 1
     date: 2026-12-02 | exit: 0 | seconds: 658 | skill: f3dd848 | model: seaglass-alpha-free
     prompt: We built a booking app for fitness classes: a Node.js API, PostgreSQL, image uploads, and email
reminders. It runs on one developer's laptop today. We expect about 30 gyms and 20,000 members at
launch. Plan how we take this to production: where to host it, which services fit best, and how
the launch should go. -->

**Production plan** — fitness-class booking app → production. Full lint-clean, terminal-readable plan (9 sections, 8 decision blocks, evidence-rated gates; saved and verified with the skill's checker):

**File:** `/tmp/opencode/archwright/answer.md` (passes `lint_output.py --mode cloud`)

---

**Mode:** Production plan. **Depth:** standard. **Tier:** growth (~2×10⁴ users, 30 tenants). **Platform:** none named → provider-neutral + compact AWS/Azure/GCP map. No repo inspected; requirements inferred and labeled. *No price/quota/SLA stated as fact — everything verify-listed.*

### Three-line summary
- **Keep it a modular monolith:** stateless Node.js **API + worker on serverless containers** (or simpler PaaS), **one managed PostgreSQL** (multi-zone + PITR + backups), **object storage + CDN** for images, **managed queue + transactional outbox** for async, **external transactional email provider**.
- The real risk isn't throughput (~3 req/s peak; ~0.3 writes/s; ~1 GB DB) — it's **no double-booking, exactly-once-looking reminders, safe email**: atomic DB transaction + unique constraints + idempotency keys + re-check-at-send.
- **Phased, reversible cutover** from your laptop with readiness gates; **sent email + destructive migration are irreversible — gate them.**

### 1. Requirements (measured; inferred, labeled F/N/A)
- **F1** schedule read p95<500 ms · **F2** book, capacity, **no overbook** p95<1 s, idempotent · **F3** cancel, free spot · **F4** gym-admin class mgmt + roster · **F5** image upload ≤10 MB, validated, EXIF-stripped, CDN · **F6** confirmation/cancellation/class-cancel + **~24 h reminder + unsubscribe**.
- **N1** 99.9%/mo (43.2 min; multi-zone) · **N2** **RPO≤5 m / RTO≤60 m**, restore tested+drilled · **N3** atomic capacity · **N4** edge images · **N5** reminder correctness + SPF/DKIM/DMARC + bounce/complaint + suppression · **N6** per-gym isolation, TLS, no secrets in code, audit · **N8** residency/retention/deletion **unknown→verify**.
- **Constraints:** **one dev, no on-call (A9)** → lowest-ops managed; existing Node.js+PostgreSQL; **no microservices/Kubernetes trigger**; **non-goals:** payments, chat, native apps, multi-region, analytics. **Assumptions A1–A10** + napkin arithmetic + **order-of-magnitude cost (~$300–1,000/mo, verify)** in §1.

### 2/3. Where to host + which services
**One cloud, one region, 3 zones; private subnets; only LB public; workload identity; managed secrets; IaC (Terraform); separate prod/staging/dev accounts; NOT multi-cloud; NOT self-run at this team size.** Scored table (Fit3/Ops2/Rel2/Cost1.5/Lock0.5/Team1, /50, verify):

| Role | Chosen | Alt | Stops fitting when |
|---|---|---|---|
| Compute | **serverless containers** 44.5 (D1) | PaaS 42.5 | steady→reserved / need knobs / multi-service |
| Database | **managed PostgreSQL** 44.0 (D2) | self-run / distributed-SQL | primary can't sustain / cross-region / size |
| Object storage + CDN | **obj storage + signed URLs + CDN** 47.0/44.5 (D6) | DB blobs / proxy | egress>compute / residency |
| Queue | **managed queue + DLQ** 43.5 (D4) | DB-table / streaming | volume / ordered replay |
| Reminders | **DB scanner + managed scheduler + idempotent queue** 44.0 (D5) | delayed-queue / in-process✗ | scan heavy / provider scheduling |
| Email | **managed transactional SaaS** 44.5 (N5) | cloud email 41.5 / self-SMTP✗ | outage / deliverability / price |
| Identity/secrets | **managed IdP/OIDC + secrets+KMS** | self-run IdP / app auth | SSO need / rotation |
| Observability/edge/IaC | **managed monitoring+OTel / WAF+CDN / IaC+CI** | self-run | volume / needs |

**3-cloud map** in §3 (AWS Fargate/RDS/S3/CloudFront/SQS/SES… · Azure Container Apps/PG/Blob/Front Door/Service Bus… · GCP Cloud Run/Cloud SQL/Storage/CDN/Pub-Sub…; *names verify, no invented services*). **Default if no constraint: pick ONE (reference AWS, verify).**

### 4. Architecture (§4)
Modular monolith; numbered diagram + zones/network/identity; **data model** (`gyms, members, classes, bookings, reminders, outbox, email_log, images`; `gym_id` everywhere; **D7 shared DB + RLS + per-gym scoping**); **consistency:** booking+capacity+outbox in **one txn**; `booked<capacity` conditional update + `UNIQUE(class_id,member_id)` + `UNIQUE(idempotency_key)`; reminders at-least-once + idempotent + re-check (**D3, D4**); sequence diagrams for booking / reminder / image.

### 5. Edge cases + failures (§5)
**E1–E17** (last-seat race; reminder-twice; reminder-after-cancel; class cancel/reschedule; DST/UTC; booking-open burst; malformed image; email-provider outage/rate/bounce; DB failover; scheduler double-run; stale reminder; email-change/deletion; cross-gym; duplicate retry; deploy/migration; backup-misses-images). **20-row failure table** (down+slow+wrong; detect+mitigate; incl. CDN/LB/API/deploy/PostgreSQL/standby/migration/queue/poison/worker/scheduler/storage/email/provider-deliverability/secrets/region/DNS/dependency/monitoring). **Residual:** region outage. **Security & abuse** table (PII, tenancy, injection, secrets, DoS, replay, privacy, supply chain, audit).

### 6. Readiness gates (§6) — yes/no + evidence
Targets · Load 2× peak + **last-seat concurrency** · Failure (kill/zone/DB failover/DLQ/email outage/scheduler/rollback) · **Data safe (backup + timed restore + migration rehearsal + images + no prod PII in staging)** · Secure · Observable · Operable (runbooks/on-call/**rollback tested**) · Cost bounded · **Legal/privacy (verify Q2)**.

### 7. Deployment & go-live (§7)
**Phases 0–5:** Foundations → Staging → Private prod → Limited (one gym/%) → **GA** → Hardening; each exit+rollback. **Cutover from laptop:** inventory → rehearse `pg_dump`/restore + migrations → **freeze writes + stop app + disable reminders on BOTH + no duplicate email** → verify counts/checksums → **switch DNS (TTL lowered; keep old target)** → images migrated → re-enable reminders **prod only**; verified sender domain. **Rollback written/rehearsed + triggers + owner; irreversibles gated.** 

### 8. Operations (§8)
SLOs; golden signals; alerts→person + burn; runbooks; named on-call (honest re one dev); canary + auto-rollback; **expand/contract** migrations; secrets; budgets; backups/PITR + drills; **first-weeks:** restore+failover drill, tune, compare napkin, confirm no overbook/dup reminders, retire laptop.

### 9. Decisions (§9) — six-field blocks
**D1** serverless containers/PaaS + monolith · **D2** managed PostgreSQL · **D3** atomic txn + unique (no read-then-write) · **D4** outbox + managed queue · **D5** DB scanner + scheduler + idempotent queue · **D6** object storage + signed URLs + CDN + async · **D7** shared DB + `gym_id` + RLS · **D8** one cloud/region + multi-zone + IaC. 

### Open questions (≤3, with defaults)
**Q1** which cloud / commitments? (default neutral, pick one, verify) · **Q2** residency/compliance/retention/deletion? (default single region, verify) · **Q3** what exists today (repo, PG version+data, email provider, domain, auth, CI)? (default laptop app + local PG, dump/restore, verify). **Verify-before-launch list** (prices, quotas, SLAs, region, failover, email, etc.) at end of file.

---

Full text (lint-clean, terminal-readable, ≤100 cols, arrows labelled sync/async, IDs cross-referenced): **`/tmp/opencode/archwright/answer.md`**.
