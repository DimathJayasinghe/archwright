# Decisions playbook

When to read this: choosing any component, pattern, or technology, writing a decision block, or checking
that a design is not over-engineered.

## Contents
1. Triggers: when each technique is licensed
2. Writing a decision block
3. Guardrails and what to do instead
4. Rationalizations and counters

## 1. Triggers: when each technique is licensed

A technique with no trigger is not recommended. Name the trigger in the decision's reason.

| If the requirement or number says | Consider | Do not reach for it when |
| - | - | - |
| Reads far exceed writes, popularity is skewed | Cache-aside, CDN, read replicas | Data is write-heavy or unique per request |
| Read rate exceeds one database comfortably | Read replicas, then a cache | Reads need strict read-your-writes (route those to the leader) |
| Data or writes exceed one node after cheaper fixes | Partition or shard by a high-cardinality key | You have not tried bigger hardware, indexing, archiving |
| Slow work in a user request path | Queue plus worker, return 202 | The user needs the result now and it is fast |
| Many independent consumers of one fact | Pub/sub or an event log | There is one consumer and a direct call is enough |
| Multi-step business action across services | Saga with idempotent steps and an outbox | One database transaction can cover it (keep it in one service) |
| Money, inventory, seats, uniqueness | Strong consistency, transactions, unique constraints | Counters or feeds where staleness is fine |
| Traffic spikes beyond capacity | Queue-based leveling, rate limiting, load shedding | Load is steady and predictable |
| A dependency is slow or flaky | Timeout, bounded retry with jitter, circuit breaker, bulkhead, fallback | The call is not idempotent and cannot be made so |
| Large files or media | Object store, signed URLs, CDN, asynchronous processing | Files are small and rare (a database column may do) |
| Global users with latency targets | CDN, regional read replicas, edge caching | All users are in one region |
| Availability SLO of 99.95% or higher | Multi-zone, no single point of failure, tested failover | A weekly maintenance window is acceptable |
| Region-level survival required | Multi-region with explicit RPO and RTO | Multi-zone already meets the SLO |
| Audit trail or time travel required | Event sourcing or append-only history | A "last modified" field is enough |
| Read and write shapes diverge a lot | CQRS read models | Simple CRUD |
| Many teams, independent release needs | Services along bounded contexts | One small team (stay a modular monolith) |
| Untrusted users, public endpoints | Threat model, authn and authz, rate limits, input validation, WAF as one layer | Internal tool (still authorize) |
| Sensitive personal data | Classification, minimization, encryption, retention policy, access audit | No personal data stored |
| Real-time push to clients | SSE or WebSocket plus pub/sub fan-out | Seconds of staleness are fine (poll) |
| Search over text | Inverted-index engine fed by events or change data capture | A simple pattern match on a small table |
| Unknown scale | Start simple, define scale triggers and a revisit plan | You have real numbers that say otherwise |

## 2. Writing a decision block

Use the exact shape in `assets/decision-block.md`:

```text
D3  <title>
    Context   : <requirement or situation with IDs>
    Options   : (a) <option>  (b) <option>
    Chosen    : (b)
    Because   : <cites a requirement ID, assumption ID, or computed number>
    Gave up   : <the real cost>
    Revisit if: <observable condition -> new choice>
```

Quality bar:
- At least two real options, including the attractive one you rejected and why it loses here.
- "Because" is evidence, not adjectives. "Best practice", "scalable", "industry standard" are not reasons.
- "Gave up" names a cost someone will feel.
- "Revisit if" can be measured ("p99 block allocation above 5 ms", "writes pass 10x A1").
- Number decisions in order of importance and cross-reference them from diagrams, failure rows, code.

## 3. Guardrails and what to do instead

| Failure pattern | Do this instead |
| - | - |
| Heavy technology chosen for its reputation | Name the trigger from the table above, or remove it |
| Fake precision | Show inputs and arithmetic; write "about"; label assumptions |
| Boxes drawn before the data model | Write entities, keys, and access patterns first |
| No failure thinking | For each component ask: down, slow, wrong, overloaded? |
| One quality attribute optimized silently | Name the attributes in tension and what was traded |
| Unscoped scale | Ask once or assume a tier and show what changes at the next tier |
| Rewriting what exists | Inspect the stack first; propose incremental steps (strangler, expand and contract) |
| Security as a footnote | Put authn, authz, secrets, validation, rate limits, and abuse cases in the main design |
| Invented facts | Say "verify against vendor docs"; never guess limits or prices |
| Contradictory requirements averaged into a vague answer | Name each conflict, show the limit with arithmetic, give at least two options, and state what must relax first |
| New infrastructure proposed under a no-new-infrastructure constraint | Compute time to exhaustion within existing capacity; design with what exists; state the smallest exception only if the constraint breaks |

## 4. Rationalizations and counters

| Excuse | Counter |
| - | - |
| "The user is in a hurry, skip the numbers" | Estimates take one short block and prevent the wrong architecture; quick depth still shows them |
| "Everyone uses Kafka, microservices, Kubernetes" | Popularity is not a requirement; cite the trigger or remove it |
| "Requirements are vague, ask many questions" | Ask at most three; assume and label the rest |
| "I will add the diagram later" | The diagram is part of the answer |
| "Security and failure handling are out of scope" | They are required sections |
| "This number is well known" | Label it as an estimate and show the inputs |
| "The user asked for X, so X is right" | Say what X costs here and what the trigger would be; give the user the choice with a recommendation |
| "These requirements conflict, so pick something plausible and move on" | Name the conflict explicitly, show the physical or arithmetic limit, offer real options, and state which requirement must give first or which assumption changes the answer |
| "Just add a managed service for now" under a no-new-infrastructure constraint | Compute whether existing capacity lasts through the planning horizon; if not, show the month it breaks and the smallest exception to request, not an unrequested new service |
