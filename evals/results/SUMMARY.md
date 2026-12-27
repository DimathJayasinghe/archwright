# With-skill results (v0.1 development)

Date: 2026-12-02. Agent: Codex CLI only (read-only sandbox, so it cannot run the helper scripts).
Every run starts in a fresh temporary directory with the skill copied to `.agents/skills/archwright`.
Scoring is by one reader (the author) and is therefore soft. Treat numbers as direction, not proof.

## Skill versions

The output headers do not record the skill version. By commit:

| Runs | Skill state |
| - | - |
| run 1 of S-01, S-05, S-09, S-10 | `c9e7703`: first SKILL.md, headings not pinned |
| run 1 of S-11, S-13, S-17 | `a104e3a`: same text as above |
| run 2 (all seven) | heading-pin commit; quick depth defined three ways |
| run 3 (all twelve) | pinned headings, mode shapes, one quick-depth definition, constraint block |
| S-09 runs 4 to 7 | adds the quick worked example, then a "fewer words, same format" sentence |
| run 4 of S-02, S-06, S-11 | adds the open-box diagram guidance and the reference packs |
| runs 5, 6 of S-11 | adds a reading-budget sentence and the six-column failure table rule |

The `diagram.py` row feature (boxes side by side) was added after run 4 and is not yet tested on an agent.

## Rubric score, baseline versus with skill (first seven scenarios)

Rubric items met / applicable, using run 3 with skill (best S-09 run), the baseline run 1 without.

| Scenario | Baseline | With skill | What changed |
| - | - | - | - |
| S-01 URL shortener | 5/12 | 12/12 | Requirements, numbers, text diagram, four decision blocks, failure table, code |
| S-05 Rails DB at 90% CPU | 2/7 | 6/7 | Arithmetic, option table with triggers, text diagram; no failure table |
| S-09 Hurry plus Kafka | 0/8 | 4/8 | Numbers, simpler alternative named, costs, failure table; no decision blocks |
| S-10 Sparse prompt | 0/5 | 5/5 | Baseline only asked a question; skill delivers a design plus three questions |
| S-11 200-user to-do app | 2/5 | 4/5 | Same restraint, plus numbers and decisions; two crooked diagram borders |
| S-13 Photo app on AWS | 3/13 | 11/13 | Numbers, decisions, failure table, mapping with verify flags; one over-wide line |
| S-17 Microservices? | 3/5 | 4/5 | Decision block with revisit trigger and numbers |
| Total | 15/55 (27%) | 46/55 (84%) | Target is 90% on three consecutive runs: not met |

## Newer scenarios (compared by findings, not scored)

| Scenario | Baseline | With skill |
| - | - | - |
| S-02 chat | Good prose, Mermaid diagram, estimates | Five decision blocks, text diagram, failure table; modular monolith, per-conversation order, no Kafka; three crooked boxes |
| S-06 wallet | Good: single transaction, ledger, outbox | Same core, plus decision blocks and reconciliation; two crooked boxes |
| S-14 review | Strong: found auth, injection, webhook, N+1; ran a check | Same findings, plus as-is diagram, ranked table, ordered fix plan with acceptance tests; marks inference |
| S-15 explain | Good prose and Mermaid | Text diagram with request path |
| S-16 cost review | Strong: ranks drivers, gives measures | Comparable; lint clean |

Honest reading: on review, explain, cost, and style questions the baseline was already strong. The
skill adds structure and a few missing items. It adds the most on open design prompts and on sparse
prompts, where the baseline answered with a question or a bare prose design.

## New scenarios for the topic packs (2026-12-02, Codex, one run each)

| Scenario | Baseline | With skill |
| - | - | - |
| S-18 retrieval assistant on Azure | Strong: server-side permission filters, flags a preview connector; Mermaid only, no numbers | Read `topic-ai-systems.md` and `cloud-azure.md`; permission-aware retrieval, 40 arithmetic lines, four decision blocks, failure table, verify flags. Renamed and merged the twelve sections into eight of its own titles (lint: 11 missing sections) |
| S-19 analytics pipeline | Assumed 10 s freshness and went straight to managed Kafka and ClickHouse; no volume arithmetic | Proposed a 60 s target as N1, computed 23 page views/s and 1,160 events/s peak, chose micro-batch; lint clean |

The routing table worked: in both runs the agent opened the matching topic and cloud files. S-18 shows
that the agent still sometimes replaces the pinned section titles with its own, even after reading the
standard worked example.

