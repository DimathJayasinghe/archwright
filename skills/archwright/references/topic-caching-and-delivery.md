# Caching and content delivery

When to read this: a design has read-heavy or latency-sensitive paths, needs a cache, a CDN, or static and
media delivery, or must reason about cache invalidation, stampedes, and hot keys.

## Contents
1. When a cache is licensed
2. Where caches live
3. Strategies
4. Invalidation and expiry
5. Failure behavior
6. CDN and media delivery
7. Sizing

## 1. When a cache is licensed

Add a cache only when a number says the origin cannot meet a target: a read rate above what the database
serves comfortably, a latency target the origin misses, or an expensive computation reused many times.
Skewed popularity (a small set of keys takes most reads) makes caches effective. Write-heavy or
unique-per-request data does not benefit. State the expected hit rate as an assumption and show the effect
with the formula in `estimation.md`.

## 2. Where caches live

| Layer | Examples | Notes |
| - | - | - |
| Client | Browser cache, mobile local store | Controlled by HTTP cache headers; cannot be invalidated on demand |
| Edge | CDN | Best for static and cacheable responses; global latency win |
| Gateway or reverse proxy | Response cache | Simple for public GETs |
| Application, in process | Local map with size limit | Fastest; each instance has its own copy; stale between instances |
| Shared cache | Redis-family, Memcached | One copy for all instances; network hop; needs capacity planning |
| Database | Buffer pool, materialized view | Free, but bounded by the database |

## 3. Strategies

- Cache-aside: the application reads the cache, on a miss reads the store and fills the cache. Simple;
  the default.
- Read-through and write-through: the cache layer owns the store access. Cleaner code, vendor-dependent.
- Write-behind: acknowledge after the cache, persist later. Fast, but risks data loss; only for data you
  can lose or rebuild.
- Refresh-ahead: refresh popular keys before expiry. Smooths latency, costs extra reads.

## 4. Invalidation and expiry

Invalidation is the hard part. Options, from simplest to strictest: short TTL and accept staleness;
delete the key on write (race risk: a reader can refill an old value); versioned keys (new version, new
key); event-driven invalidation from change events. State the staleness bound in the requirements ("a
disabled link may redirect for up to 60 seconds"). Never let cache lifetime exceed a correctness bound
such as an expiry time or revocation. Add random jitter to TTLs so keys do not expire together.

## 5. Failure behavior

- Stampede (many requests miss one hot key at once): request coalescing (one loader, others wait),
  locks or leases, stale-while-revalidate, jittered expiry.
- Cold start: warm the cache before shifting traffic; protect the store with rate limits.
- Cache down: decide fail-open (go to the store, shed load if it overloads) or fail-closed. The store
  must survive the full read rate or load shedding must exist; if not, the cache is a hard dependency
  and belongs in the availability math.
- Negative caching (remember "not found" briefly) blunts probing, but invalidate on create.
- Hot keys: replicate the hot key, add a tiny in-process cache, or split the key.
- Poisoned or wrong entries: version keys, validate on read, and keep an operator purge path.
- Multi-tenant data: include the tenant in the key; a missing tenant prefix is a data leak.

Large-scale reference: Scaling Memcache at Facebook (https://www.usenix.org/conference/nsdi13/technical-sessions/presentation/nishtala).

## 6. CDN and media delivery

Serve static assets and cacheable public responses from a CDN with long TTLs and fingerprinted file names.
Keep large files in object storage; clients upload and download through time-limited signed URLs so bytes
do not pass through the API tier. Process media asynchronously (validate type, size, and content; strip
sensitive metadata; generate renditions) with a status field on the record. Private content needs signed
URLs or cookies with short lifetimes; check authorization before issuing them. For video, use adaptive
streaming with segmented files; transcoding is a queued, scalable worker pool. Egress is often the
largest cost line: estimate bytes per day (`estimation.md`).

## 7. Sizing

Working set = distinct hot items x average size x overhead (assume 1.5x to 2x for keys and structures,
then measure). Memory per node is bounded, so shard the cache by key with consistent hashing when the
working set exceeds one node. Track hit rate, evictions, memory, and latency; alert on a falling hit rate.
