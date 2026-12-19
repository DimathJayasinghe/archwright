# Design workflow

When to read this: running a design from a vague idea to a finished answer, choosing the mode and depth,
deciding which questions to ask, or checking exit criteria between phases.

## Contents
1. Modes
2. Depth levels
3. Questions policy
4. Scale tiers
5. The seven phases

## 1. Modes

| Mode | Trigger | Difference |
| - | - | - |
| Greenfield design | "Design X", "How should I build X" | Full seven phases |
| Review | "Review or audit my architecture or repo" | Inspect first (`review-mode.md`); risk list, not a redesign |
| Explain | "Explain or visualize this codebase" | As-is diagram and flows, decision archaeology, weaknesses |
| Scale-up or migration | "It is slow, costly, or falling over", "move to the cloud" | Start from measurements; incremental steps with rollback |
| Decide | "Postgres or Dynamo? Kafka or SQS?" | Short decision block with criteria and trigger; no full design |
| Cloud mapping and hosting | "Host this on AWS", "cheapest way to run this" | `hosting-models.md`, `cloud-mapping.md`, `cloud-foundations.md` |
| Cost review | "Why is our bill high?" | Cost drivers by category, ranked savings with risk |

Say which mode you chose in the first line of the answer.

## 2. Depth levels

| Depth | Output |
| - | - |
| Quick | Sections 1 to 3, 6, 7 in short form plus one line each for 8 and 9 (exact list: `output-contract.md` section 2). About two screens. No code skeleton unless asked. |
| Standard (default) | All twelve sections of the output contract. |
| Deep | Standard plus two full options compared, capacity per tier, a threat model table, a migration plan, and a cost estimate. |

## 3. Questions policy

Ask only questions whose answers would change the design materially. At most three, in one message,
each with a stated default ("assuming about 10^5 daily users unless you say otherwise"). One of them is
the target platform if it is unknown. If the user cannot or does not answer, proceed with the defaults and
label them as assumptions. Never stall on questions.

## 4. Scale tiers

If no scale is given, design for a stated tier and say what changes at the next one:

- Prototype: under about 10^3 users. One service, one database, a managed host, no queues.
- Growth: about 10^5 users. Cache, read replica or managed database features, a queue for slow work,
  basic observability, automated deploys.
- Large: 10^7 users or more. Partitioning, multi-zone everywhere, dedicated platform capabilities,
  strict SLOs, cost engineering.

Never apply large-tier machinery to a small-tier need.

## 5. The seven phases

| Phase | Do | Exit criterion |
| - | - | - |
| 1. Requirements | Separate functional scope, quality attributes as measurable scenarios, constraints (team, budget, stack, compliance, platform), non-goals; name contradictory requirements and hard limits instead of averaging them | Requirements table; every NFR has a measure; assumptions listed; hard constraints recorded as N-items |
| 2. Estimates | Users, actions, requests per second (average and peak), storage with replication, bandwidth, working set | Each number shows inputs and arithmetic and a "so what" |
| 3. API and data model | Core operations, entities, keys, access patterns, read to write ratio, consistency per operation, before choosing datastores | Entities and access patterns listed |
| 4. High-level design | Simplest design that meets requirements; choose the style from triggers; draw it; ask what breaks first at the estimated load and fix only that; repeat; then map to the platform | Diagram, flow, each component tied to a number or requirement, deployment mapping present |
| 5. Deep dives | The one to three hardest parts (hot key, ordering, money, fan-out, ID generation, migration) at low-level depth | Options, choice, and trade-off for each |
| 6. Failure, security, operations | For each component: down, slow, wrong, overloaded; threats and abuse; SLOs, metrics, alerts; rollout and migration | Failure table; security notes; operations notes |
| 7. Review and evolution | Re-check against requirements; list risks and revisit triggers; phased path (version one, then what changes at 10x) | Every requirement maps to a design element; open risks listed |

Do not draw boxes or name technologies before phases 1 to 3 are done. If the user wants a quick
answer, compress the phases; do not skip them.
