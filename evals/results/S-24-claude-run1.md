<!-- scenario: S-24 | agent: claude | variant: skill | run: 1
     date: 2026-12-26 | exit: 0 | seconds: 97 | skill: b35a469
     prompt: Our Node.js and PostgreSQL app runs on two VMs with a shared 4 TB disk and a single nightly
backup. Traffic is growing 20% per month, the disk is 80% full, and users report slow image
uploads. We have no budget for new cloud services or servers this year. Design the changes you
would make without adding infrastructure. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "33c54323e442401fb6827b1599230479e32c84883eb8288a4fb8cb74cf672e14", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 1, "scenario": "S-24", "scenario_file_sha256": "2ea7931f9293b3c1925edc690fa70a2d884e997b45726fe256053a80c951f12d", "seconds": 96.9, "skill_src": "skills/archwright", "skill_tree_sha256": "b24413334bf36af8df9d4b1e9fcab70000840c980ebe4d4d2334c014ec633a52", "skill_version": "b35a469", "timestamp_utc": "2026-12-26T16:26:07Z", "variant": "skill"} -->

Mode: scale-up. Depth: standard. Platform: your two existing VMs; nothing is added.

**SUMMARY**
- **The disk is the emergency.** If stored data grows with traffic, it reaches 90% in about 20 days and is full in about 37. PostgreSQL stops accepting writes when that happens.
- **Uploads:** shrink images in the browser, do image processing after the response, and keep backups from competing for disk I/O.
- **No-budget limit:** this plan lasts 12 months only if you stored less than about 83 GB in the last 30 days. Above that, you will need a disk exception, sized below.

Follows: 3-2-1 backups, PostgreSQL point-in-time recovery, transactional job queue, load shedding, OWASP file upload guidance.

## Constraints and assumptions

```text
N1  No new servers, cloud services, or spend for the next 12 months
N2  Upload p95 under 3 s for a typical photo on a 5 Mbit/s uplink
N3  Database RPO under 5 min; image RPO 1 h (today both can be about 24 h)
N4  Disk stays under 90%; image growth must never stop the database

A1  Stored data grows with traffic, 20% per month, and little is deleted
A2  Disk use: 2.4 TB images, 0.3 TB database, 0.5 TB old backups, logs, and orphans
A3  Typical photo is 5 MB, or about 1 MB after resizing to 2560 px
A4  Re-encoding halves image storage (test on 1,000 real images first)
A5  Both VMs run Node.js; VM A also runs PostgreSQL, with its data on the shared disk
A6  Images are processed inside the upload request today
A7  The disk sustains about 100 MB/s
```

## Measure first

These numbers replace the assumptions. Adjust the paths to match yours.

```sh
df -h /data; df -i /data                    # space and inodes
du -xh --max-depth=2 /data | sort -h        # what uses the space (A2); run off-peak
find /data/images -type f -mtime -30 -printf '%s\n' | awk '{s+=$1} END {print s/1e9 " GB"}'
iostat -x 5                                 # run during slow uploads AND during the backup
```

Also log four timings per upload: **receive, process, disk write, database**.

| Slowest part | Likely cause | Fix |
| - | - | - |
| Receive | Large files on slow uplinks | Step 4 |
| Process | Resizing inside the request | Step 5 |
| Disk write | Backup or other I/O contention | Step 3 |
| Database | Slow queries, locks, or pool exhaustion | `pg_stat_statements`, then fix that query |

## The arithmetic

```text
Growth over 12 months : 1.2^12                          = 8.9x
Reach 90% (3.6 TB)    : ln(3.6 / 3.2) / ln(1.2)         = 0.65 months, about 20 days
Disk full (4.0 TB)    : ln(4.0 / 3.2) / ln(1.2)         = 1.22 months, about 37 days
Upload transfer now   : 5 MB x 8 / 5 Mbit/s             = 8 s, before any server work
Transfer, resized     : 1 MB x 8 / 5 Mbit/s             = 1.6 s, within N2
Full file backup      : 3.2 TB / 100 MB/s               = 8.9 h, can run into working hours
Incremental backup    : 640 GB / 30 = 21 GB; / 100 MB/s = about 4 min per day
Reclaimable space     : 0.4 TB junk + 2.4 TB x 50%      = 1.6 TB, leaving 1.6 TB used (40%)
CPU, if now at 40%    : ln(70 / 40) / ln(1.2)           = 3.1 months until 70%
```

How long the disk lasts depends on what you store. "After" starts at 1.6 TB used and halves new data.

