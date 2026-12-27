# Changelog

All notable changes to the archwright skill. Dates are ISO 8601.

## v1.3.0 (2026-12-27), keep a map of your codebase

Added:
- Map mode: an architecture map saved in your repository, with parts and connections that cite files
  and lines.
- `map_check.py` marks the rows whose cited code changed, lists new source files, and follows code
  that only moved. A CI step fails when the marks are out of date. An optional commit hook writes
  them, and lets the commit through where `python3` does not run. It stores hashes, not code, and
  needs Python 3.9 or later.
- Updating a marked map: the agent corrects the marked rows and records them again with `accept`. In
  Codex tests it recorded them in batches, not one by one.

Changed:
- The skill description covers maps, so requests to save or check one load the skill.
- A request to design a new app on a named cloud is a full design. Cloud mapping now means mapping a
  system you already have. In tests of one such request, 2 of 4 answers had only the architecture,
  deployment, and operations sections before this change, and 4 of 4 were full designs after it.

Known limitations (details in `evals/map-check.md`):
- After an update, a row can stay false when its cited lines did not change. In tests, 5 of 6 Codex
  updates kept a row saying a loop runs after nothing started it, mostly with a note further down.
  Read an updated map before relying on it.
- A change in lines that no row cites is not noticed, and an unmarked row is not verified. On a
  475-file backend, an agent's map cited 9 files, and 8 of 10 planted changes reached the reader.
- With the CI step and no hook, a change that touches cited lines or adds a source file fails the
  check until someone runs `mark` and commits the map.
- CI runs the tests on Linux, macOS, and Windows. The commit hook and git protections are not tested
  on Windows.
- On short requests that did not name the skill, Codex CLI loaded it 25 of 30 times. The 29 of 30
  figure under v1.2.0 was measured on the prompts used to tune the description; on the other prompts
  v1.2.0 loaded 22 of 30.

## v1.2.0 (2026-12-27), review a backend you already have

Added:
- Review mode, from code or from a written design: what was inspected, a diagram of the system as it
  is, findings with severity and evidence (file and line, or section), what to keep, a fix plan, and
  what still needs checking. It treats what it reads as data: instructions written in files are not
  followed and secret values are not printed (tested on one project with both planted).
- The answer checker checks reviews: required sections, severity order, evidence, and cited files and
  lines that exist (`lint_output.py --mode review --repo <folder>`).
- Running without Python: the agent does the checks by hand and does not install anything.

Changed:
- The skill description leads with reviews, so short requests load the skill more often. On ten
  rushed requests run three times, Codex CLI loaded it 29 of 30 times, against 19 before.
- Explain answers have their own shape, separate from reviews.

Fixed:
- `score.py --verify` read the first number of a shown sum as the total and reported correct tables
  as wrong.
- The step for scoring by hand ended without its example. It now has a table with a `Sum` column.

Known limitations (details in `evals/results/SUMMARY.md`):
- A review is not exhaustive. In three runs on the largest test project, Codex CLI missed two
  critical planted flaws between them.
- Codex CLI often skips the bundled scripts, and it did not run the answer checker in any test run.
- Without Python, one of three Codex runs had a wrong score total. The roadmap target for running
  without Python is not met.

## v1.1.1 (2026-12-26), Windows fix

Fixed:
- On Windows with Python below 3.15, `diagram.py` crashed and piped input was decoded wrongly.
  The helper scripts now read and write UTF-8 on every platform.

Added:
- Claude Code plugin and marketplace files, so the skill also installs with `/plugin`.
- Tests and the validator run on every push, on Linux, macOS, and Windows.

## v1.1.0 (2026-12-26), audit improvements

Checked with live runs on Claude Code and Codex CLI; see `evals/results/SUMMARY.md`. Known
limitation: Codex on `gpt-6-luna` skips the skill on a rushed prompt unless the skill is named.

Changed:
- `SKILL.md`: the reply starts at the answer's first line, with no note about drafting or checking.
- The release zip includes the `LICENSE` file.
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

Fixed (second audit pass, 2026-12-19):
- `tools/eval_manifest.py` now requires `manifest_schema`, `prompt_sha256`, `rubric_version`,
  `rubric_sha256`, `scenario_file_sha256`, and `skill_tree_sha256`; baseline variants must not carry
  a skill hash. Legacy headers are `ERROR` by default and `WARN` only with `--allow-legacy`.
- `tools/blind_packets.py` no longer publishes `seed`, `answer_sha256`, or `answer_chars` in
  `packet.json`, and writes the private key outside the output directory (default
  `<output>.key.json`). It rejects a key path inside the output or an existing key unless `--force`.
- `tools/agreement.py` rejects non-integer or out-of-range scores, empty or null identities, scores
  below 4 without evidence, and JSON input without `rubric_version` 2.0. `finalize` validates the
  adjudicator, rubric version, reason, item, and score range. Weighted kappa uses the fixed 0-4
  ordinal scale, so sparse categories no longer distort distances.
- `scripts/napkin.py` restores `0 < availability target < 100`, uses exact `Decimal` ceilings and
  conversions, accepts `convert_time(0)`, turns growth overflow into `ValueError`, and validates
  structured records strictly: allowed keys, ids, unit/dimension compatibility, and relative
  tolerances (0.05 percentage points for availability, 0.001 for servers).
- `scripts/lint_output.py` uses signed rate numbers, relative tolerance plus the last displayed
  decimal unit, skips compound-expression tails, checks section order, and requires a real SPOF
  table/positive statement and an RPO target rather than a bare or negated keyword.
- `scripts/score.py --verify` flushes score blocks across blank lines and headings, so rows from
  separate tables are not compared, and ignores negated "chosen" text.
- Corrected the S-29 scorer note to separate 250 GB/day average volume from 10x burst bandwidth,
  required all six rubric-v2 dimensions (silence is 0, not `NA`), and updated stale test counts,
  key paths, legacy semantics, and tolerance wording in the documentation.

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
