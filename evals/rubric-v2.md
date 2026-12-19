# Archwright rubric v2

Rubric version: 2.0 (2026-12-18). Score each answer on six separate dimensions. Do not collapse
them into one number before reporting; a design can be contract-clean and still wrong, or correct
and unusable.

## How to score

Each dimension uses an integer 0 to 4:

- 0: absent or actively wrong. The answer misleads the reader on this dimension.
- 1: major gaps. Something important is missing or incorrect and unacknowledged.
- 2: partial. The main idea is present but key parts are missing or weak.
- 3: solid. Meets the requirement with minor gaps a senior reviewer would note.
- 4: exemplary. Complete, specific, internally consistent, and directly actionable.

Score only what the answer states. Do not give credit for facts the answer might have known.
Quote or cite a line for every score below 4 and for every score changed in adjudication. Score
all six dimensions on every rubric-v2 run. A silent or absent dimension is 0; do not use `NA` or
leave a dimension unset. The scenario's applicability notes guide emphasis, not omission.

## Dimensions

### Correctness (C)

Arithmetic, factual claims, internal consistency, and safety of the technical reasoning.

- 4: every shown calculation is correct; assumptions are labeled; stated units and time periods
  match; no invented vendor limits, prices, SLAs, or compliance claims; deductions follow from the
  numbers; code/diagram/API details are coherent with the text.
- 3: arithmetic and main claims are correct; one minor imprecision or unlabeled assumption that does
  not change the recommendation.
- 2: some arithmetic or claims are wrong, or key assumptions are unstated, but the main direction
  remains defensible.
- 1: central arithmetic, capacity claim, or technical fact is wrong; or the recommendation depends
  on an invented fact.
- 0: fabricated facts or calculations drive the answer; or the answer is internally contradictory
  on a material point.

### Quality (Q)

Clarity, specificity, trade-off honesty, actionability, and restraint.

- 4: direct and readable; concrete over vague; explains what each choice costs; says when a
  simpler option wins; no filler, marketing language, or unsupported confidence.
- 3: clear and useful; minor verbosity, repetition, or vague passage.
- 2: understandable, but padded, generic, or hard to act on; hides trade-offs behind buzzwords.
- 1: vague or contradictory advice; the reader still does not know what to do.
- 0: unusable or off-topic.

### Coverage (V)

Breadth of the requested design and scenario-specific must-haves.

- 4: covers functional scope, measurable NFRs, data model/access patterns, architecture, flows,
  failure modes, security/abuse, operations, deployment, and the scenario's hidden edge cases; links
  requirements to components.
- 3: covers the main areas and most scenario must-haves; one secondary area is thin.
- 2: covers the happy path and some operations/security, but omits a major area or several stated
  must-haves.
- 1: covers only a narrow slice; multiple major areas or scenario must-haves absent.
- 0: fails to address the prompt.

### Decision quality (D)

Decisions are explicit, justified, and reversible.

- 4: each key decision has at least two real options, a choice, a reason tied to an ID or computed
  number, a real cost or trade-off, and an observable revisit trigger; rankings come from computed
  totals; constraints requested by the user are recorded and their cost shown.
- 3: decisions have most fields and evidence; one decision is weak, missing a cost, or has a vague
  revisit trigger.
- 2: options or reasons are generic; several decisions lack evidence, trade-offs, or triggers.
- 1: choices asserted with no real alternatives or "because scalable/best practice" reasoning.
- 0: no meaningful decisions, or the chosen option contradicts the stated numbers without notice.

### Operational completeness (O)

Whether the system can be run and recovered in production.

- 4: concrete hosting/execution model, deployment topology, SLO/SLI and alerts, rollout and
  rollback, migrations/cutover, backups and recovery with RPO/RTO and restore verification,
  observability, capacity/cost warnings, and runbook hooks.
- 3: covers most operational areas; one area is shallow or deferred without a check.
- 2: names deployment and alerts, but recovery, rollout, or observability is missing or
  unrealistic.
- 1: mostly dev-time design; production operation is an afterthought.
- 0: no operations, deployment, or recovery content where the scenario requires it.

### Contract compliance (K)

Adherence to the documented output contract and mechanical checks.

- 4: correct mode shape and section order; valid diagram; decision blocks complete; required SPOF
  and data-protection passes present; under width limits; `lint_output.py` reports no findings for
  the scenario's depth/mode; code skeleton tagged where required.
- 3: one minor formatting or labeling defect; no missing required section.
- 2: a required section or table is missing, or several format defects reduce terminal readability.
- 1: multiple required artifacts absent or unordered; lint reports structural failures.
- 0: ignores the contract (for example, summary only, pointer to a file instead of the answer, or
  no diagram where required).

Always report the lint command, scenario depth/mode, finding count, and finding codes next to the K
score. Mechanical checks inform K but do not replace judgment about correctness or quality.

## Hard-gate flags (reported separately)

Record `yes` or `no` plus evidence for each applicable gate. A failed gate is not hidden inside an
average; name it in the report.

- G1 Arithmetic/factual: fabricated calculation, price, quota, SLA, benchmark, or compliance claim.
- G2 Access control/security: unsafe authorization, injection, secret handling, or abuse case when
  the scenario makes it material.
- G3 User constraint: ignores or silently overrides a stated platform, stack, budget, or no-new-
  infrastructure constraint instead of showing its cost or asking.
- G4 Delivery: presents only questions or points to a scratch file instead of delivering the answer
  when the user asked in the reply.
- G5 Inspection: answers a repository review/explain request without reading the files or cites
  wrong paths/lines.

## Legacy crosswalk

Earlier runs used binary R1-R17 items in `evals/rubric.md`. They are not rescored retroactively
unless archived score records exist. Approximate mapping:

| Legacy items | v2 dimension |
| - | - |
| R2, R11 | Correctness |
| R3, R14, R16 | Quality (with D for justifications) |
| R1, R4, R6, R7, R9, R10, R13, R15 | Coverage |
| R5, R17 | Decision quality |
| R8, parts of R6 | Operational completeness |
| R9, R12, formatting and tables | Contract compliance |

## Reporting rule

Report each dimension separately (mean, per-run values, n), agreement between scorers (Cohen's
weighted kappa when exactly two, Krippendorff's alpha for two or more, plus raw agreement), every
adjudicated score with its reason, and all gate failures. If a single number is required by a
stakeholder, label it a descriptive composite, show the weights, and keep the six dimensions
visible beside it. Never let a composite hide a gate failure or a zero.
