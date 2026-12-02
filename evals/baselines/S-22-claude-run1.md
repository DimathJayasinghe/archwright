<!-- scenario: S-22 | agent: claude | variant: baseline | run: 1
     date: 2026-12-02 | exit: 0 | seconds: 56 | skill: none
     prompt: We are a three-person team with a Django app that lets small clinics upload patient X-ray images
(about 30 MB each) and share them with outside radiologists, who write a report. About 200 clinics
will use it in the first year, uploading around 4,000 images a day in total. Plan how we take this
to production: hosting, which services fit, storage and backups, and how the launch should go. -->

The directory I was given is empty, so this plan is based only on your description. Where I had to assume something, I say so.

# Production plan: X-ray sharing app

## 1. What the numbers say

| | Per day | Per month | After year 1 |
|---|---|---|---|
| Uploads | 4,000 × 30 MB ≈ **120 GB** | ≈ 3.6 TB | ≈ **44 TB** (if you never delete) |
| Downloads by radiologists (1–2 views per image) | 120–240 GB | 3.6–7 TB | — |
| Database rows | a few thousand | ~120k | ~1.5M (tiny) |

What this means:
- **Your app is a storage-and-transfer problem, not a compute problem.** The Django app and the database will be small. Storage grows in a straight line for years, because medical images usually have to be kept 7–10+ years, and longer for minors.
- **Image bytes must never pass through Django.** A 30 MB upload on a clinic's slow connection (~5 Mbps) takes about a minute. Sending that through gunicorn workers causes timeouts and ties up workers.
- Request load is low: about 0.15 uploads per second on average, maybe 1 per second at peak.

## 2. Hosting: one major cloud, mostly managed services

With three people and patient data, the deciding factors are compliance paperwork and having as little to operate as possible. Pick AWS, GCP or Azure, because all three sign the healthcare data agreements you'll likely need (a HIPAA BAA in the US, a GDPR DPA in the EU/UK). Many PaaS hosts only do this on enterprise plans, or not at all. I'll use **AWS** below. The same layout works on the other two.

| Need | Service | Notes |
|---|---|---|
| Django web app | **ECS Fargate** (2 small tasks behind an ALB) | No servers to patch. App Runner is simpler if it covers your needs. |
| Background jobs | Celery worker on Fargate with **SQS** (or Redis on ElastiCache) | Thumbnails/previews, file checks, notifications |
| Database | **RDS PostgreSQL**, Multi-AZ, small instance | Holds metadata only |
| Images | **S3**, private bucket, encrypted with KMS | The core of the system |
| Uploads/downloads | **Presigned URLs** issued by Django after it checks permissions | Uploads use S3 multipart, so they can resume |
| Email | SES | Never put patient data in emails. Send a link only. |
| Errors/monitoring | CloudWatch, plus Sentry with PII scrubbing (or a vendor that signs a BAA) | Patient data must not reach logs |
| Infrastructure | **Terraform**, separate AWS accounts for prod, staging and backup | Lets you rebuild everything and keeps backups isolated |

**Upload flow:**
1. The browser asks Django for an upload.
2. Django checks the user's clinic and creates an `Image(status=pending)` row.
3. Django returns presigned multipart URLs.
4. The browser uploads straight to S3, retrying any failed part.
5. The browser tells Django the upload is complete.
6. A worker checks the file (size, type, DICOM header), creates a preview, and marks it `ready`.

**Download flow:** Django checks that this radiologist is assigned to this study, writes an audit log entry, and returns a GET URL that expires in about 5 minutes.

**Are the images DICOM?** If yes, radiologists will expect a proper viewer (for example the OHIF viewer, possibly with Orthanc behind it). DICOM headers also contain patient identifiers, which affects what you log and what you show. Decide this before launch, because it shapes the upload format and the viewer.

## 3. Storage and costs

Prices are approximate list prices. Check them in the AWS pricing calculator.

