# Data management: database handling, storage, backups, and recovery

When to read this: the design stores data that matters, which is almost every design. Use it for the
database section (4), the failure section (7), the deployment section (9), production plans, and
reviews. It covers how the application handles the database, how files and objects are managed, and
how backups and recovery are planned and proven.

## Contents
1. Database handling in the application
2. Schema and migrations
3. Concurrency and isolation
4. Database upkeep
5. File and object storage management
6. Backups: the standard
7. Recovery scenarios and drills
8. Retention and deletion
9. Output: the data protection table
10. Sources

## 1. Database handling in the application

- Connections: use a pool per instance with a fixed maximum. Total connections = instances x pool
  size, and it must stay below the database limit with room for admin and migrations. Serverless or
  many small instances need a connection pooler in front of the database.
- Every query has a timeout; long reports run on a replica or an analytics store, never on the primary
  during peak.
- Access through a repository or data layer per module; no module reads another module's tables.
- No N+1 queries: load related rows in one query or a batch. Paginate with keyset (cursor) pagination
  for large or changing lists; offset only for small, stable lists.
- Parameterized queries only. Never build SQL from strings.
- Reads that decide a write happen in the same transaction as the write (see section 3).
- No network calls to other services inside a database transaction; keep transactions short.
- Writes that must also notify others use the transactional outbox.
- Choose identifiers on purpose: sequential integers for internal joins on one database;
  time-ordered unique IDs (UUID version 7, RFC 9562) when IDs are created on many nodes or shown in
  URLs. Random IDs fragment B-tree indexes; sequential public IDs let outsiders count and guess.
- Store money as integer minor units with a currency column; store instants in UTC with the user's or
  venue's time zone kept separately.
- Soft delete (a deleted_at column) only when undo or audit needs it; every query must then filter it,
  unique indexes must account for it, and a purge job must hard-delete after the retention period.
- Multi-tenant data: a tenant column on every row, enforced by row-level security or a mandatory
  filter in the data layer, plus a test that one tenant cannot read another's rows.

## 2. Schema and migrations

- Migrations are versioned files in the repository, run by the pipeline, never by hand in production.
- Expand and contract: add the new column or table, deploy code that writes both, backfill in batches,
  switch reads, then remove the old one in a later release. Old and new code must run side by side.
