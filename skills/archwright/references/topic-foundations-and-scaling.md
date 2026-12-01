# Foundations and scaling basics

When to read this: explaining or reasoning about how a request travels, latency and throughput, vertical and
horizontal scaling, load balancing, stateless services, service discovery and gateways, storage engines, and
consistent hashing. Use it as the base layer when a design needs these ideas stated correctly.

## Contents
1. How a request travels
2. Latency and throughput
3. Vertical and horizontal scaling
4. Stateless services and sessions
5. Load balancing
6. Gateways and service discovery
7. Storage engines
8. Consistent hashing
9. Order of scaling moves

## 1. How a request travels

Typical path: the client resolves a name through DNS (cached at several layers; changes take time to
spread, set TTLs to match how quickly you must move traffic), opens a TCP connection, negotiates TLS (extra
round trips; connection reuse and modern protocol versions cut them), and sends an HTTP request. At the edge
a CDN or load balancer terminates TLS, applies limits, and forwards the request to an application instance,
which reads and writes data stores and calls other services, then returns a response. Each hop adds latency
and a failure mode; put the hops that matter on the diagram and label them.

## 2. Latency and throughput

Latency is time for one request; throughput is requests per unit time. They are linked by concurrency
(Little's Law: requests in flight = arrival rate x time in system), so doubling latency at the same
arrival rate doubles the work in flight and can exhaust pools. Report percentiles, not averages: p50 shows
the typical case, p99 shows the tail that users and fan-out calls feel. Queues near saturation make
latency climb steeply, so size for headroom (keep steady utilization well below the limit) and set
concurrency limits. Orders of magnitude and arithmetic are in `estimation.md`.

## 3. Vertical and horizontal scaling

| Move | Gives | Limits |
| - | - | - |
| Vertical (bigger machine) | No code change, strong consistency kept | Hardware ceiling, single point of failure, downtime on resize |
| Horizontal (more machines) | Capacity and fault tolerance without a ceiling | Needs stateless tiers or partitioned state, coordination, more operations |

Scale vertically first when it is cheap and safe; scale horizontally when the ceiling, the cost curve, or
availability requires it. Databases are the hard part; see `topic-data-stores.md` and
`topic-consistency-and-scale.md`.

## 4. Stateless services and sessions

A stateless service keeps no per-user state between requests in its own memory or disk, so any instance can
serve any request and instances can be added, replaced, or killed freely. Move state out: sessions to a
shared store or signed tokens, files to object storage, jobs to queues, caches to a shared cache. Sticky
sessions are a fallback, not a design. Configuration comes from the environment; logs go to a stream; startup
is fast and shutdown is graceful (finish in-flight work, stop taking new work). These are the twelve-factor
habits (https://12factor.net/).

## 5. Load balancing

- Layer 4 balances connections (fast, protocol-agnostic); layer 7 understands HTTP (routing by path or
  header, TLS termination, retries, header rewriting, web application firewall integration).
- Algorithms: round robin (simple, fair for similar requests), least connections or least load (uneven
  request cost), weighted (mixed instance sizes), hash by key (affinity, cache locality), power of two random
  choices (cheap and robust against uneven load).
- Health checks: shallow checks decide "alive", deeper readiness checks decide "may take traffic". Do not make
  the health check depend on a flaky dependency, or one outage removes every instance at once.
- Connection draining on deploys; slow start for new instances; zone-aware routing; limits on retries
  at the balancer so it does not multiply load.
- The balancer itself must not be a single point of failure: use a managed or redundant pair.

## 6. Gateways and service discovery

An API gateway is the single entry for external traffic: authentication, rate limits, request validation,
routing, and response shaping. Keep business logic out of it. Backend-for-frontend gateways tailor responses
per client type. Inside a cluster, services find each other through DNS names or a registry, with client-side
or sidecar load balancing; health and removal of dead instances must be automatic. A service mesh adds mutual
TLS, retries, and telemetry between services at the cost of another platform component; license it with a
count of services and a concrete need, not by default.

## 7. Storage engines

| Engine type | Strength | Weakness | Typical systems |
| - | - | - | - |
| B-tree | Fast reads and range scans, in-place updates | Random writes cost more; write amplification on large pages | Most relational databases |
| LSM tree (log-structured merge) | High write throughput through sequential writes and compaction | Read amplification; compaction pauses and space overhead | Many wide-column and key-value stores |
| Column-oriented | Fast scans and aggregation over a few columns, good compression | Slow single-row updates | Analytical warehouses |
| In-memory | Lowest latency | Capacity and durability limits | Caches, sessions, leaderboards |

Choose by workload shape: point reads and transactions favor B-trees; ingest-heavy logs and time series
favor LSM; analytics favors columnar. Always keep a write-ahead log or equivalent for durability.

## 8. Consistent hashing

Plain modulo hashing (key mod N) remaps almost every key when N changes. Consistent hashing places nodes
and keys on a ring so adding or removing a node moves only about 1/N of the keys; virtual nodes (many points
per node) smooth the distribution and let you weight bigger machines. Used for cache clusters, partitioned
stores, and sticky routing. Replicas go on the next distinct nodes along the ring. Hot keys still need their
own handling (split the key, replicate, or cache locally).

## 9. Order of scaling moves

1. Measure and find the first bottleneck. 2. Fix inefficiency: queries, indexes, N+1, payload size,
connection reuse. 3. Cache and use a CDN for repeated reads. 4. Scale stateless tiers horizontally behind
a balancer. 5. Add read replicas for read-heavy data. 6. Move slow work to queues. 7. Partition data last.
Each step names the number that licenses it and the number at which to revisit it.