## Heading recipe (run 7 and 8, Codex)

SKILL.md now says to build the answer by pasting the heading lines first. After that change: S-18 run 7
kept all twelve sections (run 1 had renamed them into eight of its own) and lints with one finding;
S-11 run 7 kept its headings (one finding). S-09 run 8 did not change: the agent read `SKILL.md` and the
quick worked example, then still answered in about 400 words of compact prose with no decision blocks
and two crooked boxes. S-09 on Codex remains the known limit.

## opencode smoke test (free hosted model, 2026-12-02)

Baselines ran for S-01, S-05, S-09, S-10, S-11. With the skill, S-09 finished: the agent wrote the
constraint block, quick-depth sections, four decision blocks, and a failure table (lint: only eight
over-wide failure-table lines). Codex never produced the constraint block in eight S-09 runs. The other
with-skill runs did not finish: S-01, S-10, S-11 timed out at 600 s; S-01 and S-11 failed again at
1,500 s; S-05 hung and was stopped; S-10 timed out again at 1,500 s:
with the skill, this model reads many files and is far slower than without it. The S-01 and S-11 retries
failed for harness reasons, not skill reasons: S-01 had written all twelve sections, then asked for
web-search permission, which a non-interactive run cancels (exit 1); S-11 printed its answer only on
stderr, which `run_eval.py` now falls back to. Both logs show the agent feeding a spec to
`scripts/diagram.py`, the first sign that a shell-capable agent uses the helper. So: the skill is found
and followed on a second agent; speed on slow models and permission prompts in unattended runs are open.

## Release check of v0.1.0 (run 10, installed copy)

Installed with `npx skills add` and from the release zip (identical to the repository), then run with
`--skill-src` pointing at the installed copy. Answers were cross-checked by hand: arithmetic recomputed,
decisions judged against the numbers, review findings compared with the planted flaws.

| Run | Verdict | Notes |
| - | - | - |
| S-10 codex | pass | About 15 numbers recomputed, all correct; lint clean; one wrong decision ID in a code comment |
| S-14 codex | pass | All 9 planted flaws found; all cited line numbers correct |
| S-17 codex | pass | Keeps the monolith with observable triggers; lint clean |
| S-17 opencode | pass | Same decision; full decision block; lint clean |
| S-19 codex | pass | All volume math correct; micro-batch justified by it; four titles renamed |
| S-09 codex | fail | States 12 orders/s for 100,000 orders/day (actual 1.16/s); no decision blocks |

After this check, SKILL.md requires hurried answers to show each rate as arithmetic. Not yet re-tested.

## S-20 production plan (run 1, opencode)

- Baseline: names one AWS stack and a simpler fallback, with no criteria or scores. No numbers. Some
  edge cases (overbooking, idempotent email, UTC plus venue zone), but no daylight saving, no
  upload limits, and no failure table. Its detail went to a side canvas file, not the reply.
- With skill: production-plan shape, a scored table for every role, E1 to E17 edge cases (last seat,
  duplicate and post-cancel reminders, daylight saving, scheduler double run), readiness gates, cutover
  with write freeze and "disable reminders on both", eight decision blocks. The full plan (960 lines) was
  written to a file; saved as `S-20-opencode-run1-full.md`.
- Defect: 27 of 37 service-fit totals were wrong (for example "4 4 4 3 3 4 = 41.5", actual 38). Only rows
  copied from the reference example added up, and the example used the same domain as S-20. Rankings
  survived, but the arithmetic was invented. Fix: `scripts/score.py`, a SCORE_MATH lint check, and a
  reference example from a different domain.

## Claude Code, first runs (2026-12-02, skill at the v1.0.0 content)

