# Changelog

All notable changes to the archwright skill. Dates are ISO 8601.

## Unreleased (2026-12-18), audit improvements

Changed:
- `scripts/score.py` computes weighted service-fit totals with exact `Decimal` arithmetic, validates
  all inputs (positive weights summing to 10, scores 1-5, unique non-empty names), supports
  `--normalize` and `--json`, and adds `--verify ANSWER.md` to recompute saved tables, ranking order,
  and chosen rows.
- `scripts/lint_output.py` delegates score checks to `score.py`, adds `RATE_MATH` checks for shown
  divisions (including percent and zero denominator), and requires section headings to start heading
  lines rather than matching prose words.
- `scripts/napkin.py` fixes `chain` so a single point of failure is reported only for a component
  with one copy, rejects non-finite inputs and zero denominators, adds `percent`, `convert`, and
  `growth`, and adds `check JSON` for structured calculation validation.
- `SKILL.md` and references (`estimation.md`, `service-selection.md`, `output-contract.md`,
  `decisions-playbook.md`, `workflow.md`) require deterministic arithmetic and score tables, explain
  weight normalization and invalid-input rejection, and add behavior for contradictory requirements
  and no-new-infrastructure constraints.
- `tools/run_eval.py` result headers carry a JSON `eval-metadata` comment with skill/rubric/scenario
  hashes, and raw `*-full.md` captures are excluded from run-header verification.

Added:
- `evals/rubric-v2.md` (six dimensions, 0-4 anchors, hard gates) and `evals/scoring-protocol.md`
  (blind independent scoring, agreement metrics, adjudication, reporting, limitations).
- `tools/eval_manifest.py`, `tools/blind_packets.py`, `tools/agreement.py` with tests.
- 13 eval scenarios S-23 to S-35 and `evals/scenarios/COVERAGE.md` mapping 25 categories to 30
  scenarios.
- Audit documentation: `docs/audit-report.md`, `docs/findings-register.md`,
  `docs/architecture-map.md`, `docs/improvement-report.md`, `docs/regression-history.md`, and an
  addendum to `evals/results/SUMMARY.md`.

## v1.0.0 (2026-12-02), first stable release

Added:
- Production plan mode: `production-planning.md` (how each hosting model runs code, what the team
  still owns, readiness gates, phased go-live, cutover, launch watch list).
- `service-selection.md`: must-pass gates and a weighted fit score per role, with "stops fitting when".
- `edge-cases.md`: a senior-architect edge-case pass (concurrency, time, input, money, dependencies,
  operations), numbered E1, E2 and reported beside the failure table.
- `diagram-types.md`: context, container, sequence, activity, state, ER, deployment, and rollout views,
  text first and Mermaid second.
- `design-docs.md`: writing the design as files (overview, diagrams, ADRs, production plan, runbooks).
- `system-blueprint.md` and a feature-design mode: four zoom levels (system, communication, feature,
  endpoint), a communication map, feature sheets, endpoint cards with ordered steps and transaction
  boundaries, and job and event handler cards.
- `standards-and-principles.md`: the recognized standard for each part of the answer (C4, arc42,
  decision records, Twelve-Factor, RFC 9110 and 9457, OpenAPI, AsyncAPI, CloudEvents, OAuth 2.0, OWASP,
  OpenTelemetry, SLOs, Well-Architected), design principles, patterns by problem, anti-patterns, and a
  "Follows:" line under the summary.
- `design-review-checklist.md`: a required single point of failure (SPOF) pass with a table in
  section 7, then checks for each of the nine topic areas of the reference curriculum. The worked
  example now carries a SPOF table. NO_SPOF_PASS lint check for standard and deep designs and
  production plans.
- `data-management.md`: database handling (pools, timeouts, IDs, soft delete, tenancy), migrations,
  isolation and locking, upkeep, file and object storage, backups by the 3-2-1 rule with an immutable
  copy, recovery scenarios and drills, retention, and a data protection table. NO_DATA_PROTECTION
  lint check; the worked example carries the table.
- `backend-decisions-catalog.md`: every backend decision by topic area, following the module and
  lesson order of the Designed to Scale course, plus decisions the course does not cover.
- Reference design `designs/booking.md`: capacity without oversell, expiring payment holds, waitlist
  promotion, reminders, daylight saving, and ten edge cases.
- `scripts/scaffold_docs.py`: creates the architecture docs skeleton (overview, diagrams, production
  plan, edge cases, runbooks, feature files, numbered ADRs) without overwriting existing files.
- `napkin.py chain`: availability of a request path (series multiply, `x2` for redundant copies).
- `scripts/score.py` and a SCORE_MATH lint check for service-fit totals.
- Eval scenarios S-20 (plan the move to production) and S-21 (design one feature end to end).

Changed:
- SPOF lint check also accepts a redundancy table without the word SPOF (Codex S-10 run 13).
- Production plans list the SPOF and data protection tables as numbered parts.
- `tools/build_release.sh` refuses to build when SKILL.md metadata.version does not match the tag.
- README and `docs/coverage.md` describe the new capabilities and files.
- Answers are presented in full (the linted file copied exactly), not summarized.
- Hurried answers must still show each rate as arithmetic.
- Gaps between candidates described in words must state the computed difference.
- Email bounce and complaint handling added to the edge-case pass.
- The 100-column rule names every fenced construct and says to wrap cells.

## v0.1.0 (2026-12-02), first public pre-release

Added:
- `SKILL.md` with modes (greenfield, review, explain, scale-up, decide, cloud mapping, cost review),
  a pinned twelve-section answer contract, quick depth, decision blocks, and a constraint block for
  user-requested technology.
- References: workflow, output contract, estimation, decisions playbook, diagrams, architecture styles,
  hosting models, cloud mapping and foundations, AWS, Azure, and Google Cloud notes, review mode, and
  topic packs (foundations, data stores, caching, messaging, reliability, security, consistency, API
  and operations, testing, AI systems, data pipelines).
- Reference designs: rate limiter, notification service, social feed, chat, wallet.
- Worked examples at standard and quick depth.
- Scripts (Python standard library only): `lint_output.py`, `napkin.py`, `diagram.py` (aligned boxes,
  side-by-side rows).

Known limits:
- Tested on Codex CLI and opencode only; other agents are untested.
- On Codex, a hurried prompt that names a technology still gets compact prose instead of the full format.
- Scoring so far is by one reader with few runs per scenario. See `evals/results/SUMMARY.md`.
