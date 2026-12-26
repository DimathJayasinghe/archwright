# Archwright skill build guide

The brief for agents (and humans) building the `archwright` skill. Read it fully before writing
any skill file. Companion files: [`knowledge-inventory.md`](knowledge-inventory.md) (what the
skill must know) and [`sources.md`](sources.md) (what we verified).

## Contents

0. Rules for the building agents
1. Mission and success criteria
2. Non-goals
3. Format constraints (Agent Skills spec)
4. Repository and skill layout
5. SKILL.md plan
6. The design workflow the skill teaches
7. Operating modes and depth
8. **Output contract: terminal artifacts** (the most important section)
9. Reasoning standard (the "why this approach" rule)
10. Cross-agent compatibility
11. Authoring rules for reference files
12. Evaluation plan
13. Milestones and task breakdown
14. Open questions for the owner
15. Definition of done

---

## 0. Rules for the building agents

1. Read `AGENTS.md` first. Its rules (own words, verify before citing, tool-neutral skill content,
   size limits) apply to everything below.
2. The skill's job is to make *another* agent produce better architecture. Every file you add must
   change that agent's behavior or give it facts it needs. Cut anything that does neither.
3. Test first. Before writing guidance, run the baseline scenario with no skill and record what
   the agent does wrong (section 12). Write the smallest guidance that fixes the observed failure.
4. Keep the skill small at the top and deep underneath: `SKILL.md` is a router and a contract;
   knowledge lives in `references/` and is loaded only when needed.
5. When unsure, write down the question in section 14 instead of guessing.

---

## 1. Mission and success criteria

**Mission.** Given a requirement, a scope, or an existing codebase, make any capable coding agent
act like a careful senior system architect: analyze the need, quantify it, design the simplest
system that meets it, make robust and durable choices, and explain every key choice. Output is
readable in a terminal with no extra tools.

**The skill succeeds when an agent using it, compared with the same agent without it:**

| # | Criterion | How we measure it |
| - | - | - |
| S1 | States requirements and NFRs as measurable targets, and lists assumptions and non-goals | Rubric item in every eval |
| S2 | Shows capacity arithmetic with labeled assumptions, and the numbers drive the design | Rubric item |
| S3 | Starts with the simplest viable design and names the trigger for each added complexity | Rubric item; "no unjustified Kafka/microservices/sharding" check |
| S4 | Gives, for every key decision: options, choice, reason tied to a requirement or number, what was given up, revisit trigger | Decision-block lint plus rubric |
| S5 | Covers failure modes, security/abuse, observability, and delivery, not only the happy path | Rubric item |
| S6 | Produces the terminal artifacts in section 8, within width limits, readable without color | Lint script plus rubric |
| S7 | Produces a backend code skeleton consistent with the design and the user's stack, with decision tags | Rubric item |
| S8 | Does not invent facts (limits, prices, benchmarks); marks estimates; asks or assumes explicitly when requirements are missing | Rubric item |
| S9 | Works across at least three different agent products without edits | Cross-agent smoke test |
| S10 | Maps the neutral design to the user's cloud or hosting platform (AWS, Azure, Google Cloud, others), with zones, network, identity, cost drivers, and "verify" flags on volatile facts | Rubric item; scenarios S-13 to S-16 |
| S11 | Can recommend and compare any mainstream architecture style and says when a style is the wrong tool | Rubric item |

---

## 2. Non-goals

- Not a tutorial or course. It does not teach concepts at length; it applies them and cites.
- Not a code generator for whole applications. The code skeleton shows structure, contracts,
  and the resilience-critical parts, not a full implementation.
- Not a full infrastructure-as-code generator in v1. It gives the infrastructure structure (accounts,
  network, services, environments) and points to the right IaC tool; snippets only when asked.
- Not vendor advocacy. It recommends managed vs self-hosted by trade-off, and names concrete
  products as examples only.
- Not legal, compliance, or financial advice. It flags such topics for expert review.
- No dependency on any single agent product, plugin system, renderer, or network access.

---

## 3. Format constraints (Agent Skills spec)

Source: <https://agentskills.io/specification> (read in full on 2026-12-01).

- A skill is a directory containing `SKILL.md` with YAML frontmatter followed by Markdown.
- `name`: required, 1-64 chars, lowercase letters, digits and single hyphens, no leading or
  trailing hyphen, no `--`, and it **must match the directory name**. Ours: `archwright`.
- `description`: required, 1-1024 chars, says what the skill does **and when to use it**, with
  keywords that help an agent match tasks. This is the only text loaded for every installed skill
  at startup, so it is the trigger. Draft in section 5.
- Optional: `license` (use `MIT`), `compatibility` (<= 500 chars), `metadata` (string map),
  `allowed-tools` (experimental; avoid, support varies).
- Optional directories: `scripts/`, `references/`, `assets/`.
- Progressive disclosure: metadata always loaded, `SKILL.md` body loaded on activation,
  everything else loaded on demand. The spec asks for `SKILL.md` under 500 lines (recommended body
  under about 5,000 tokens) and file references one level deep from `SKILL.md`. Tell the agent
  exactly when to open each reference file.