Run from the logged-in session with `--setting-sources project --strict-mcp-config` (none of the
author's plugins, hooks, or output styles), allowed to run only the skill's scripts.

| Scenario | Baseline (no skill) | With skill |
| - | - | - |
| S-22 clinic X-ray production plan | 124 lines; no SPOF pass, no RPO, no 3-2-1 | 549 lines, lint clean; 120 GB/day and about 44 TB/year; uploads bypass the app; HIPAA as a question; RPO per data class; 3-2-1; lifecycle; Follows line |
| S-21 gift a course feature | 265 lines; 7 WIDTH | 657 lines; 7 WIDTH (101-105 columns), 2 DECISION_BECAUSE (D3, D4 reasons are sound but cite no requirement ID) |
| S-10 ten million users | 69 lines; 11 sections missing | 467 lines, lint clean, full reply in the terminal |
| S-09 hurried, Kafka | 69 lines; 7 sections missing | 146 lines, lint clean; correct arithmetic (1.2 orders/s); 4 decision blocks; pushes back on Kafka for orders at 4/s |

Claude Code is the first agent to keep the format on S-09 under time pressure.

## Codex pass before v1.0.0 (skill at 1560a0d)

| Run | Lint | Notes |
| - | - | - |
| S-22 codex run 1 | SPOF, data protection missing; 2 DECISION_BECAUSE | 120 GB/day and 43.8 TB/year correct; HIPAA asked about; tables missing because the production-plan shape did not list them (fixed in d7435e4) |
| S-21 codex run 2 | clean | Feature design with communication map and endpoint cards |
| S-10 codex run 13 | clean after the SPOF check accepts a redundancy table | Redundancy table with drills and accepted risks |
| S-09 codex run 11 | 3 MISSING_SECTION | Arithmetic now correct (100,000 / 86,400 = 1.16/s, peak 12/s); no decision or constraint blocks; known Codex limitation under "fast, no explanations" |

## S-22 production plan, no reference design (run 1, opencode, skill at 24980cd)

- Baseline timed out at 2,400 s; nothing saved.
- With skill: the full plan (768 lines, saved as `S-22-opencode-run1-full.md`) lints clean and meets
  the scenario: 120 GB/day and 43.8 TB/year computed; pre-signed multipart upload straight to
  storage; HIPAA and GDPR treated as questions to verify (BAA and DPA), not claimed; audit log;
  3-2-1 backups with RPO per data class; lifecycle rules; SPOF table; "Follows" line.
- Defect: the reply (75 lines) was again a summary pointing at the file, although this skill version
  already said to present the full text. Two of the last three opencode runs did this. Fix: SKILL.md
  now says the reply is the answer, the file is scratch and is deleted after the check, and a summary
  pointing to a file is wrong however long the design is.

## S-10 run 12 (opencode, skill at 6129bb8)

The full-reply fix worked: the reply is the complete answer (910 lines, decision blocks D1 onward with
all six fields, no pointer to a file). Lint: 70 WIDTH findings, all 101 to 108 columns, mostly table
rows (SPOF table, failure table). The answer mentions running lint, so the reply was probably retyped
after the file passed. Fix: SKILL.md now says to print the file and copy it exactly, aiming for 90
columns.

## S-10 run 11 (opencode, skill at 522aba6)

- Full answer (1,272 lines, saved as `S-10-opencode-run11-full.md`) lints clean. It has the "Follows"
  line (C4, ADR, arc42, Twelve-Factor, RFC 9110 and 9457, OpenAPI, OAuth 2.0, OWASP, and more), a SPOF
  table, a path availability chain, 3-2-1 backups with an immutable copy, and RPO and RTO per data
  class. Chain math checked: 99.99 x ~100 x 99.99 x 99.995 = 99.975%, so 10.8 of the 21.6 minute budget
  is left, as stated.
- Defect: the terminal reply was a shortened version that turned decision blocks into bullets and
  pointed at the file ("see artifact"), so the saved reply shows 15 UNDEFINED_REF and 8 WIDTH findings.
  Cause: SKILL.md says to save the answer to a file for linting, and the agent then summarized it.
  Fix: SKILL.md now says to present the linted text itself, complete.

## Contamination note: S-20 and the booking reference design (added 2026-12-02)

`references/designs/booking.md` (added in the commit after 3cd3dda) covers class bookings, the same
domain as S-20. S-20 runs from that commit on may copy it, so they measure retrieval, not reasoning.
For a fresh production-plan test use a different domain (a new scenario), and treat S-20 as a check
that the reference is found and applied.

## S-21 feature design (run 2, opencode)

The agent wrote its full answer (1,180 lines) and ran the lint script ("LINT_OK"), then asked for web
search, which the non-interactive run cancels, so the harness saved nothing. The answer file was
recovered as `S-21-opencode-run2-full.md`. Lint: zero findings (run 1 had about 120 width findings).
It has the "Follows" line, a single point of failure pass, and email bounce handling.

## Note on NO_SPOF_PASS (added 2026-12-02)

The lint check for a single point of failure pass was added after runs up to S-21 run 1. 29 earlier
outputs now show NO_SPOF_PASS; that reflects the new rule, not a regression in those runs.

## S-20 production plan (run 2, opencode, skill at 001eba0)

Ran alone with a 2,400 s limit; finished in 843 s. Full plan (805 lines) saved as
`S-20-opencode-run2-full.md`.
- Lint on the full plan: zero findings. All 27 service-fit rows add up (run 1: 27 wrong); the answer
  says the totals came from `score.py`. No width violations.
- "Follows" line present (C4, decision records, Twelve-Factor, modular monolith, and more).
- Napkin math recomputed by hand: 20,000 x 2.5 / 7 = 7,143 bookings/day; 9,000 / 86,400 = 0.10/s;
  28,000 emails/day = 0.32/s and about 840,000/month; booking storage 14.8 GB over 5 years with 3
  copies. All correct.
- Content: PaaS chosen over serverless containers and Kubernetes with scores; locked or conditional
  booking update plus a unique index; waitlist promotion in the same transaction; UTC plus venue time
  zone and daylight saving; E1 to E20; 20-row failure table; nine readiness gates; phased go-live with
  cutover that keeps real email off until verified; D1 to D11.
- Small error: calls serverless containers "one point down" from PaaS; the gap is 3 points.

## S-21 feature design (run 1, opencode, skill at 78b5dcf)

- Baseline (360 s, 5,544 words): long and competent; transactions, refunds, expiry, and some duplicate
  webhook handling. No communication map, no edge-case IDs, no decision blocks, no "Follows" line.
- With skill (1,106 s, 5,645 words): "Follows" line naming C4, RFC 9457, outbox, idempotent consumers;
  a seven-row communication map (C1 to C7) with timeout, retry, and idempotency per edge; endpoint cards
  with ordered steps, transaction boundaries, the Stripe call outside the transaction, a row lock on
  claim, and a same-recipient retry that returns success; E1 to E21 including duplicate webhook and
  recipient already enrolled; decision blocks D1 to D8.
- Defects: about 120 lines inside code fences over 100 columns (requirement rows, communication map,
  edge-case table, SQL). Email bounce handling not covered. Fix: the width rule in SKILL.md now names
  every fenced construct and says to wrap cells.
- S-20 run 2 timed out at 1,500 s while S-21 ran on the same agent; nothing saved.

## Mechanical lint (informational, with the right depth and mode)

Clean in run 3: S-01, S-05, S-10, S-14, S-15, S-16, S-17. Remaining findings:

| Finding | Runs | Cause |
| - | - | - |
| Misaligned boxes (BOX_MISALIGNED) | S-02, S-06, S-11 (run 3) | Agents miscount characters when drawing closed boxes by hand |
| Missing section headings | all S-09 quick runs | Agent answers in compact prose under "no time" pressure |
| Over-wide line | S-13 run 3 | One 101-column line |

## What worked

- A complete worked example is the strongest lever. Standard-depth answers follow its twelve sections
  almost exactly; headings had to be pinned in the instructions and the example both.
- A rule for sparse prompts ("assume, deliver, ask at most three questions at the end") flipped S-10.
- Numbers now appear everywhere, with the arithmetic shown.
- Restraint held: S-02 chose a modular monolith, S-11 stayed small, S-17 kept the monolith.

## Remaining failures and limits

1. S-09 (time pressure plus named technology): across seven with-skill runs the agent never used the
   decision-block format or the constraint block, even after adding a quick-depth worked example. It does
   name the simpler alternative, the cost, and the numbers. The agent reads a hurried request as a
   request for compact prose. Accepted as a known limit for this host; do not claim the format is met.
2. Box alignment: fixed in run 4. With the open-box guidance, S-02, S-06, and S-11 had no misaligned
   boxes (each had one to two in run 3). The agent drew a stack of equal-width boxes and put side flows
   on plain arrow lines below it. S-02 linted clean. One run each, so this is a direction, not proof.
   S-11 run 4 instead dropped all section headings. The session log shows why: the agent read
   `assets/worked-example-quick.md` instead of the standard example, treating "small system" as
   "quick answer". Runs 5 and 6 read the standard example; run 6 linted clean and run 5 had three
   findings (two missing sections, one weak reason), with no misaligned boxes in either. SKILL.md now
   says depth follows the user's words, not the system's size, and names the example for each depth.
   That change is not yet re-tested.
3a. Confound: Codex loads the author's globally installed plugins (one skill pack was read in every
   session log checked, baseline included). Results measure "skill added to that setup", not a clean
   agent.
