<!-- scenario: S-20 | agent: opencode | variant: baseline | run: 1
     date: 2026-12-02 | exit: 0 | seconds: 178 | skill: none | model: seaglass-alpha-free
     prompt: We built a booking app for fitness classes: a Node.js API, PostgreSQL, image uploads, and email
reminders. It runs on one developer's laptop today. We expect about 30 gyms and 20,000 members at
launch. Plan how we take this to production: where to host it, which services fit best, and how
the launch should go. -->

Created a standalone production-launch canvas with the full architecture, service comparison, launch phases, checklists, security/privacy notes, reliability plan, and cost model.

[production-launch-plan](/home/dimathrj/.cursor/projects/tmp-archwright-eval-S-20-7jcibmje/canvases/production-launch-plan.canvas.tsx)

Summary:

- **Recommended hosting:** AWS, not a laptop or self-managed Kubernetes. Use **ECS on Fargate** for containerized Node.js API + separate reminder worker; **RDS PostgreSQL Multi-AZ**; **S3 + CloudFront**; **SQS + EventBridge Scheduler**; **SES** or **Postmark**; **Secrets Manager**; **AWS CDK**; **CloudWatch**.
- **Simpler alternative:** **Render + managed Postgres + Cloudflare R2 + Postmark** if fastest one-developer launch matters more than full cloud control.
- **Booking correctness:** capacity check + booking insert in one DB transaction; no overbooking; idempotency; unique constraints; UTC + gym time zone; tenant isolation with `gym_id`; versioned migrations; tested backups/PITR.
- **Images:** presigned direct S3 upload; validate; process async; serve via CDN; never store images on local disk or in PostgreSQL.
- **Email reminders:** durable queue + scheduler + separate worker; idempotent sending; retry/DLQ; cancel pending on cancellation; SPF/DKIM/DMARC; bounce/complaint handling; no in-memory timer.
- **Launch:** readiness → cloud foundation → staging validation → data migration → private beta → cutover → full launch → stabilize. Final cutover includes write freeze, final backup/sync, count/integrity checks, DNS/base-URL switch, disable laptop server, smoke test, monitoring, rollback.
- **Scale at ~30 gyms / 20k members:** moderate DB likely fine; start 2 API tasks; size with a realistic peak-booking load test; async reminders; CDN; pooling; read replica later.
- **Not verified:** current pricing, exact HA terms, compliance, or capacity. Confirm provider pricing and legal requirements before contracting; run load and restore tests.

I used a canvas because this is a structured architecture/launch review; it can be opened beside the chat.
