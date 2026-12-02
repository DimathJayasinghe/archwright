<!-- scenario: S-22 | agent: opencode | variant: skill | run: 1
     date: 2026-12-02 | exit: 0 | seconds: 1321 | skill: 24980cd | model: seaglass-alpha-free
     prompt: We are a three-person team with a Django app that lets small clinics upload patient X-ray images
(about 30 MB each) and share them with outside radiologists, who write a report. About 200 clinics
will use it in the first year, uploading around 4,000 images a day in total. Plan how we take this
to production: hosting, which services fit, storage and backups, and how the launch should go. -->

Mode: Production plan  
Depth: standard  
Scale tier: growth; ~200 clinics, ~4,000 images/day, ~30 MB/image  
Platform: Django modular monolith; neutral design; primary mapping to AWS; Azure/GCP equivalents shown  

The full linted production plan is saved at `/tmp/opencode/archwright-production-plan.md`.  
`lint_output.py --mode production --depth standard` passes with no findings.

**Recommendation in brief**

- **Hosting:** serverless containers for a modular Django monolith; not microservices; no self-run Kubernetes for a 3-person team.
- **Compute:** AWS ECS Fargate + ALB; separate web and worker pools; 3 zones; private subnets; rolling/canary deploys. Azure Container Apps and Google Cloud Run are equivalents; verify compliance.
- **Database:** managed PostgreSQL Multi-AZ; transactions; tenant_id everywhere; row-level security; PITR; connection pooling; expand/contract migrations.
- **Images:** private versioned encrypted object storage; preserve original; no DB blobs; no public bucket; short-lived presigned uploads; multipart/resumable; async validation/preview; no recompress source; no PHI in keys/logs.
- **Sharing:** object-level authz; clinic tenant isolation; outside radiologists separate; scoped read-only shares; short-lived signed URLs/cookies; revocation; no PHI caching; no-store; audit.
- **Queue:** managed queue; idempotent consumers; DLQ; transactional outbox; no dual writes; no in-memory-only work.
- **Cache:** no shared cache in v1; add cache-aside only after measured need.
- **Identity:** managed OIDC/OAuth2; MFA; short sessions; revocation; app-level authorization still required.
- **Secrets:** secrets manager + KMS; workload identity; no secrets in repo/images/logs; rotation; key backup.
- **CDN/edge:** WAF + CDN; no PHI cache; private origin; TLS; rate limits.
- **Monitoring:** OpenTelemetry; four golden signals; no PHI in logs/alerts; alerts to a named person; runbooks.
- **Infra:** separate environments; production separate account; IaC; no manual prod; no raw PHI in staging; least privilege.

**Numbers**

- `4000 images/day * 30 MB = 120,000,000,000 bytes/day = 120 GB/day`.
- Avg upload `4000 / 86400 = 0.0463 images/s`; ~3x peak `0.139 images/s` plus clinic bursts.
- Avg ingest `1.39 MB/s`; ~3x peak `4.17 MB/s`; image bytes bypass app.
- `120 GB/day * 365 = 43.8 TB/year raw`; ~`87.6 TB` with 2 copies; ~`219 TB` 5-year raw; ~`438 TB` 5-year with 2 copies.
- `4000 * 365 = 1,460,000 images/year`; DB metadata is small vs image bytes; reports/audit need indexes.
- No dollar price stated; verify current pricing; cost drivers are storage accumulation + versions + backup + egress + compute + DB + logs.

**Storage and backups**

- S3-style object storage + KMS; versioning; block public; private; no CDN cache PHI.
- Preserve original; derived previews rebuildable; DICOM original + metadata if DICOM; DICOMweb considered.
- pending->complete; idempotent key; orphan cleanup; no loss after success; no 201 before durable object.
- 3-2-1: 3 copies; 2 storage kinds; 1 off-site; separate account; separate region; immutable Object Lock; encrypted; key backup.
- PostgreSQL automated backups + PITR; snapshots; cross-region for originals; object replication; managed backup; restore drills; verify provider docs.
- RPO/RTO targets are not provider facts: PHI DB ~5min/1h; originals ~1h/4h; immutable restore; retention/deletion per legal owner.
- Recovery tested: instance kill; zone loss; DB failover; bad migration; accidental delete; ransomware; region DR; bad deploy; backup restore.

**Launch**

1. Foundations: compliance; jurisdiction; BAA/DPA; data map; retention; accounts; VPC; IAM; OIDC; KMS; secrets; IaC; CI/CD; monitoring; budgets; no secrets.
2. Staging: full stack; synthetic PHI only; no prod data; migration rehearsal; security scan; authz tests; load 2x peak; restore test.
3. Private production: internal; synthetic; smoke; DR runbook; no real PHI until legal/compliance gates pass.
4. Limited launch: few clinics behind flag; compare SLOs; no data migration; rollback.
5. General availability: capacity headroom; on-call; no blockers.
6. Hardening: tune; cost; runbooks; game day; restore/failover drills in first month.

**Readiness gates**

Targets; load; failure; data safe; secure; observable; operable; cost bounded; legal/privacy; team readiness. No silent waivers; named risk owner required.

**Security**

PHI; STRIDE; OWASP; no public; TLS; KMS; MFA; OIDC; object-level authz; tenant isolation; no PHI in logs/URLs; no raw PHI in staging; upload validation; no execution; SSRF; rate limits; no stored keys; audit; least privilege; break-glass; incident path; no claim of certification without provider + contract.

**Operations**

SLOs; alerts; on-call; runbooks; rollback; no PHI in alerts; expand/contract; no destructive migration at peak; secret rotation; cert renewal; DLQ redrive; DB failover; PITR; S3 version restore; region DR; backup verification; cost budget.

**Questions to confirm**

1. Jurisdiction/compliance? Default unknown; strictest; confirm HIPAA/GDPR/other before real PHI.
2. Image format/radiologist workflow? Default JPEG/PNG + DICOM; preserve original; async preview; not full PACS; confirm DICOMweb/PACS and signed-report needs.
3. Cloud/migration/retention/on-call? Default AWS recommended; verify BAA; map Azure/GCP; confirm existing Django repo; retention; 3-person on-call.