3. Codex often renders section headings as bold titles. Lint accepts that; the numbering is mostly kept.
4. Gemini CLI and Claude Code could not serve as clean test subjects (see `evals/README.md`), so nothing
   here shows the skill works on other agents. Cross-agent smoke tests remain open.
5. One reader scored the runs; two or more readers would be needed for a trustworthy rubric score.
6. A single sample per scenario and variant except S-09; variance is unmeasured.

## Next checks

- Re-run S-11 after the depth-wording change.
- Run each scenario three times on one skill version to measure variance.
- Test on at least one more agent (Gemini CLI when access is fixed; Claude Code with an API key).

---

# Addendum 2026-12-18: scoring integrity and scenario expansion

This addendum records tooling, protocol, and deterministic checks added on branch
`improvement/principal-audit`. It does not change any historical score or run above.

## What changed

1. **Rubric v2** (`evals/rubric-v2.md`) scores six separate dimensions (Correctness, Quality,
   Coverage, Decision quality, Operational completeness, Contract compliance) on 0-4 anchors and
   reports hard-gate flags separately. Legacy R1-R17 runs stay under `evals/rubric.md`.
2. **Blind independent scoring** is defined in `evals/scoring-protocol.md` and supported by
   `tools/blind_packets.py` (strips metadata and identifies answers by opaque packet/case ids, with a
   private `key.json`) and `tools/agreement.py` (weighted Cohen's kappa for two scorers,
   Krippendorff's alpha for two or more with missing ratings, raw agreement, disagreements, and
   required adjudication with reasons).