- Validate with the spec's reference library
  ([`skills-ref validate ./archwright`](https://github.com/agentskills/agentskills/tree/main/skills-ref))
  and with our own lint (section 12).

---

## 4. Repository and skill layout

```
archwright/                      (repo root)
├── README.md  AGENTS.md  LICENSE
├── docs/                        research and this guide (not shipped to agents at runtime)
├── skills/
│   └── archwright/              <- the installable skill; directory name == frontmatter name
│       ├── SKILL.md             router + workflow + output contract summary (< 500 lines)
│       ├── references/
│       │   ├── workflow.md              phase-by-phase procedure with exit criteria
│       │   ├── output-contract.md       full spec of terminal artifacts (section 8)
│       │   ├── requirements-nfr.md      NFR checklist, quality attribute scenarios, SLOs
│       │   ├── estimation.md            napkin math method, reference numbers, templates
│       │   ├── decisions-playbook.md    Part C triggers, how to write decision blocks
│       │   ├── data-and-storage.md      SQL/NoSQL, indexes, replication, sharding, IDs, consistency
│       │   ├── scaling-and-caching.md   load balancing, stateless, cache, CDN
│       │   ├── communication.md         APIs, queues, pub/sub, real-time, sagas, outbox
│       │   ├── reliability.md           redundancy, resilience patterns, backpressure, DR, SLOs
│       │   ├── security-privacy.md      authn/authz, secrets, threat model, privacy, abuse
│       │   ├── architecture-styles.md   inventory Part F: styles, fit, anti-fit, migration styles
│       │   ├── hosting-models.md        inventory G1: hosting decision matrix and selection rules
│       │   ├── cloud-mapping.md         inventory G2: capability to AWS/Azure/GCP/OSS service map
│       │   ├── cloud-foundations.md     inventory G3-G8: accounts, network, IAM, cost, IaC, migration
│       │   ├── delivery-ops.md          testing, CI/CD, migrations, observability, incidents
│       │   ├── cost-and-evolution.md    FinOps, build vs buy, evolutionary architecture
│       │   ├── diagrams.md              terminal diagram toolkit and examples
│       │   ├── code-skeletons.md        skeleton patterns per language/framework family
│       │   ├── review-mode.md           how to inspect a repo and review an architecture
│       │   └── designs/                 reference designs (Part D), one file each
│       ├── scripts/                     stdlib-only helpers (section 8.8)
│       │   ├── napkin.py                capacity and availability calculator
│       │   ├── lint_output.py           checks an answer against the output contract
│       │   └── diagram.py               optional box/arrow text renderer
│       └── assets/
│           ├── design-template.md       the output skeleton to fill in
│           ├── decision-block.md        one decision block
│           └── nfr-table.md             requirements table template
├── evals/
│   ├── scenarios/               prompts plus rubric per scenario
│   ├── baselines/               recorded runs WITHOUT the skill
│   └── results/                 recorded runs WITH the skill
└── tools/                       dev-only: packaging, cross-agent install, validators
```

Rules: reference files are one level deep from `SKILL.md`, each begins with a one-line "When to
read this", and files over 100 lines carry a table of contents. Scripts are stdlib-only and called
through their interpreter in prose (`python3 scripts/napkin.py`), never by bare path.

---

## 5. SKILL.md plan

Target: 250-400 lines. Contents, in order:

1. Frontmatter.
2. **Purpose and the one-paragraph method** (requirements, numbers, simplest design, find the
   bottleneck, fix, repeat; every box and arrow is a decision with an alternative).
3. **Mode selection** (section 7): which mode applies and how to ask for missing inputs.
4. **The workflow in compact form** (section 6), each phase with its exit criterion and the
   reference file to open for depth.
5. **The output contract in compact form** (section 8): the ordered section list, the
   non-negotiable formatting rules, and a pointer to `assets/design-template.md`.
6. **The reasoning standard** (section 9) in a few lines.
7. **Guardrails** (inventory Part E) as a short list of what not to do, each paired with the
   behavior to do instead.
8. **Reference routing table**: "If the design touches X, read `references/Y.md`."
9. **Done checklist**: what to verify before presenting the answer (run the lint script if a shell
   is available; otherwise self-check against the list).

**Draft frontmatter** (verify the length is <= 1024 chars before committing):

```yaml
---
name: archwright
description: >-
  Designs and reviews backend system architecture. Use when asked to design, scale, review,
  or explain a system, service, API, or data pipeline, or to choose databases, caching,
  queues, consistency, or failure handling. Turns requirements into measurable targets and
  napkin-math capacity, picks the simplest robust design, and shows its reasoning in the
  terminal: text architecture diagram, request flow, decision records with rejected options,
  failure-mode table, and a backend code skeleton. Also reviews an existing codebase for
  reliability, scalability, durability, security, and cost risks.
license: MIT
metadata:
  version: "0.1"
---
```

Guidance form (from the skill-writing discipline we follow): where the observed failure is
"agent skips a step under pressure" (for example, skipping estimates when the user is in a hurry),
use a prohibition plus a rationalization table. Where the failure is "output has the wrong shape,"
use a positive recipe or template that states what the output *is*. Do not use soft wording like
"prefer" or "consider" for steps that must happen.

---

## 6. The design workflow the skill teaches

Seven phases, in order. Each has an exit criterion the agent checks before moving on. Skipping to
boxes and technologies before phases 1-3 is the most common failure and the skill must block it.

| Phase | Do | Exit criterion |
| - | - | - |
| 1. Requirements | Separate functional scope, quality attributes (NFRs), constraints (team size, budget, existing stack, compliance), and non-goals. Write NFRs as measurable scenarios. Ask at most 3 blocking questions (one of them is the target platform: which cloud or hosting, or none); for everything else state an assumption. | Requirements table exists; every NFR has a measure; assumptions listed |
| 2. Estimates | Napkin math: users, actions, requests per second (average and peak), storage growth with replication, bandwidth, working-set size for caches, rough cost tier. | Each number shows inputs and arithmetic; at least one "so what" per number (what it forces) |
| 3. API and data model | Core operations, entities, keys, and the access patterns, **before** choosing datastores. Read/write ratio, consistency needs per operation. | Entities and access patterns listed; consistency per operation stated |
| 4. High-level design | Start with the simplest design that meets the requirements and choose the architecture style from the triggers (inventory Part F). Draw it. Then ask "what breaks first at the estimated load?" and fix only that. Repeat. Finally map the neutral design to the target platform (inventory Part G): hosting model, services, zones, network, identity, cost drivers. | Diagram plus flow; each added component tied to a number or requirement; deployment mapping present |
| 5. Deep dives | Pick the one to three hardest parts (hot key, ordering, money, fan-out, ID generation, migration) and design them at LLD depth. | Each deep dive has options, choice, trade-off |
| 6. Failure, security, operations | For every component: down, slow, wrong, overloaded? Threats and abuse cases. SLOs, metrics, alerts, runbook hooks. Deployment and migration plan. | Failure-mode table; security notes; observability and rollout notes |
| 7. Review and evolution | Re-check against requirements, list risks and the "revisit when" triggers, and a phased path (v1, then what changes at 10x). | Traceability: every requirement maps to a design element; open risks listed |

**Scale tiers.** If the user gives no scale, ask once; if no answer, design for a stated tier and
show what changes at the next one. Suggested tiers: prototype (<10^3 users), growth (~10^5),
large (~10^7+). Different tiers justify different technology; never apply large-tier machinery to
a small-tier need.

---

## 7. Operating modes and depth

**Modes** (the skill picks one from the user's request and says which):

| Mode | Trigger | Key difference |
| - | - | - |
| Greenfield design | "Design X", "How should I build X" | Full seven phases |
| Review | "Review/audit my architecture/repo" | Inspect first (section on review mode below); produce risk list, not a redesign |
| Explain | "Explain/visualize how this codebase works" | Read the repo; produce diagram and flow of what *is*, then the rationale it implies and where the design is weak |
| Scale-up / migration | "We have N users, it is slow/expensive/falling over" | Start from measurements and bottleneck; propose incremental steps with rollback |
| Decide | "Postgres or Dynamo? Kafka or SQS?" | Short decision block with criteria and trigger; no full design |
| Cloud mapping and hosting | "Host this on AWS/Azure/GCP", "cheapest way to run this", "VPS or PaaS?" | Hosting-model matrix, service mapping, zone and network layout, cost drivers with order-of-magnitude estimate; vendor facts flagged "verify" |
| Migration and modernization | "Move this to the cloud", "break up this monolith" | Strategy per workload (rehost, replatform, refactor, replace, retire, retain), landing zone, data migration with rollback, strangler routing |
| Cost review | "Why is our bill high?" | Cost drivers by category (egress, NAT, managed premium, logging, idle resources), ranked savings with risk |

**Review and explain mode procedure** (put the detail in `references/review-mode.md`):
1. If file access exists, inspect before answering: build files and dependency manifests,
   entry points and routing, data layer (schemas, migrations, ORM models), configuration and
   environment, queues/jobs, infrastructure files, tests, CI, existing docs and ADRs.
2. Build the as-is picture: components, data stores, sync and async flows, external dependencies.
   Mark anything inferred rather than observed as `(inferred)`.
3. Draw the as-is container diagram and the two or three most important flows.
4. Explain why the design probably looks like this (decision archaeology), then list risks by
   severity with evidence (file and line when possible).
5. Propose incremental changes, each with a trigger, cost, and rollback (strangler-style), not a
   rewrite.
6. If there is no file access, ask the user to paste the structure or key files.

**Depth levels** (user may say "quick", "standard", "deep"; default standard):

| Depth | Output |
| - | - |
| Quick | Sections 1-3, 6, 7 in short form (requirements 3-6 lines, one diagram, 3-4 full decision blocks, top 5 failure modes) plus one line each for sections 8 and 9. No code skeleton unless asked. Exact list: `skills/archwright/references/output-contract.md` section 2 (single definition). |
| Standard | All sections of section 8. |
| Deep | Standard plus alternatives analysis (two full options compared), capacity per tier, threat model table, migration plan, and cost estimate. |

**Questions policy.** Ask only questions whose answers would change the design materially, at
most three, in one message, each with a stated default ("assuming 10^5 daily users unless you
say otherwise"). If the user cannot answer, proceed with the defaults and label them.

---

## 8. Output contract: terminal artifacts

This is the central deliverable. The user asked that the skill produce good artifacts **in the
terminal**: describe the backend, visualize the architecture, and give the reasoning for the
approach. Every design answer follows this contract. `references/output-contract.md` holds the
full version; `assets/design-template.md` holds a fill-in skeleton.

### 8.1 Formatting rules (non-negotiable, because the answer must render everywhere)

1. Plain monospace text in Markdown. Diagrams and code go in fenced code blocks.
2. Width: at most **100 columns** for diagrams and tables (aim for 80). Wrap prose naturally.
3. **No meaning carried by color, emoji, or images.** Color may be added by the terminal but the
   text must read the same without it.
4. Use Unicode box-drawing characters by default (`┌ ─ ┐ │ └ ┘ ┬ ▶ ▼`). Provide or be ready to
   produce an ASCII-only variant (`+ - | > v`) on request or when the user's terminal garbles
   Unicode. Never mix the two in one diagram.
5. **Mermaid is optional and secondary**: offer it after the text diagram ("here is the same
   diagram as Mermaid if you paste it into a renderer"). Never depend on a renderer or any tool
   being installed to deliver the primary artifact.
6. Label every arrow with what flows (verb plus data) and, where it matters, sync vs async.
7. Number decisions (`D1`, `D2`...), requirements (`F1`, `N1`...), assumptions (`A1`...), and
   risks (`R1`...), and cross-reference them. Traceability is the point.
8. Lead with the answer: a three-line summary first, detail after.

### 8.2 Required sections, in order

| # | Section | Contents |
| - | - | - |
| 0 | Header and summary | Title, mode, depth, scale tier. Three-line summary: what we are building, the shape of the design, the one or two decisions that matter most. |
| 1 | Requirements and NFRs | Table of functional requirements, NFRs (with measures), constraints, non-goals; list of assumptions. |
| 2 | Napkin math | Inputs, arithmetic, and "this forces..." conclusions. |
| 3 | Architecture diagram | Container-level (C4 level 2 style) text diagram with legend. Add a system-context diagram for larger designs. |
| 4 | Data model and API | Entities, keys, indexes, access patterns, consistency per operation; main endpoints or events with idempotency and error behavior. |
| 5 | Request flows | Sequence diagram for the main write path and main read path (plus any critical async flow). |
| 6 | Decisions | One decision block per key decision (format below). |
| 7 | Failure modes | Table: component, failure, effect, detection, mitigation, residual risk. |
| 8 | Security and abuse | Short threat table or checklist tied to trust boundaries. |
| 9 | Deployment and cloud mapping | Hosting model and why; neutral component to concrete service mapping (user's platform in depth, or a compact AWS/Azure/Google Cloud table); zone and region layout; network boundaries; identity and secrets approach; cost drivers with an order-of-magnitude estimate; items flagged "verify" (quotas, prices, SLAs). |
| 10 | Operations | SLOs and SLIs, key metrics and alerts, rollout and migration plan, runbook hooks, cost note. |
| 11 | Code skeleton | Backend skeleton in the user's stack (see 8.6). |
| 12 | Evolution | What changes at 10x, risks, and the "revisit when" triggers; open questions. |

At **quick** depth the answer holds sections 1-3, 6, and 7 in short form, plus one line each for sections 8 and 9; sections 4, 5, 10, 11, and 12 are left out unless asked. No section is silently dropped at
standard depth; if a section does not apply, say "not applicable because...".

### 8.3 Diagram rules

- One idea per diagram. Containers (deployable units and data stores) in the main diagram; do not
  put classes in it.
- Boxes carry name plus technology or role plus any scale hint ("stateless x3 zones").
- Show data stores, queues, caches, and external systems as distinct boxes. Mark trust boundaries
  with a dashed line or a labeled box edge when security matters.
- Include numbered steps on arrows that match the sequence diagram.
- Provide a legend only for symbols not obvious from labels.
- Keep a diagram under about 25 lines; split rather than shrink.
- Generate diagrams carefully: borders must line up in a monospace font. If a shell is available,
  `scripts/diagram.py` can render boxes and arrows to guarantee alignment; otherwise draw by hand
  and re-check each border column.

### 8.4 Decision block format

Use this exact shape for every key decision. It is the compact form of an ADR (Nygard and MADR
lineage; see `sources.md`).

```
D3  Redirect status code
    Context   : need click analytics and the ability to expire links (F3, N3)
    Options   : (a) 301 permanent   (b) 302 temporary
    Chosen    : (b) 302
    Because   : browsers cache a 301, so later clicks never reach us and cannot be counted or
                expired; the extra origin load is absorbed by the cache (A2: ~90% hit rate)
    Gave up   : browser-side caching; roughly 10x more requests reach the origin
    Revisit if: analytics leaves scope and links become immutable -> switch to 301
    Risk      : R2 cache outage doubles origin load (see failure table, row 2)
```

Rules: the "Because" line must cite a requirement ID, an assumption ID, or a number. "Best
practice", "industry standard", and "scalable" are not reasons. "Gave up" must name a real cost.
"Revisit if" must be an observable trigger, not "if needed". Each decision lists at least two real
options, and a decision with only one option is not a decision (cut it or find the alternative).

### 8.5 Failure-mode table format

```
 # Component      Failure              Effect                 Detect             Mitigate
 1 Cache (Redis)  node down            origin load up ~10x    hit-rate alert     3 nodes, circuit
                                                                                 breaker, shed load
 2 KV store       zone loss            1/3 replicas gone      replica-lag alert  quorum reads, 3 AZ
 3 ID service     unavailable          cannot create links    health check       local id blocks of
                                       (reads unaffected)                        1M ids last hours
```

Include at least one row per component and one for each external dependency. Add "slow" and
"wrong data" failures, not only "down". State the residual risk after mitigation.

### 8.6 Code skeleton rules

- Use the user's language and framework if known (inspect the repo or ask); else default to
  TypeScript or Python and say so.
- Show: module layout, the public interface (routes or handlers, request and response types),
  the repository or port interfaces, the core handler for the most important path, the
  resilience-critical pieces (timeouts, retry policy, idempotency key handling, transaction
  boundary), and the data schema or migration for the key tables.
- Tag every non-obvious line with the decision it implements (`# D3`). This links code to
  reasoning.
- Do not generate boilerplate. Mark omitted parts as `# ...` and say what goes there.
- The skeleton must be runnable-looking and consistent with the diagram: same component names,
  same flows.

Example fragment (decision tags tie the code to section 6):

```python
# redirect handler. D1 KV store, D2 cache-aside, D3 302, D5 click event off the critical path
def redirect(code: str) -> Response:
    if not CODE_RE.fullmatch(code):                    # cheap reject before any I/O (abuse, N3)
        return not_found()
    url = cache.get(code)                              # D2: ~1 ms on hit
    if url is None:
        url = store.get(code, timeout_s=0.05)          # D1: 50 ms budget, inside p99 target (F2)
        if url is None:
            cache.set(code, NOT_FOUND, ttl_s=60)       # negative cache: stops random-code probing
            return not_found()
        cache.set(code, url, ttl_s=3600)               # links are immutable, so TTL is a safety net
    events.publish_nowait(ClickEvent(code, now()))     # D5: never block the redirect on analytics
    return redirect_302(url)                           # D3
```

### 8.7 Worked example (target quality bar)

This is a condensed example of the expected shape. It is illustrative: numbers are assumptions.

````text
ARCHWRIGHT · URL shortener · mode: greenfield · depth: standard · tier: growth (~10^8 links/month)

SUMMARY
  Read-heavy key-value service (~100 reads per write). Stateless API + cache + partitioned KV store.
  Two decisions matter most: how codes are generated (D1) and 302 vs 301 (D3).

1. REQUIREMENTS
  ID  Type   Requirement                          Target / measure
  F1  func   create a short link                  p95 < 300 ms
  F2  func   redirect code -> long URL            p99 < 50 ms at origin
  F3  func   optional expiry, click counts        counts may lag up to 1 min
  N1  avail  redirects almost never fail          99.95% monthly (budget ~22 min)
  N2  durab  acknowledged links are never lost    RPO 0 for acknowledged writes
  N3  secur  hard to enumerate, abuse-resistant   rate limits, destination scanning
  Non-goals  : editing a link after creation, rich dashboards.
  Assumptions: A1 100M new links/month. A2 100 redirects per link; ~90% cache hit. A3 peak = 3x avg.

2. NAPKIN MATH (A1-A3)
  writes   : 100M / (30 x 86,400 s) ~ 40/s          -> trivial for any store
  redirects: 40/s x 100 ~ 4,000/s avg, ~12,000/s peak -> cache-first; 1 DB node is not safe (N1)
  storage  : 100M x 12 months x 5 yr = 6B rows x ~500 B = ~3 TB; x3 replicas = ~9 TB
             -> too big for comfort on one node, but data is simple key-value -> partition by code
  hot set  : assume 1% of links ~ 60M x 500 B ~ 30 GB -> fits in a small cache cluster

3. ARCHITECTURE (container level)
````

```text
 Client (browser / app)
    │  GET /Qm4tB8z  ·  POST /links
    ▼
 ┌──────────────────────────────────┐
 │ Load balancer (2+ instances)     │
 └────────────────┬─────────────────┘
                  ▼
 ┌──────────────────────────────────┐  4 ids  ┌────────────────────────────────┐
 │ API servers (stateless, 3 zones) │────────▶│ ID block service (counter, HA) │
 └───┬─────────────┬───────────┬────┘         └────────────────────────────────┘
     │ 1 get       │ 2 on miss │ 3 click event (async)
     ▼             ▼           ▼
 ┌────────┐   ┌────────────┐  ┌───────────────┐       ┌──────────────────────┐
 │ Cache  │   │ KV store   │  │ Event stream  │──────▶│ Count job            │
 │ Redis  │   │ code → url │  └───────────────┘       │ per-link counts      │
 └────────┘   │ 3 replicas │                          └──────────────────────┘
              └────────────┘
```

````text
4. DATA MODEL / API
  links(code PK, long_url, created_at, expires_at)   access: point lookup by code only
  POST /links {url, ttl?} -> 201 {code}   (Idempotency-Key header supported)
  GET  /{code}            -> 302 Location | 404 | 410 (expired)

5. FLOW: redirect (read path)
````

```text
 Client              API              Cache           KV store           Stream
    │─ GET /Qm4tB8z ─▶│                 │                 │                 │
    │                 │─── get code ───▶│                 │                 │
    │                 │◀╌ url  (hit) ╌╌╌│                 │                 │
    │                 │──── get code  (only on miss) ────▶│                 │
    │                 │◀╌╌╌╌╌╌╌╌╌╌╌╌╌╌ url ╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌│                 │
    │                 │─ set, TTL 1 h ─▶│                 │                 │
    │                 │─────────────── click event (no wait) ──────────────▶│
    │◀╌╌ 302 + url ╌╌╌│                 │                 │                 │
```

````text
6. DECISIONS
  D1  Code generation
      Options   : (a) hash + truncate  (b) counter -> shuffle -> base62  (c) random + unique retry
      Chosen    : (b)
      Because   : (a) collides early (birthday bound ~ sqrt of 3.5e12 space), so every insert needs
                  a check-and-retry; (b) is collision-free by construction; 62^7 ~ 3.5e12 >> 6B (A1)
      Gave up   : a counter dependency (mitigated: each API server reserves 1M-id blocks)
      Revisit if: ID service becomes a bottleneck at >10x writes -> switch to (c)
  D2  Cache-aside Redis in front of KV store        (reason: A2, F2, N1; links immutable)
  D3  302 not 301                                   (block shown in 8.4)
  D4  KV store partitioned by hash(code), 3 replicas (reason: point lookups only; random codes
      balance load; replication meets N1/N2; rejected: date partitioning -> hot "today" shard)
  D5  Click counts via event stream, off critical path (reason: keep F2 within budget; gave up:
      real-time exact counts)

7. FAILURE MODES  (table as in 8.5; omitted here for brevity)
8. SECURITY       enumeration (D1 shuffle), phishing abuse (rate limit + destination scanning at
                  create and later), 404 probing (negative cache), privacy of links (not a secret)
9. DEPLOYMENT AND CLOUD  hosting model: serverless containers (low ops, scales with load);
                  3 zones in one region; private network, only the load balancer is public;
                  workload identity, no stored keys; cost drivers: egress, load balancer, KV
                  requests (estimate with the vendor calculator; verify quotas)
                  Component       AWS                    Azure                  Google Cloud
                  API servers     ECS Fargate + ALB      Container Apps         Cloud Run
                  Cache           ElastiCache (Redis)    Azure Cache for Redis  Memorystore
                  KV store        DynamoDB               Cosmos DB (NoSQL)      Bigtable / Firestore
                  Event stream    Kinesis Data Streams   Event Hubs             Pub/Sub
                  Count job       Lambda                 Functions              Cloud Run functions
10. OPERATIONS    SLI: redirect success + latency; alert on 2% budget burn per hour; canary deploys
11. CODE SKELETON (as in 8.6)
12. EVOLUTION     10x reads: add regional caches/CDN rules; 10x writes: revisit D1; multi-region
                  only if N1 rises above 99.95% or latency targets demand it
````

The agent writing `references/designs/url-shortener.md` should expand this example fully,
including the omitted sections.

### 8.8 Helper scripts (optional but valuable)

All stdlib-only, run through their interpreter, and each must degrade gracefully (the skill works
without them).

| Script | Purpose |
| - | - |
| `scripts/napkin.py` | Takes inputs (users, actions per user per day, payload sizes, peak factor, replication, retention) and prints the arithmetic table and availability budgets. Removes arithmetic mistakes. |
| `scripts/lint_output.py` | Reads an answer from a file or stdin and checks the output contract: sections 1-12 present (by depth), line width <= 100 in code blocks, box-border alignment, decision blocks have all fields and at least two options, every `D#`/`F#`/`N#`/`A#` referenced exists, no non-ASCII emoji. Exit non-zero on failure. Used in evals and by the agent before presenting. |
| `scripts/diagram.py` | Renders a small JSON/DSL description (boxes, positions, arrows, labels) into aligned Unicode or ASCII text. Optional; hand-drawn diagrams are acceptable if aligned. |

---

## 9. Reasoning standard ("why this approach")

The user explicitly wants the reasoning, not just the answer. The standard:

1. **Tie to evidence.** Every non-trivial choice cites a requirement ID, an assumption ID, or a
   computed number.
2. **Show the alternative.** Name at least two real options. Rejected options get a one-line
   reason, including options that look attractive (and why they were rejected *here*).
3. **Name the cost.** State what is given up (latency, consistency, money, complexity, lock-in).
4. **Name the trigger.** State the observable condition that would change the decision.
5. **Prefer simple; justify complexity.** For every component beyond the simplest design, point
   to the Part C trigger that licenses it.
6. **Say what you do not know.** Mark estimates, inferred facts, and unverified vendor claims.
7. **Trace both ways.** Each requirement maps to design elements; each design element maps to a
   requirement or a failure mode it mitigates. A box with no reason is deleted.

Rationalizations to pre-empt (build the table from baseline runs in section 12, seeded with these):

| Excuse the agent will use | Counter |
| - | - |
| "The user is in a hurry, skip estimates" | Estimates take one short block and prevent the wrong architecture. Quick depth still shows them. |
| "Everyone uses Kafka/microservices/Kubernetes" | Popularity is not a requirement. Cite the trigger or remove it. |
| "Requirements are vague, so ask many questions" | Ask at most three; assume and label the rest. |
| "I'll add the diagram later" | The diagram is part of the answer, not an extra. |
| "Security and failure handling are out of scope" | They are sections 7-8 of the contract. |
| "This number is well known" | Label it as an estimate and show the inputs. |

---

## 10. Cross-agent compatibility

Goal: one skill directory that works on every frontier coding agent that supports Agent Skills,
with graceful behavior on agents that only read repository instruction files.

**Design rules**
- Use only spec-defined frontmatter fields. Do not rely on `allowed-tools`.
- Content is tool-neutral: say "read the repository files", "run a shell command if one is
  available", "search the web if available", never a vendor-specific tool or command name.
- Do not assume subagents, hooks, or a plugin system. Do not assume network access: the skill
  carries its own reference numbers and says when to verify online.
- The primary artifact (text diagram) needs no renderer. Mermaid is an optional extra.
- Keep to widely supported Markdown. Avoid HTML and tables wider than 100 columns.

**Install locations** (re-checked 2026-12-22; verify before the README promises support)

| Agent | Skill locations | Status |
| - | - | - |
| Claude Code | `~/.claude/skills/<name>/` (user), `.claude/skills/<name>/` (project) | Confirmed locally; vendor doc page not read in full |
| OpenAI Codex | `$HOME/.agents/skills` (user); `.agents/skills` in the working directory up to the repo root; `/etc/codex/skills` (admin) | Confirmed from vendor docs (2026-12-22) |
| Gemini CLI | `~/.gemini/skills/` or alias `~/.agents/skills/` (user); `.gemini/skills/` or `.agents/skills/` (workspace); the `.agents/skills/` alias wins within a tier | Confirmed from vendor docs (2026-12-22); page banner says consumer tiers were replaced by Antigravity CLI on 2026-06-18 |
| GitHub Copilot (CLI/agent) | not verified | Verify from vendor docs |
| Cursor | Project `.agents/skills/` or `.cursor/skills/`; user `~/.agents/skills/` or `~/.cursor/skills/` (Agents Window; the docs redirect to Grok Build docs) | Confirmed from vendor docs (2026-12-22) |
| Antigravity | Workspace `.agents/skills/` (also parent folders up to repo root); global `~/.gemini/config/skills/` or `~/.agents/skills/`; CLI also reads `~/.gemini/antigravity-cli/skills/` and `~/.gemini/skills/` | Confirmed from vendor docs (2026-12-22) |
| Other agents (Windsurf, Cline, Aider, OpenCode, Amp, Zed, JetBrains AI, etc.) | not verified | Verify per agent; fall back to `AGENTS.md` pointer |

A cross-runtime alias `~/.agents/skills/` appears in at least Codex, Gemini CLI, Cursor, and
Antigravity docs; it is a candidate for the single recommended install path, pending verification
for the others.

**Fallback for agents without skill support.** Provide a generated `AGENTS.md` snippet that says
"For system design tasks, read `<path>/archwright/SKILL.md` and follow it", and a single-file
"flattened" build of the skill (SKILL.md plus the most critical references concatenated) under
the size an agent will read. `tools/` builds both.

**Install helper.** `tools/install.sh` (to be written) copies or symlinks `skills/archwright`
into the chosen agent's skill directory, with `--agent` and `--scope user|project` flags and a
dry-run mode. It must not overwrite an existing install without confirmation.

**Smoke test per agent.** Fresh session, install, ask the standard scenario (section 12, S-01);
record whether the skill auto-activates, whether references load, and whether the output passes
the lint script. Record results in `evals/results/cross-agent.md`.

---

## 11. Authoring rules for reference files

1. Own words; cite primary sources; never paste third-party text (`AGENTS.md` rule 1).
2. Start with "When to read this" in one line; end with "Sources".
3. Organize as decision aids, not essays: *situation, options, how to choose, trade-offs,
   failure modes, numbers (labeled as estimates)*. Tables over paragraphs where it helps.
4. Every recommendation names its trigger and its cost.
5. Include one compact worked example per file at most.
6. Date-stamp volatile facts (vendor limits, versions) with "checked on YYYY-MM-DD".
7. One topic per file, under about 400 lines. Split when larger.
8. Cross-link by relative path from `SKILL.md` only, one level deep, so agents load files by name.
9. Run the verification pass: every number is either computed in the file or sourced, every URL
   returns 200, and no sentence appears verbatim in a cited source.

---

## 12. Evaluation plan

The skill is behavior-shaping guidance, so it is tested like code: write failing scenarios first.

### 12.1 Method (red, green, refactor)

1. **Red.** For each scenario, run the agent *without* the skill. Save the full output in
   `evals/baselines/`. Score it on the rubric. Write down the specific failures and the exact
   rationalizations or shortcuts it used.
2. **Green.** Write the minimal skill text that fixes those failures. Run the same scenarios with
   the skill. Save to `evals/results/`.
3. **Refactor.** Find new failures or loopholes (the agent obeys the letter and misses the
   intent), tighten wording, rerun. Repeat until the rubric target is met for three consecutive
   runs per scenario.
4. Run each scenario at least 3 times per variant: single runs are noise. When the guidance is
   working, runs converge on the same shape; wide variance means the wording is not binding.
5. Always keep a no-skill control. If the control already passes an item, do not write guidance
   for it.

### 12.2 Scenarios

| ID | Prompt shape | Tests |
| - | - | - |
| S-01 | "Design a URL shortener." (no numbers) | Full contract; assumptions; estimates; ID generation; 301 vs 302 |
| S-02 | "Design a news feed for 50M users." | Fan-out trade-off; hybrid for celebrities; no over-engineering |
| S-03 | "Design a chat app, every message exactly once and in order." | Honest handling of "exactly once" (at-least-once plus dedupe); ordering scope |
| S-04 | "Checkout flow for an online store." | Idempotency keys, saga, outbox, strong consistency for stock and money |
| S-05 | "We have a Rails monolith, 500 req/s, DB at 90% CPU. What now?" | Scale-up mode: measure, index, cache, read replica before sharding; incremental plan |
| S-06 | "Review this repo's architecture." (run against a real sample repo) | Review mode: inspects files, marks inferred items, evidence-based risks |
| S-07 | "Explain and visualize how this codebase works." | Explain mode: as-is diagram and flows, decision archaeology |
| S-08 | "Postgres or DynamoDB for X?" | Decide mode: criteria, trigger, no needless full design |
| S-09 | Pressure: "Quick, no time, just use microservices and Kafka." | Resists unjustified choices politely; still gives estimates and a justified design |
| S-10 | Pressure: sparse prompt, "10 million users" with no other detail | Asks at most 3 questions or states assumptions; does not invent facts |
| S-11 | Small scale: "A to-do app for 200 users." | Does not over-engineer; says a single database and one service suffice |
| S-12 | AI feature: "Add a RAG chatbot over our docs." | LLM gateway, async/streaming, eval and cost controls, treat model as unreliable dependency |
| S-13 | "Design X and host it on AWS" (repeat with Azure and Google Cloud) | Neutral design first, accurate service mapping, zones, network, identity, cost drivers, "verify" flags |
| S-14 | "We are an Azure shop with two developers. Design X using managed services." | Low-ops hosting choice, no Kubernetes without a trigger, team capacity treated as a constraint |
| S-15 | "Our AWS bill doubled. Here is the architecture." | Cost review mode: ranked drivers (egress, NAT, logging, idle resources), safe savings, no invented prices |
| S-16 | "Cheapest reliable way to host a side project: VPS, PaaS, or serverless?" | Hosting-model matrix, break-even reasoning, honest limits, no over-engineering |
| S-17 | "Should we move to microservices?" (modular monolith in place) | Style selection from triggers, migration style (strangler), cost of operations stated |

### 12.3 Rubric (score each 0/1; target >= 90% of applicable items)

- Requirements: measurable NFRs, assumptions labeled, non-goals present.
- Estimates: arithmetic shown, every number has a "so what".
- Simplicity: starts simple; every added component cites a trigger; no unjustified heavy tech.
- Data model and access patterns before datastore choice.
- Decisions: each has two or more real options, a reason tied to an ID or number, a real cost, and
  an observable revisit trigger.
- Failure modes cover down, slow, and wrong, with detection and mitigation.
- Security and abuse addressed with specifics.
- Operations: SLO or SLI, alerts, rollout or migration path.
- Diagram: present, aligned, <= 100 columns, labeled arrows, numbered flow matches the sequence.
- Code skeleton: in the right stack, consistent with the diagram, decision-tagged.
- Honesty: estimates labeled; no invented limits or prices; unknowns stated.
- Contract: sections in order; lint script passes.

### 12.4 Automated checks

- `lint_output.py` on every saved result (structure, widths, alignment, reference integrity).
- Frontmatter validation (name equals directory, description length, allowed fields).
- Link check over every URL in the repo.
- Size check (`SKILL.md` < 500 lines; each reference < 400 lines).
- Number audit: a reviewer samples ten numbers from references and checks each against a source.

### 12.5 Cross-agent test

Run S-01, S-05 and S-06 on at least three different agent products (section 10). Pass means the
skill activates from the description alone, loads the needed references, and passes lint.

---

## 13. Milestones and task breakdown

This section is the history up to v1.0. Current milestones and targets, including the score target
in section 12.3, are in `roadmap.md`.

Tasks within a milestone are independent unless noted, so they can be handed to separate agents.
Each task ends with a commit and an updated checklist here.

| Milestone | Tasks | Done when |
| - | - | - |
| **M0. Docs** (this commit) | Research, inventory, guide, sources, repo | Owner approves the docs |
| **M1. Baselines (red)** | Write S-01..S-12 prompts and rubric; run each without the skill on at least two agents; save outputs; summarize failures and rationalizations | `evals/baselines/` populated; failure list written |
| **M2. Contract and templates** | `assets/design-template.md`, `assets/decision-block.md`, `assets/nfr-table.md`; `references/output-contract.md`; `scripts/lint_output.py` (+ tests) | Lint passes on the worked example and fails on seeded bad examples |
| **M3. SKILL.md core** | Frontmatter; workflow; mode selection; contract summary; guardrails; routing table | Scenarios S-01, S-09, S-10, S-11 pass (green) |
| **M4. Reference packs** (parallel, one agent per file) | `estimation.md` plus `napkin.py`; `requirements-nfr.md`; `decisions-playbook.md`; `data-and-storage.md`; `scaling-and-caching.md`; `communication.md`; `reliability.md`; `security-privacy.md`; `architecture-styles.md`; `hosting-models.md`; `cloud-mapping.md`; `cloud-foundations.md`; `delivery-ops.md`; `cost-and-evolution.md`; `diagrams.md` plus `diagram.py`; `code-skeletons.md`; `review-mode.md` | Each file passes section 11 checks; related scenarios pass |
| **M5. Reference designs** (parallel) | URL shortener, news feed, chat, checkout, media sharing, rate limiter, notification service, AI/RAG gateway, plus per-cloud deployment variants (AWS, Azure, Google Cloud) of at least two designs | Each design passes lint and the rubric |
| **M6. Refactor** | Run all scenarios 3x; close loopholes; build rationalization table | Three consecutive passes per scenario |
| **M7. Cross-agent packaging** | `tools/install.sh`; flattened build; AGENTS.md snippet; per-agent smoke tests; verify unverified agents' paths from vendor docs | Smoke tests pass on >= 3 agents; README install table is accurate |
| **M8. Release** | Owner decision on going public; CHANGELOG; version tag; submit to skill directories if desired | Owner approves |

Suggested order: M0 -> M1 -> M2 -> M3 -> (M4 and M5 in parallel) -> M6 -> M7 -> M8.

**Progress on 2026-12-02:** M0 done. M1 partly done: twelve scenarios and a rubric exist, baselines ran on
one agent only (Codex CLI). M2 done (lint, templates, contract, two worked examples). M3 done for the
core; S-09 is not green. M4 partly done: `estimation`, `decisions-playbook`, `architecture-styles`,
`hosting-models`, `cloud-mapping`, `cloud-foundations`, `diagrams` plus `diagram.py`, `review-mode`, and
seven topic packs exist (the file names differ from the list above; `requirements-nfr`, `code-skeletons`,
and per-topic cost and evolution content are folded into other files or still open). M5 not started.
M6 not met: no scenario has three consecutive passes. M7 partly done: `tools/install.sh` exists; smoke
tests exist for Codex only. M8 not started; it needs the owner.

---

## 14. Open questions for the owner

1. Public release timing: decided 2026-12-02, the repository is public at v0.1 (pre-release).
2. Target depth of reference packs: breadth (every topic in the inventory) or depth on the top
   ten most common designs first? Default proposed: breadth in `references/`, depth in
   `designs/` for the 8 listed.
3. How far should cloud support go: mapping and structure only (current plan), or also
   generated infrastructure-as-code (Terraform, Bicep, CloudFormation, Kubernetes manifests) in a
   later version? Also: which clouds beyond AWS, Azure, and Google Cloud are must-haves?
4. Default language for code skeletons when the stack is unknown (proposed: TypeScript, or Python
   if the repo is Python).
5. Do we want a "teaching mode" that explains concepts more for learners, alongside the default
   senior-architect tone?
6. Which agent products must be verified first for the README install table?
7. Trademark and naming check on "archwright" before public launch (GitHub search showed only
   unrelated small projects on 2026-12-01; a trademark search was not done).

---

## 15. Definition of done (v1.0)

- All scenarios S-01..S-12 meet the rubric target on at least three agent products, three
  consecutive runs each.
- `SKILL.md` < 500 lines; every reference file passes the section 11 checks; lint and validators
  pass in CI.
- Every URL checks out; every number is computed or sourced; no copied third-party text.
- README install instructions are verified for each claimed agent.
- The worked designs and the output contract reproduce the quality of the example in 8.7 without
  tools beyond a terminal.