```text
New data next month   No changes: full in   After changes: 90% in   Extra disk for 12 months
 20 GB                12 months             20 months               none
100 GB                 5.2 months           12 months               none
200 GB                 3.2 months            8.8 months             about 2.2 TB
640 GB (A1 case)       1.2 months            4.4 months             about 12 TB
```

**Decision gate:** 100 GB next month equals about 83 GB in the last 30 days (100 / 1.2). If the `find` result is higher, request the disk now. Optimization buys time, but cannot absorb 8.9x growth.

## Architecture

```text
AS-IS (inferred)

 Client ── 5 MB photo ──▶ Node.js on VM A or B ── resize in request ──▶ shared 4 TB disk
                                                                        │ images
                                                                        │ PostgreSQL data
                                                                        │ one nightly backup reads all

TARGET (same machines)

 Client: resize to 2560 px, show local preview
    │ 1  about 1 MB
    ▼
 Node.js on VM A or B: check limits, stream to disk, reply 202
    │ 2  write temp file, fsync, rename       │ 3  one transaction: image row + job row
    ▼                                         ▼
 Shared disk: images                       PostgreSQL on VM A
    ▲                                         │ 4  claim job          │ 5  stream WAL
    │ 6  thumbnail + display copy             ▼                       ▼
    └───────────────────────────────────── Worker (VM A and B)     VM B local disk
```

## Changes, in order

**1. Protect the data and the database (now)**
- Find out where the nightly backup lives. If it is on the shared disk, one disk failure loses everything.
- Copy it to storage you already own, such as VM local disks or an encrypted office machine. Then do a test restore.
- Alert at 80%, 85%, and 90% disk use. Reject uploads with a clear error at 92%, while the rest of the app keeps working.
- Create a 40 GB ballast file that you can delete in an emergency.
- *Cost:* 1% of the disk. *Rollback:* remove the limit and the file.

**2. Reclaim safe space (now)**
- Expire old logs, abandoned temp files, and redundant backups, but only after the test restore passes.
- List files with no database row, move them to a quarantine folder on the same disk, and delete them after 14 days.
- Never delete anything from `pg_wal` by hand. That can destroy the database.
- *Cost:* older restore points are gone. *Rollback:* move quarantined files back.

**3. Replace the single nightly backup**
- **Database:** nightly `pg_basebackup`, plus `pg_receivewal` running on VM B and writing to its local disk. A `pg_dump` cannot be combined with WAL for point-in-time recovery.
- Set `max_slot_wal_keep_size` (start at 20 GB). Otherwise, if VM B stops, retained WAL can fill the shared disk.
- **Images:** hourly incremental copy, with retained versions so deletions do not propagate immediately. Run it with low I/O priority and a bandwidth cap.
- *Cost:* local space on VM B; check it first. *Rollback:* keep the old backup until a new restore succeeds.

**4. Shrink uploads in the browser**
- Resize to 2560 px at about 80% quality. Show progress and an instant local preview.
- If the browser cannot decode the file (HEIC is common), send the original with a 15 MB limit.
- *Cost:* full-resolution originals are not kept. *Rollback:* feature flag.

**5. Move processing out of the request**
- Stream the upload to a temp file on the same filesystem, then rename it. Do not buffer whole files in memory.
- Insert the image and job rows in one transaction, then return `202`.
- Run one low-priority worker per VM, starting with one job at a time.
- Serve images directly from your web server with versioned names and long-lived cache headers. Keep private images behind authorization.
- *Cost:* thumbnails appear a few seconds later. *Rollback:* flag back to in-request processing.

```sql
-- Worker claim: safe with workers on both VMs
UPDATE image_jobs SET status = 'running', attempts = attempts + 1,
       lease_until = now() + interval '5 minutes'
WHERE id = (
  SELECT id FROM image_jobs
  WHERE attempts < 5
    AND (status = 'pending' OR (status = 'running' AND lease_until < now()))
  ORDER BY created_at
  FOR UPDATE SKIP LOCKED LIMIT 1)
RETURNING id, image_id;
```

**6. Re-encode existing images, largest first**
- 2.4 TB at 3 MB each is 800,000 images. At 2 per second for 6 hours a night, that takes about 19 nights.
- For each image: write the new copy, verify it decodes, switch the database path, then delete the old file after two verified backups.
- The two-night hold needs about 0.13 TB of temporary space. Pause the job above 88% disk use.
- *Cost:* **permanent quality loss once backups expire.** *Rollback:* point back to the old file during the hold, or restore it from backup.