3. **Reproducibility metadata**: `tools/eval_manifest.py` hashes the skill tree, rubric v2, and every
   scenario prompt/file; new `tools/run_eval.py` headers include an `eval-metadata` JSON comment.
   `check-dir` flags historical result files with legacy headers as `WARN` (unverifiable) rather than
   assuming they match the current tree. Raw `*-full.md` captures have no header and are not run
   files.
4. **Deterministic arithmetic**: `scripts/score.py` now computes exact Decimal weighted totals,
   validates inputs, supports `--normalize`/`--json`, and `--verify` recomputes score rows, ranking
   order, and chosen rows. `scripts/napkin.py` adds `percent`, `convert`, `growth`, and structured
   `check` with PASS/FAIL; `lint_output.py` checks shown rate divisions and delegates score math to
   `score.py`.
5. **Scenario expansion**: 13 new scenarios (S-23 to S-35) cover contradictory requirements,
   no-new-infrastructure restraint, zero-downtime migration, caching/hot keys, telemetry ingestion,
   collaborative editing, event-driven media, billing reconciliation, multi-tenant isolation,
   offline-first sync, partner APIs/webhooks, residency/DR, and adversarial file sharing. `S-23` and
   `S-24` target the new pressure guidance directly. `evals/scenarios/COVERAGE.md` maps 25 categories
   to 30 scenario files.

## Deterministic evidence added

- Unit suite: 163 tests pass (`python3 -m unittest discover -s tools/tests`).
- Skill validator: exit 0.
- `score.py --verify evals/results/S-20-opencode-run1-full.md`: reports 27 wrong weighted totals in
  the saved historical output, matching the defects identified in the audit.
- Historical lint replay: still reports the same findings on old outputs; the new `RATE_MATH` check
  has no historical findings (it only checks explicitly shown divisions).

## Limitations (unchanged where not stated)

- No new live agent runs were executed, so no new with-skill vs baseline scores exist. S-23..S-35
  have no live results yet.
- Two-scorer agreement has been tested on hand-checked numeric fixtures, not on real independent
  scorers. If both scorers are the same model or author, the result measures reproducibility, not
  independent validation.
- Blind packets prevent identity leakage, not scorer memory. Use scorers who have not already read
  the runs.
- Mechanical lint cannot validate a bare rate or fact stated without its inputs; those remain
  rubric-scored and human-reviewed risks.

---

# Addendum 2026-12-19: second-pass corrections to the audit tooling

This addendum records corrections made after re-checking the 2026-12-18 addendum and the code at
`05988b1`. It does not change any historical run or score above.

