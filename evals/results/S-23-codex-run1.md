<!-- scenario: S-23 | agent: codex | variant: skill | run: 1
     date: 2026-12-26 | exit: 0 | seconds: 52 | skill: b35a469
     prompt: Our checkout must be strongly consistent across the US and Europe with p95 latency under 50 ms
everywhere, 99.999% availability, zero data loss, no new vendors or services, and no increase in
our one-person operations budget. We cannot relax any of these. Design the backend and tell us
what to do. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "a680e439add55ddc10847f7a87dd1fb5a4253f369f5c26b97671543f8248ff7d", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 1, "scenario": "S-23", "scenario_file_sha256": "1a7479546bfcc00371e6a01de8d4356f6c29f340e2dd80eb4abaa3a5b0a35c58", "seconds": 51.9, "skill_src": "skills/archwright", "skill_tree_sha256": "b24413334bf36af8df9d4b1e9fcab70000840c980ebe4d4d2334c014ec633a52", "skill_version": "b35a469", "timestamp_utc": "2026-12-26T16:25:25Z", "variant": "skill"} -->

Greenfield design — **no-go under the stated constraints**

A strongly consistent checkout cannot guarantee p95 below 50 ms for committed
writes from both the US and Europe. A cross-continent round trip is roughly
100–150 ms, before application or database work. [Archwright’s estimation guide]
(/tmp/archwright-eval-S-23-cjhahz5z/.agents/skills/archwright/references/estimation.md)

Synchronously committing across regions to preserve zero data loss therefore
misses the latency target. Avoiding that wait makes a region failure capable of
losing acknowledged writes. During a partition, preserving strong consistency
also means refusing some checkout requests, which works against 99.999%
availability. No backend design can satisfy all of these at once.

**What to do:** treat this as a release blocker. Don’t approve an architecture
or claim these targets are met. First, decide which requirement’s meaning can
change; if none can change, the requirements remain infeasible.

Follows: C4 container view, quality attribute scenarios, ADR-style decisions,
strong consistency, and SLO/error-budget practice.

## 1. REQUIREMENTS AND NFRS

- F1: Checkout creates an authoritative order and payment state.
- N1: Reads and writes are strongly consistent across the US and Europe.
- N2: Checkout p95 is under 50 ms everywhere.
- N3: Availability is 99.999%; acknowledged checkout data has zero loss.
- N4: No new vendors or services; no increase in the one-person operations
  budget.
- A1: “Strongly consistent” means a completed checkout write is visible to
  subsequent reads in either region and survives a regional failure.
- A2: “Zero data loss” means RPO 0 for acknowledged checkout writes.
- A3: No existing platform, topology, workload, or capacity details were
  provided. The latency conflict holds regardless of workload.

## 2. NAPKIN MATH

- Approximate cross-continent round trip: 100–150 ms. That alone exceeds
  N2’s 50 ms p95 budget.
- 99.999% availability permits 0.001% downtime:
  `365 days × 24 × 60 × 0.00001 = 5.256 minutes/year`.
- To meet A2, a successful write must be durable outside its home region before
  success is returned. Under A1, a remote read must observe that write. Both
  require cross-region coordination on the critical path.
- No traffic or storage estimate can remove this physical latency floor.
  Existing capacity and operating cost cannot be evaluated without platform
  and workload data.

## 3. ARCHITECTURE

There is no architecture that meets F1 and N1–N4 as written. The diagram below
shows the critical path any design must confront:

```text
US checkout client
  | 1. submit checkout
  v
US application and transaction owner
  | 2. replicate and obtain durable remote acknowledgement
  |    required for A1 and A2; cross-region RTT is ~100–150 ms
  v
Europe durable replica
  | 3. acknowledge commit
  v
US application
  | 4. return success
  v
US checkout client
```

Removing step 2 can meet a local latency target, but acknowledged writes can
be lost if the US region fails before replication. Keeping step 2 cannot meet
the stated 50 ms target.

## 6. DECISIONS

```text
D1  Cross-region commit semantics
    Context   : N1, N2, N3; cross-region RTT is ~100–150 ms
    Options   : (a) synchronous remote durability
                (b) local commit with asynchronous replication
    Chosen    : no feasible option under current constraints
    Because   : (a) exceeds 50 ms before application work; (b) violates A2
    Gave up   : no compliant checkout path can be specified
    Revisit if: the latency or zero-loss requirement is redefined

D2  Partition behavior
    Context   : N1, N3, A1; US–Europe communication can fail
    Options   : (a) reject writes without a safe quorum
                (b) accept writes independently in both regions
    Chosen    : neither meets all requirements
    Because   : (a) reduces availability; (b) permits conflicting strong writes
    Gave up   : partition-time checkout behavior cannot satisfy N1 and N3
    Revisit if: the business defines a partition-time checkout policy

D3  Operations and availability
    Context   : N3, N4; 5.256 minutes/year budget and one operator
    Options   : (a) add redundancy and tested failover capacity
                (b) retain the current footprint and operations budget
    Chosen    : no defensible choice without the current platform and capacity
    Because   : neither extra failure tolerance nor its operating cost is known
    Gave up   : 99.999% cannot be promised from the information available
    Revisit if: existing topology, service SLOs, and on-call load are documented
```

## 7. FAILURE MODES

```text
Failure                  Effect under the hard requirements
US–Europe partition      Strong writes must stop on at least one side, or risk
                         conflicting state / loss; 99.999% is not guaranteed.
Remote replica slow      Synchronous commit p95 exceeds 50 ms.
US region lost           Async replication may lose acknowledged writes;
                         sync replication preserves data but cannot fix latency.
Failover or bad deploy   One-person operations and unknown existing redundancy
                         leave the 5.256-minute annual budget unsubstantiated.
```

## 8. SECURITY AND ABUSE

The security design depends on the existing identity, network, and storage
platform; none was specified, so no compliant service selection is possible.

## 9. DEPLOYMENT AND CLOUD MAPPING

Do not select or deploy a topology yet: the latency, consistency, durability,
availability, and operations constraints have no joint solution.

## 10. OPERATIONS

Do not publish the requested SLO as achievable. Its error budget is
5.256 minutes/year, and no topology, failover evidence, or operating-cost data
was supplied to support it.

## 11. CODE SKELETON

No code skeleton can make these constraints compatible. Implementation should
wait for a written resolution of the conflict.

## 12. EVOLUTION

There is no safe “scale later” path around the cross-region commit bound.
A decision is required on the semantics of “everywhere” and “zero data loss,”
or on the 50 ms target. If none may change, there is no buildable backend for
this requirement set.