- **Lifecycle rules:** keep images in S3 Standard for about 30–60 days, while reports are written. Then move them to **Glacier Instant Retrieval** automatically. It costs about 1/5 as much (~$4/TB-month vs ~$23) and old studies still open in milliseconds when someone needs them.
- Rough monthly cost by month 12:
  - Primary storage: ~$250
  - Backup copy: ~$45
  - Downloads (egress): ~$300–600
  - Compute + RDS + load balancer: ~$300–500
  - **Total: about $1–1.5k/month, rising slowly with storage.**
  - Without lifecycle rules, storage alone would be ~$1k/month at month 12 and keep climbing.
- If egress gets expensive, put CloudFront in front of S3 with signed URLs.

## 4. Backups

You need to protect against three different things:

1. **Accidental or malicious deletion:** turn on S3 **versioning** and **Object Lock** for the retention period. Neither a bug nor a stolen admin key can then destroy images.
2. **Losing a region or the account:** replicate the bucket to a **separate backup AWS account**, in another region within the same jurisdiction, stored as **Glacier Deep Archive** (~$1/TB-month). Very few people should have access to that account.
3. **Losing the database:** turn on RDS point-in-time recovery (35 days) and copy a daily snapshot to the backup account.
   - The database is the only index of which image belongs to which clinic and patient. Also write the clinic ID, study ID and upload time into each object's key or metadata, so images could be re-linked if the database were ever lost.

**Restore drill:** before launch, and every quarter after, restore the database plus a sample of images into staging and time it. A backup you have never restored doesn't count.

## 5. Security and compliance (do before launch)

- **Keeping clinics apart is your biggest risk.** If clinic A can see clinic B's patients, that's a reportable breach. Enforce it in one place:
  - a scoped queryset or manager that every view goes through;
  - tests that try to access other clinics' data on every endpoint.
- **MFA for everyone**, especially outside radiologists. Sessions should expire; give staff and radiologists their own roles.
- **Audit log:** record who viewed or downloaded which study, and when. Store it append-only.
- **Paperwork:** sign your cloud provider's BAA/DPA, and have agreements with clinics and radiologists. Settle who is the data controller and what the retention period is.
- **Outside check:** get a short external penetration test or security review before real patients go on the system.
- **Critical findings:** decide how a radiologist raises an urgent finding (usually a phone call). The app shouldn't be the only channel.

## 6. How the launch should go

**Phase 0 – Get ready (~4–6 weeks)**
- Build all infrastructure with Terraform, plus a staging environment that matches production.
- Implement presigned multipart uploads.
- Set up CI/CD with migrations run as a separate step, so deploys don't break things.
- Load-test uploads on throttled 2–5 Mbps connections.
- Do the restore drill and the pen test.
- Write runbooks for "uploads failing", "database restore" and "a user lost access".

**Phase 1 – Pilot (3–4 weeks):** 3–5 friendly clinics and 2–3 radiologists. Measure:
- upload success rate;
- time from upload to report;
- support tickets per clinic.

Fix what comes up before adding more clinics.

**Phase 2 – Waves:** add about 15–25 clinics every 1–2 weeks. With three people, the limit is onboarding and support, not the servers. Write a standard onboarding checklist and a short training video. Only start the next wave when the previous one's support load has settled.

**Ongoing operations:**
- A simple weekly on-call rotation across the three of you.
- Alerts for:
  - a spike in upload failures;
  - job queue backlog or age;
  - studies waiting longer than the report deadline;
  - 5xx error rate;
  - database storage and CPU.
- Agree with clinics on how to send urgent studies if the system is down.

## Questions that change the plan

1. **Which country/countries?** This decides HIPAA vs GDPR and the like, which regions you can use, and where backups may be stored.
2. **DICOM or plain images?** This affects the viewer, validation, and how you handle patient identifiers.
3. **How long must images be kept, and who can delete them?** This sets the Object Lock period and the long-term cost.
4. **Where does the app run today, and does it already use Celery or a task queue?**

If you can share the repo, I can map this onto your actual code, starting with the upload path and the clinic-isolation checks.