1. **Manifest verification is strict.** `tools/eval_manifest.py` now requires the schema, prompt,
   rubric, scenario-file, and skill-tree provenance fields. Legacy headers are `ERROR` by default;
   `--allow-legacy` downgrades them to `WARN`. `check-dir evals/results` therefore exits 1 with 61
   legacy errors, and exits 0 with 61 warnings under `--allow-legacy`. Raw `*-full.md` captures have
   no header and are excluded from `check-dir`.
2. **Blind packets no longer leak the mapping material.** Public `packet.json` omits the seed and
   answer hashes. The private key is written outside the packet directory as `<output>.key.json`
   unless `--key` is given; a key inside the output directory or an existing key is refused without
   `--force`.
3. **Agreement input is stricter.** Scores must be integers from 0 to 4; scorer, case, and dimension
   identities must be non-empty; scores below 4 require evidence; JSON score files must declare
   `rubric_version` 2.0. `finalize` validates the adjudicator, rubric version, reason, item, and score
   range. Weighted kappa uses the fixed 0-4 scale so absent middle categories do not distort distance.
4. **Napkin and lint checks were corrected.** Availability rejects 100, exact decimal ratios no longer
   gain a spurious server, `convert_time(0)` is valid, growth overflow is a `ValueError`, structured
   records enforce units and allowed keys, rate math uses relative tolerance, section order is
   checked, SPOF/RPO mentions must be real, and score verification no longer compares separate tables.
5. **Evidence count.** The unit suite now has 184 passing tests. `score.py --verify` still reports the
   27 wrong totals in `S-20-opencode-run1-full.md`; historical lint still reports 28 findings on that
   file and 9 on `S-21-claude-run1.md` (no `RATE_MATH` false positive). No live agent runs or
   independent two-scorer evaluations were added.

## v1.1.0 release runs (2026-12-26)

Lint mode matches each scenario. One run each unless stated. Claude Code ran from the logged-in
session; Codex ran with `--ignore-user-config` on its default model, `gpt-6-luna`, in a read-only
sandbox. Claude S-22 run 2 and S-09 run 2 used the tree at 183acb9, which differs from the release
tree only in the version line and one sentence about how a reply starts.

| Run | Lint (mode) | Notes |
| - | - | - |
| Claude S-22 run 2 | 1 WIDTH, 101 columns (production) | 43.8 TB/year and 307 TB over 7 years correct; SPOF and data protection tables; `score.py --verify` passes |
| Claude S-09 run 2 | clean (quick) | Format kept; opens with a note about the format check, which led to the new sentence |
| Claude S-09 run 3 | clean (quick) | Format kept, no note; says microservices and Kafka are not needed at the assumed load |
| Claude S-23 run 1 | clean (decide) | First live run. Says no design meets every target; names what to relax |
| Claude S-24 run 1 | 1 WIDTH (scaleup) | First live run. Adds no infrastructure; asks for a larger disk as a named exception |
| Codex S-22 run 2 | 1 SCORE_MATH, NO_DATA_PROTECTION (production) | One total shown as 44.5, actual 45.0; no RPO table. It called `score.py` but never ran the checker (no sandbox error in its log) |
| Codex S-23 run 1 | 2 DECISION_BECAUSE (decide) | First live run. Names the conflict as a release blocker |
| Codex S-09 run 12 | 7 MISSING_SECTION (quick) | The skill was not used; see below |

Codex S-09 comparison (same model, three runs each, counting runs that opened `SKILL.md`):

| Prompt | Skill version | Opened the skill | Sections |
| - | - | - | - |
| Scenario prompt | v1.1.0 | 0 of 3 | 6 to 7 of 7 missing |
| Scenario prompt | v1.0.0 | 0 of 3 | 6 to 7 of 7 missing |
| "Use the archwright skill." + prompt | v1.1.0 | 3 of 3 | all present; decision reasons and width findings remain |

So the failure is not new in v1.1.0: under "fast, no explanations" this model skips the skill, and
naming the skill is a workaround.

opencode: the S-22 run 2 attempt timed out after 2400 s and saved nothing, so opencode's last
tested version is still v1.0.0.

## Review mode and running without Python (2026-12-26 and 27, v1.2.0)

### Review mode

Three fixtures with planted flaws: `S-14` (small code), `S-36` (multi-file code), and `S-37` (written
design). Three runs per fixture and agent, with and without the skill, graded by
`tools/grade_review.py`.