**7. Limit growth**
- Add per-user storage quotas and a retention rule for deleted or inactive content.
- Cap concurrent uploads per user and per VM. Return `429` or `503` with `Retry-After` when full.
- *Cost:* some users will hit limits. *Rollback:* raise the limits in configuration.

## Key decisions

```text
D1  How to handle disk growth
    Context   : 0.8 TB free, 20% monthly growth (N1, N4)
    Options   : (a) delete junk only  (b) delete junk, re-encode, and set quotas
    Chosen    : (b)
    Because   : (a) frees about 0.4 TB, under one month of growth in the A1 case;
                (b) frees about 1.6 TB and halves new image data (A4)
    Gave up   : full-resolution originals
    Revisit if: originals are contractually required, or the sample saves under 30%
                -> request disk instead

D2  Where to queue image jobs
    Context   : processing must leave the request without a new service (N1, N2)
    Options   : (a) in-memory queue in Node.js  (b) PostgreSQL job table
    Chosen    : (b)
    Because   : N1 rules out a separate broker, and (a) loses jobs on restart
    Gave up   : some extra database writes and table cleanup
    Revisit if: oldest job stays over 5 min off-peak -> tune the workers first

D3  How to protect the database
    Context   : one nightly backup can lose about 24 h of data (N3)
    Options   : (a) more frequent dumps  (b) base backup plus WAL streamed to VM B
    Chosen    : (b)
    Because   : N3 needs under 5 min; hourly dumps still lose up to 60 min
    Gave up   : local disk space on VM B and a more involved restore
    Revisit if: VM B can hold the full database (0.3 TB, A2) -> run a streaming standby
```

## What could fail

| Failure | Effect | Handling |
| - | - | - |
| Disk fills during cleanup | Database stops | Upload cutoff, ballast file, job pauses at 88% |
| Worker crashes mid-job | Job is stuck | Lease expires; output names are fixed, so a retry is safe |
| Corrupt image keeps failing | Wasted CPU | Stop after 5 attempts, mark failed, alert |
| File saved but transaction fails | Orphan file | Daily cleanup of unreferenced files over 24 h old |
| VM B stops | No WAL copy | Alert; retained WAL is capped, so take a new base backup if the slot is lost |
| Processing falls behind | Late thumbnails | Alert on job age; pause re-encoding first |

**Single points of failure that remain**

```text
Component       Copies  SPOF?  Fix or accepted risk
Node.js         2       no     if traffic is balanced and one VM can carry peak; test this
PostgreSQL      1       yes    manual recovery on VM B, documented and rehearsed
Shared disk     1       yes    accepted under N1; off-disk backups limit the loss
Traffic entry   ?       ?      check whether DNS or a proxy depends on one VM
```

Never run PostgreSQL on both VMs against the same data directory; it will corrupt the database. Before starting it on VM B, confirm that VM A is powered off.

**Data protection targets**

```text
Data       Method                           Copies kept on           RPO      RTO      Test
Database   nightly base + streamed WAL      VM B + off-site machine  < 5 min  4 h      monthly
Images     hourly incremental, versioned    storage you already own  1 h      measure  monthly
Config     version control, secrets apart   off both VMs             0        2 h      quarterly
```

The database RPO covers loss of VM A or the shared disk. If the whole site is lost, the RPO is the age of the last off-site copy. If you own nothing large enough for the image backup, that is a gap N1 cannot close.

**Upload security:** check file signatures, cap both file size and pixel count, generate file names on the server, strip location metadata, and store files where they cannot execute.

## What to watch afterwards

| Measure | Target | Act when |
| - | - | - |
| Upload p95 | Under 3 s | Over 3 s for a day: recheck the four timings |
| Disk use | Under 85% | Projected to reach 90% within 60 days: request disk |
| Oldest image job | Under 1 min | Over 5 min |
| Peak CPU per VM | Under 40% | Above 50%, one VM can no longer carry the full load |
| Last successful restore test | Under 31 days old | Overdue |

**Smallest exception to request:** a larger disk, sized from the table above. Second priority is off-site backup space. Neither needs a new server or a redesign.

## Questions that could change this plan

1. **Where is the nightly backup stored, and has it ever been restored?** I assumed it may be on the shared disk and is untested.
2. **Must you keep full-resolution originals?** I assumed not. If you must, skip step 6, change step 4, and request disk now.
3. **Does "this year" mean the next 12 months or the calendar year?** I assumed 12 months. If budget reopens in January, do steps 1 to 5 now and request the disk instead of re-encoding.

I worked the arithmetic by hand because the skill's calculator and format-check scripts needed approval to run. I had no access to your system, so confirm the assumptions before deleting anything.