- Large tables: create indexes without blocking writes (the database's concurrent or online option),
  backfill in small batches with pauses, and avoid table-rewriting changes at peak.
- Every destructive migration (drop, delete, update without a narrow WHERE) needs a fresh backup or a
  restore point first, a dry run on a copy of production data, and a second reviewer.
- Rehearse each migration on a staging copy of production size before launch.

## 3. Concurrency and isolation

- Know the database's default isolation level (often read committed) and what it allows: lost
  updates, non-repeatable reads, and phantom rows.
- Protect invariants with one of: a conditional update (`UPDATE ... WHERE stock > 0`), a row lock
  (`SELECT ... FOR UPDATE`), an optimistic version column, a unique constraint, or a stricter isolation
  level with retry on serialization failure.
- "Insert if not exists" races need a unique constraint, not a prior read; locking a row that does not
  exist yet does not work.
- Lock rows in a consistent order to avoid deadlocks; retry a transaction that the database aborts as
  a deadlock victim.
- Never hold a lock while waiting on a payment provider or any other slow external call.

## 4. Database upkeep

- Indexes: one per real query pattern; drop indexes no query uses (they slow every write); check that
  queries on functions or leading wildcards can use an index, or add one that matches.
- Watch table and index bloat and the database's cleanup process (for example, vacuum in PostgreSQL);
  long-running transactions block cleanup.
- Monitor: connections in use, slow queries, replication lag, disk free, transaction ID or log growth,
  cache hit rate, lock waits.
- Plan capacity: disk growth per month from the napkin math, with an alert well before full.
- Keep the engine on a supported major version; plan upgrades as tested migrations.

## 5. File and object storage management

- Files go to object storage, never to an instance's local disk or into database rows. The database
  keeps the metadata (owner, key, size, type, checksum, status).
- Uploads go straight from the client to storage with a short-lived pre-signed URL (valet key).
  Large files use multipart or resumable upload so a dropped connection resumes instead of restarting.
- Validate after upload: real content type, size limit, image dimensions, malware scan when users
  share files; strip location metadata from photos. Process (resize, transcode) asynchronously.
- Keep rows and files consistent: write the row as pending, upload, then mark it complete; a cleanup
  job deletes files with no row and rows whose upload never finished.
- Access: block public access at the account or bucket level; serve private files through short-lived
  signed URLs; serve public assets through a CDN with versioned file names so updates appear at once.
- Never let a CDN cache personal responses: mark them private or no-store (HTTP caching, RFC 9111).
- Lifecycle rules: move old objects to cheaper storage classes, expire temporary uploads, and limit
  old versions. Check retrieval fees and minimum storage durations before choosing a cold tier.
- Turn on versioning for buckets that hold user data, so an overwrite or delete can be undone.
- Encrypt at rest (provider default or customer-managed keys when compliance asks) and in transit.

## 6. Backups: the standard

Follow the 3-2-1 rule: at least three copies of the data, on two different kinds of storage, with one
copy off site (CISA guidance). For cloud systems, read "off site" as a separate account and, for
important data, a separate region.

| Data | Method | Typical target |
| - | - | - |
| Relational database | Managed automated backups plus continuous log archiving for point-in-time recovery (PITR) | RPO minutes, RTO under an hour (state yours) |
| Object storage | Versioning plus replication to another region or account | RPO minutes to hours |
| Configuration and infrastructure | Infrastructure as code in version control | Rebuild from code |
| Secrets and keys | Secrets manager with its own backup or replication; key deletion protected | Never lose the key to encrypted backups |
| Queues and caches | Usually not backed up; design so they can be rebuilt from the database | Rebuild |
| Search indexes and read models | Rebuild from the source of truth; snapshot if rebuild is too slow | Rebuild time stated |

Rules:
- Protect at least one copy from deletion and ransomware: immutable or write-once storage (object lock
  or immutability policies) in a separate account with separate credentials.
- Encrypt backups; keep the keys somewhere that survives losing the main account.
- Back up everything a restore needs, not only the database: files, configuration, secrets, and the
  schema version.
- Consider a delayed replica or retained log so a bad statement can be undone to the minute before it.
- State RPO and RTO per data class, and make the backup frequency and retention meet them.

## 7. Recovery scenarios and drills

Plan and test each scenario; an untested backup is a hope, not a backup.

| Scenario | Recovery |
| - | - |
| One instance or disk fails | Replica or managed failover; no data loss |
| Zone fails | Standby in another zone promotes; reconnect with retries |
| Bad migration or accidental delete | Point-in-time restore to a new instance just before the event; copy back the affected rows |
| Data corrupted by a bug over days | Restore an older backup to a side instance; repair forward with a script |
| Ransomware or a compromised account | Restore from the immutable copy in the separate account |
| Region lost | Restore in another region from cross-region copies; RTO is the restore time |

Drills: restore the database into a fresh instance at least quarterly and before launch, time it,
compare with RTO, and verify row counts and a sample of records. Record the result in the runbook.
Contingency planning in NIST SP 800-34 describes the same cycle of plan, test, and update.

## 8. Retention and deletion

- Keep backups only as long as policy and law require; longer retention costs money and widens what a
  leak can expose.
- Deletion requests must reach the primary data, replicas, search indexes, caches, analytics copies,
  and logs; backups expire on schedule rather than being edited, and the policy says so.
- Logs never contain secrets or full personal data.

## 9. Output: the data protection table

Add this table to section 9 (or the production plan) for every system that stores data:

```text
Data class       Store             Backup                  Places                RPO    RTO  Tested
Bookings, users  managed Postgres  daily + PITR 7 days,    primary, standby,     5 min  1 h  restore
                                   weekly to vault         vault in other acct               drill
Class images     object storage    versioning + cross-     2 regions             1 h    4 h  sample
                                   region replication                                        restore
Config, infra    version control   remote + IaC            2 remotes             0      2 h  rebuild
Secrets          secrets manager   provider replication    2 regions             0      1 h  rotate
```

Every row with "Tested" empty becomes a readiness gate.

## 10. Sources

Checked 2026-12-02 and 2026-12-22:
- 3-2-1 backup rule: https://www.cisa.gov/sites/default/files/publications/data_backup_options.pdf
- Contingency planning, NIST SP 800-34: https://csrc.nist.gov/pubs/sp/800/34/r1/upd1/final
- PostgreSQL point-in-time recovery: https://www.postgresql.org/docs/current/continuous-archiving.html
- PostgreSQL vacuuming: https://www.postgresql.org/docs/current/routine-vacuuming.html
- PostgreSQL isolation levels: https://www.postgresql.org/docs/current/transaction-iso.html
- UUID version 7, RFC 9562: https://www.rfc-editor.org/rfc/rfc9562
- HTTP caching, RFC 9111: https://www.rfc-editor.org/rfc/rfc9111
- S3 Block Public Access: https://docs.aws.amazon.com/AmazonS3/latest/userguide/access-control-block-public-access.html
- S3 Object Lock: https://docs.aws.amazon.com/AmazonS3/latest/userguide/object-lock.html
- S3 multipart upload: https://docs.aws.amazon.com/AmazonS3/latest/userguide/mpuoverview.html
- S3 lifecycle: https://docs.aws.amazon.com/AmazonS3/latest/userguide/object-lifecycle-mgmt.html
- Azure immutable blob storage: https://learn.microsoft.com/en-us/azure/storage/blobs/immutable-storage-overview
- Google Cloud Storage object lock: https://cloud.google.com/storage/docs/object-lock
- Resumable upload protocol: https://tus.io/
- OWASP file upload: https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html