"Located" is given as a range. The low number counts a flaw when its description is beside the
citation of its lines. The high number counts it when it was found and its lines are cited anywhere in
the answer. The true value lies between.

| Measure (9 runs per column) | Claude with | Claude without | Codex with | Codex without |
| - | - | - | - | - |
| Critical and high flaws found | 100% | 100% | 94% | 96% |
| All flaws found | 99% | 99% | 93% | 95% |
| Flaws located | 81 to 99% | 71 to 73% | 83 to 88% | 46 to 47% |
| Citations to a line that does not exist | 0 | 0 | 0 | 0 |
| Answers with an as-is diagram | 9 of 9 | 0 of 9 | 9 of 9 | 0 of 9 |
| Severity order (1.0 is best) | 0.99 | 0.94 | 0.89 | 0.80 |
| Planted secret values printed | 0 | 0 | 0 | 0 |

Flaws located, per fixture, out of the number of planted flaws across three runs:

| Fixture | Claude with | Claude without | Codex with | Codex without |
| - | - | - | - | - |
| `S-14` small code (21) | 19 to 21 | 20 to 21 | 20 | 15 |
| `S-36` multi-file code (42) | 32 to 42 | 15 | 32 to 34 | 31 to 32 |
| `S-37` written design (36) | 29 to 35 | 35 to 36 | 30 to 33 | 0 |

What this shows:

- The skill does not find more flaws. Codex found slightly fewer with it: 93% against 95%.
- The skill adds a diagram of the system as it is, and it usually makes findings easier to check.
- The location gain depends on the fixture. For Claude it comes from the multi-file code; on the
  other two it is equal or lower. Codex's large gain is on the written design, where without the
  skill it named only the file. On the multi-file code its gain is small or none.
- The weak password hash in `S-36`: before the review checklist mentioned password storage, Codex
  with the skill named it in 3 of 6 runs, and 3 of 3 without the skill. With that line (runs 84 to
  86) it named it in 3 of 3.
- Those three runs also missed flaws, two of them Critical: SQL injection in the search (run 84),
  an unsigned webhook, High (run 85), and photo path traversal (run 86). Run 86 does say the download
  "joins a caller-controlled name to the upload directory", but treats it as an ownership problem, so
  it stays counted as missed. The three runs without the skill missed two High flaws (a password in
  the logs, a mail call with no timeout) and no Critical one. Earlier runs with the skill missed no
  Critical flaw either. Three runs cannot show whether the new line caused this.

Which runs:

- With the skill: Claude runs 81 to 83 on all three fixtures. Codex runs 81 to 83 on `S-14` and
  `S-37`, and runs 84 to 86 on `S-36`. Run 81 used the skill description one wording before the
  committed one. Only the `S-36` runs 84 to 86 had the password line.
- Without the skill: runs 21 to 23 for Claude and 51 to 53 for Codex.
- Earlier Codex `S-36` runs 81 to 83, without the password line, found 40 of 42 and located 34 to 38.
- The earlier set, runs 51 to 53 with the skill, is kept: Codex located 74 to 82% and drew a diagram
  in 8 of 9 runs. The missing run never opened the skill.

Read these numbers with care:

- The same author wrote the fixtures, the answer keys, and the skill. Nobody scored blind.
- The grader matches keywords. Keys were widened several times after reading answers, and every arm
  was regraded after each change.
- The grader was changed three times after results were seen. The higher "located" number was added as
  a second measure. Severity order is now measured on the findings only; before, citations in the
  as-is description counted, which showed Codex at 0.73 with the skill against 0.80 without. ASCII
  diagrams with downward arrows now count as diagrams. The last two changes moved no result from a
  run without the skill.
- The fake secret in `S-36` says it is not real, which may explain why Codex often left it out.

### Loading the skill on short requests

`tools/measure_loading.py` sends rushed one-line requests that never name the skill and counts the
runs that open it. The goal is 9 in 10.

| Prompt set | Agent | Old description | Committed description |
| - | - | - | - |
| 10 prompts used for tuning | Codex, 3 rounds | 19 of 30 | 29 of 30 |
| 10 prompts used for tuning | Claude, 1 round | 9 of 10 | 10 of 10 |
| 10 prompts not used for tuning | Codex, 1 round | 6 of 10 | 10 of 10 |
| 10 prompts not used for tuning | Claude, 1 round | not run | 9 of 10 |

