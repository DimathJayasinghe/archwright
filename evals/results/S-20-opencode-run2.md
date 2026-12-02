<!-- scenario: S-20 | agent: opencode | variant: skill | run: 2
     date: 2026-12-02 | exit: 0 | seconds: 843 | skill: 001eba0 | model: seaglass-alpha-free
     prompt: We built a booking app for fitness classes: a Node.js API, PostgreSQL, image uploads, and email
reminders. It runs on one developer's laptop today. We expect about 30 gyms and 20,000 members at
launch. Plan how we take this to production: where to host it, which services fit best, and how
the launch should go. -->

**Mode: Production plan. Depth: standard. Scale tier: launch (30 gyms, ~20,000 members). Platform: none named.**

Full plan (terminal-readable, lint-clean under `--mode production`) is saved at `/tmp/opencode/arch/answer.md`. Key findings:

**Summary**
- Keep Node.js + PostgreSQL; move to **managed cloud, one region + 3 zones**; **no Kubernetes, no microservices**.
- At ~0.1/s writes + ~0.3/s email, **correctness beats capacity**: last-spot races, double booking, double email are the real risks. One **managed PostgreSQL primary + standby + read replica** suffices.
- **Reliable reminders** = durable `reminders` table + **transactional outbox** + **managed queue** + **idempotent worker** + **managed email provider**; not an in-process scheduler on a laptop.
- **Images** = **object storage + pre-signed upload + CDN** + sanitize/resize; not local disk, not DB blobs.

**Napkin math (arithmetic shown; inputs are assumptions)**
- bookings/day ~7,100→~9,000; writes ~0.1/s avg, ~1–2/s peak; hot classes serialize on one row.
- emails/day ~28,000 → ~850k/mo; ~0.3/s avg, bursts in reminder windows; provider limits to verify.
- storage ~15 GB year-1 bookings (×3) + ~1–2 GB images; ~<10 GB DB year-1; no sharding.
- availability 99.9% (~43 min/mo); serial deps multiply → app + DB + queue multi-zone; cost order-of-magnitude verify.

**Hosting + services (chosen; scored /50 via `score.py`, 2+ options each, no prices stated as fact)**
- Compute: **Platform-as-a-service 44.5** > serverless containers 41.5 > … > K8s 34.5. (serverless-containers + simpler single-vendor PaaS alternatives; verify worker + scheduler support.)
- DB: **managed PostgreSQL 44.0** vs self-run 35.0 / distributed-SQL 36.0.
- Object storage **47.5**; **managed CDN 44.5**; **managed queue 44.5** (+outbox; PG-only 43.0); **managed email 44.0**; **managed identity (OAuth2/OIDC) 43.0** / keep existing 41.0; **managed secrets + workload identity 42.5**; **managed observability 44.5**; cache not needed at this scale.
- Cloud mapping (neutral + compact **AWS / Azure / GCP**, names flagged verify); pick one provider + region; no multi-cloud; portability preserved (Postgres, containers, S3-compatible, OTel). No direct GCP email equivalent noted verify.

**Architecture:** modular monolith + async edges; ports/adapters; shared schema + `gym_id` + Postgres RLS for **30-tenant isolation**; OAuth2/OIDC. Diagrams + communication map + zone/network layout in part 4.

**Booking correctness (D3):** single transaction; `SELECT … FOR UPDATE` / conditional `UPDATE … WHERE booked<capacity`; **unique partial index** backstop; **idempotency key**; cancellation + **waitlist promotion** in same txn; no oversell; UTC + venue tz; DST.

**Edge cases + failure modes:** E1–E20 + 20-row failure table; residual region-outage risk noted; reminder dup/cancellation/timezone/provider edges.

**Readiness gates** (9 + reminder/app-hardening + hardening-from-laptop): targets, load, failure, data-safe + tested restore, secure, observable, operable, cost-bounded, legal/privacy (ask).

**Go-live:** phased **Foundations → Staging → Private prod → Limited pilot → GA → Hardening**; each with exit + rollback; **cutover** from laptop (`pg_dump`/PITR, rehearsed restore, counts+checksums, image copy, freeze writes, DNS TTL, certs, **real email disabled until verified**, parallel run); **non-rollbackable** sent emails / destructive migrations gated; rollback written + rehearsed.

**Operations:** SLIs/SLOs (booking success ≥99.9%, p95/p99, reminder accuracy no-dup, durability), page/ticket alerts, golden signals, on-call + runbooks, canary/rolling + expand-contract, **cost order-of-magnitude verify**, first-weeks + restore/failover drill + game day.

**Decisions D1–D11** (six-field blocks): hosting=PaaS, DB=managed PostgreSQL, booking concurrency, reminder reliability, image storage, queue vs outbox, email, identity+multi-tenancy, expand/contract schema, cloud provider, modular monolith.

**Verify before launch** + **evolution at 10x** + **open questions** (compliance/residency/retention; current auth/image/reminder mechanics; provider/region/budget/team). No price/quota/SLA stated as fact; all "verify against vendor docs".
