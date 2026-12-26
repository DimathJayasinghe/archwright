# Output contract

When to read this: before writing the final answer to any design, review, or explain request, and when
checking an answer against the contract.

## Contents
1. Formatting rules
2. Required sections in order
3. Diagram rules
4. Decision block
5. Failure-mode table
6. Code skeleton rules
7. Checking the answer

The answer must read well in a plain terminal, with no image support and no installed tools.
`assets/design-template.md` is the fill-in skeleton; `assets/worked-example.md` is a complete answer to
imitate in shape and depth. `assets/worked-example-quick.md` is the quick-depth equivalent.

## 1. Formatting rules

1. Plain monospace text in Markdown. Diagrams, tables, and code go in fenced code blocks.
2. At most 100 columns for diagrams and tables (aim for 80). Prose may wrap.
3. No meaning carried by color, emoji, or images.
4. Unicode box-drawing characters by default; an ASCII-only variant on request. Never mix them.
5. Mermaid is an optional extra after the text diagram. Never depend on a renderer.
6. Label every arrow with what flows and whether it is synchronous or asynchronous.
7. Number requirements (F1, N1), assumptions (A1), decisions (D1), and risks (R1), and cross-reference
   them. Every ID that is referenced must be defined.
8. Lead with a three-line summary. Detail after.

## 2. Required sections in order

This is the shape for greenfield design. Other modes use the smaller shapes listed in `SKILL.md`
section 2. Write each section as a markdown heading, for example `## 2. NAPKIN MATH`, using the exact
words in the second column.

| # | Section | Contents |
| - | - | - |
| 0 | Header and summary | Title, mode, depth, scale tier, platform. Three-line summary. |
| 1 | REQUIREMENTS AND NFRS | Functional and non-functional requirements with measures, constraints, non-goals, assumptions |
| 2 | NAPKIN MATH | Inputs, arithmetic, "this forces..." conclusions |
| 3 | ARCHITECTURE | Container-level text diagram with numbered steps; a context diagram for large systems; the communication map (`system-blueprint.md`) |
| 4 | DATA MODEL AND API | Feature sheets and endpoint cards for the main features (`system-blueprint.md`). Entities, keys, indexes, access patterns, consistency per operation, endpoints or events, idempotency and errors |
| 5 | REQUEST FLOWS | Sequence diagrams for the main read path, main write path, and any critical asynchronous flow |
| 6 | DECISIONS | One decision block per key decision |
| 7 | FAILURE MODES | Single point of failure table from `design-review-checklist.md` first, then a table with component, failure, effect, detection, mitigation; residual risk below it. Standard and deep depth add the top edge cases (E1, E2, ...) from `edge-cases.md` as a second table |
| 8 | SECURITY AND ABUSE | Threat and control table tied to trust boundaries |
| 9 | DEPLOYMENT AND CLOUD MAPPING | Hosting model, service mapping, zones and region, network, identity, the data protection table from `data-management.md` (backup method, copies, RPO, RTO, tested), cost drivers, verify list |
| 10 | OPERATIONS | SLIs and SLOs, alerts, rollout and migration, runbook hooks, cost note |
| 11 | CODE SKELETON | Backend skeleton in the user's stack |
| 12 | EVOLUTION | What changes at 10x, risks, revisit triggers, open questions |

Quick depth is exactly these sections: 1 REQUIREMENTS (3 to 6 lines), 2 NAPKIN MATH, 3 ARCHITECTURE
(one diagram), 6 DECISIONS (three or four full blocks), 7 FAILURE MODES (top five), and one line each
for 8 SECURITY AND ABUSE and 9 DEPLOYMENT AND CLOUD MAPPING. Sections 4, 5, 10, 11, 12 are left out unless
asked.
This is the single definition of quick depth; other files point here. At standard and deep depth no
section is silently dropped; if one does not apply, write "not applicable because ...". Use the
headings above so the lint script can find them.

## 3. Diagram rules

See `diagrams.md`. In short: one idea per diagram; containers, not classes; distinct boxes for caches,
queues, stores, and external systems; numbered arrows that match the sequence diagram; under about 25
lines; borders aligned.

## 4. Decision block

Six required fields, in this shape (`assets/decision-block.md`):

```text
D3  Redirect status code
    Context   : need click analytics and expiry (F3, N3)
    Options   : (a) 301 permanent  (b) 302 temporary
    Chosen    : (b)
    Because   : browsers cache a 301, so later clicks never reach us (A2: 90% hits absorb load)
    Gave up   : browser-side caching; about 10x more origin requests
    Revisit if: analytics leaves scope and links become immutable -> switch to 301
```

- At least two real options. "Because" cites an ID or a number. "Gave up" names a real cost. "Revisit if"
  is observable.
- Optional `Risk` line pointing to the failure-table row the decision creates.

## 5. Failure-mode table

```text
 # Component  Failure     Effect                Detect          Mitigate
 1 Cache      node down   store load up 10x     hit-rate alert  replica, shed load
 2 KV store   zone loss   one replica set gone  lag alert       3 zones, quorum
```

Exactly these six columns (#, component, failure, effect, detect, mitigate), at most 100 columns wide.
When a cell is long, wrap it onto the next line inside its own column, as the worked example does; do not
add columns. One row per component and per external dependency. Include "slow" and "wrong data" failures,
not only "down". Write the residual risk after mitigation as one line under the table.

## 6. Code skeleton rules

- Use the user's language and framework when known (inspect the repository or ask); otherwise use
  TypeScript, or Python if the repository is Python, and say so.
- Show: module layout; the public interface (routes or handlers and their types); the port or
  repository interfaces; the core handler for the most important path; the resilience-critical code
  (timeouts, retry policy, idempotency, transaction boundary); the schema or migration for the key
  tables.
- Tag non-obvious lines with the decision they implement (`# D3`).
- No boilerplate; mark omissions with "..." and say what goes there.
- Component names and flows match the diagram.

## 7. Checking the answer

If Python runs, save the answer to a file and run
`python3 scripts/lint_output.py <file>` (add `--depth quick` for quick depth, or `--mode scaleup`,
`decide`, `review`, `explain`, `cost`, `cloud`, `production`, or `feature` when the answer uses a
smaller shape; with `review`, add `--repo <root>` so cited lines are checked).
Fix every reported problem that applies to the shape you chose; never add sections to satisfy a
different shape. If the answer contains a service-fit table, run `python3 scripts/score.py --verify
<file>` and fix every row, ranking, or choice issue. The lint script checks only mechanical rules it
can reproduce (headings, widths, box alignment, decision fields, IDs, SPOF and data-protection passes,
service-fit arithmetic, and divisions shown as `a / b = c`); it does not prove correctness, coverage,
or operational realism. Without Python, check by hand: all sections present in order, widths under
100 columns, box borders aligned, every decision block has all six fields and two options, every
referenced ID is defined, every shown total matches its inputs, and no emoji.