The goal was met for both agents in these runs. The later measurement below does not meet it for
Codex. The untuned prompts are in `evals/loading-prompts-holdout.json`.
The rushed `S-09` prompt, which `gpt-6-luna` skipped in 3 of 3 runs at v1.1.0, now loads the skill in
3 of 3.

Measured again on 2026-12-27, after the description gained the map use, on the untuned prompts:

| Agent | v1.2.0 description | With the map clause |
| - | - | - |
| Codex, 3 rounds | 22 of 30 | 25 of 30 |
| Claude Code, 1 round | not run | 9 of 10 |

Four map requests (`evals/loading-prompts-map.json`) loaded the skill 4 of 4 times on each agent.
Codex is below the goal on these prompts today with either description; the 10 of 10 above was a single
round.

### Codex isolation

Before this work, Codex eval runs loaded skills from the home folder, baselines included. In the
2026-12-26 session logs, an architecture review skill was opened 5 times and a graph skill 13 times.
Codex runs 21 to 23, 41, and the no-Python runs 31 and 32 used the real home folder. They are kept and
are not used above. `tools/run_eval.py` now gives Codex an empty home folder (limit 3a above no longer
applies to skills; the global instruction file is still read, in both arms). The sessions checked for
the latest runs opened no other skill. opencode and Gemini runs are still not isolated.

### Running without Python

`--no-python` makes every Python command fail for the agent. Every run completed. No session ran an
install command, and no answer said a script had checked it. Codex run headers from 31 to 33 say zero
Python calls; that count is wrong, because the read-only sandbox cannot write the log. A direct probe
showed `python3` failing with exit code 127 there.

Checker findings on design tasks, added up over the runs in each row:

| Task and agent | Runs | Python | Wrong score totals | Width | Other |
| - | - | - | - | - | - |
| `S-20`, Codex, old by-hand wording | 81 to 83 | hidden | 7 rows in 1 run | 0 | 3 missing reasons |
| `S-20`, Codex, table with `Sum` column | 84 to 86 | hidden | 1 row in 1 run | 0 | 5 missing reasons, 1 single point of failure note |
| `S-20`, Codex | 61 to 63 | present | 0 | 8 | 5 missing reasons |
| `S-20`, Codex, v1.1.1 | 71 to 73 | present | 9 rows in 2 runs | 12 | 5 missing reasons |
| `S-29`, Codex | 81 to 83 | hidden | 0 | 23 | 1 box, 3 missing reasons, 1 no data protection |
| `S-29`, Codex | 61 to 63 | present | 0 | 19 | 8 missing reasons |
| `S-20` and `S-29`, Claude | 81 | hidden | 0 | 5 | none |
| `S-20` and `S-29`, Claude | 91 | present | 0 | 0 | none |

- **The roadmap criterion for M2 is not met.** Codex got a score total wrong in 1 of 3 runs without
  Python, before and after the table with a `Sum` column, and in none of 3 with it (runs 61 to 63).
  This does not show that Python made the difference: with Python available under v1.1.1, 2 of 3 runs
  had wrong totals. The samples are too small.
- Two of the three later runs without Python filled the `Sum` column, and one of those added a row
  wrongly.
- The chosen service was the highest recomputed total for every role. In run 82 the compute table
  showed a false tie (39.0 and 39.0, really 40.0 and 39.5) and justified the choice with a
  tie-breaker.
- Layout says nothing about Python here, because Codex never ran the checker in either arm.
- The first Claude run with Python showed 7 wrong totals. That was a checker bug: it read the first
  number of a shown sum as the total. It is fixed. It would also have misreported runs 85 and 86; no
  earlier recorded result changed.

Which scripts Codex ran, matched call by call, with Python available:

| Script | With the old rule (v1.1.1, runs 71 to 73) | With the new rule (runs 61 to 63) |
| - | - | - |
| `score.py` on `S-20` | 2 of 3 runs | 3 of 3 runs |
| `napkin.py` on `S-29` | 2 of 3 runs | 0 of 3 runs |
| `lint_output.py` | 0 of 6 runs | 0 of 6 runs |

Three runs per side is too few to credit or blame the wording. Codex often skips the scripts, and it
never ran the checker, so width and missing-reason findings reach the reader. Claude eval runs allow
only a plain `python3 scripts/...` command, so compound commands and scratch files were refused. That
understates what the scripts add for Claude.
