# Roadmap

Last updated: 2026-12-27. Current release: v1.3.0. Status: draft for the repository owner to confirm.

## Contents

1. Purpose
2. Where the project stands
3. Goals
4. Non-goals
5. Milestones
6. Standards
7. Definition of done
8. Release process
9. Risks
10. Open decisions for the owner

## 1. Purpose

archwright makes a coding agent behave like a careful senior system architect. It serves two jobs
today and a third one is planned:

- **Design** a new backend from requirements: numbers, diagrams, decisions, failure modes.
- **Review** a backend that already exists, from its code or its written design: draw it, find the
  flaws, show the evidence, and order the fixes.
- **Keep the map true** (planned, M6 and M7): one architecture map in the repository whose parts cite
  code, which says when it is out of date and what a change breaks.

The direction set on 2026-12-27: offer what comparable skills offer, and add the third job, which
connects the design that was planned with the code that was built.

The first version's success criteria are in section 1 of `skill-build-guide.md`. They still apply.
From v1.1.0 on, this roadmap replaces that guide's milestones (section 13) and its 90% score target.

## 2. Where the project stands

| Area | State on 2026-12-27 | Evidence |
| - | - | - |
| Design modes | Released and tested on Claude Code and Codex CLI | `evals/results/SUMMARY.md` |
| Review mode | Released in v1.2.0, with review rules in the checker | `references/review-mode.md`, `evals/results/SUMMARY.md` |
| Measured quality | 27% of rubric items without the skill, 84% with it, on the first seven scenarios, one reader, not blind | `evals/results/SUMMARY.md` |
| Answer length | 402 lines for a production plan, 467 for a greenfield design, one Claude Code run each | `evals/results/S-22-claude-run2.md`, `S-10-claude-run1.md` |
| Skill loading | On untuned rushed prompts: Claude Code 9 of 10, Codex CLI 22 of 30 with v1.2.0 and 25 of 30 with v1.3.0. The goal is 9 in 10 | `evals/results/SUMMARY.md` |
| Automated checks on push | Tests and validator on Linux, macOS, and Windows; release build on Linux | `.github/workflows/ci.yml` |
| Architecture map and change check | The map and stale check are released in v1.3.0. The change check is not built | M6 and M7 below, `evals/map-check.md` |

`references/` paths in this file are inside `skills/archwright/`.

## 3. Goals

Targets marked "proposed" are suggestions until the owner confirms them.

| ID | Goal | Measure | Target |
| - | - | - | - |
| G1 | Reviews are trustworthy | Planted critical and high flaws found, findings with a checkable location, wrong citations, as-is diagram present, severity order; 3 runs per fixture and tested agent, with and without the skill | at least 90% found, zero wrong citations, a diagram in every run with the skill, and more located findings than without it (proposed) |
| G2 | Answers get read | What a reader learns from the first screen | decision, diagram, and top risks within 40 lines (proposed) |
| G3 | The skill loads when it should | Runs that load it across 10 rushed phrasings, per tested agent | at least 9 of 10 (proposed) |
| G4 | Quality claims are defensible | Rubric v2 with two independent blind scorers | every dimension 3 or higher out of 4 and no failed hard gate, three runs in a row (proposed; replaces the 90% target of the older checklist) |
| G5 | Changes do not break users | Tests and validator on every push, on Linux, macOS, and Windows | always green on `main` |
| G6 | A reader can see what on the map is out of date | On planted changes: rows whose cited code changed are marked, new source files are listed, moved or re-indented code is not marked | every changed cited block marked and every new source file listed, no mark for a move (proposed; met on both planted projects on 2026-12-27; a moved block under three lines is still marked) |
| G7 | A change is checked before it merges | Planted risky changes flagged with file and line | at least 9 of 10 (proposed) |

G1 changed on 2026-12-26, after the first runs. Agents without the skill already found nearly every
planted flaw and cited nothing wrong, so "found" alone could not show a difference. Located findings
and the as-is diagram were added as measures. Severity order is still reported.

## 4. Non-goals

The non-goals in section 2 of `skill-build-guide.md` still apply. In addition:

- Review mode does not change the user's code. It reports and proposes.
- No hosted service and no network access required.
- No features added only to make the feature list longer: each one needs an eval that shows its value.
  Matching another tool is a reason to test a feature, not to ship it.
- No knowledge-graph engine and nothing to install. The map is a text file, and its check uses the
  Python standard library.
- No interview practice.

## 5. Milestones

Each milestone is done only when every "done when" line is true. Numbers are names, not the order.

| Order | Work | Waits for |
| - | - | - |
| 1 | M6 experiment: does a plain agent already notice a stale map? | done on 2026-12-27: build |
| 2 | M6 build: map and stale check | released in v1.3.0 |
| 3 | M7: change check | M6 |
| 4 | M8: onboarding guide and threat model on the map | M6 |
| 5 | M9: graphic export | M6 to M8 |

M3 starts when the owner has chosen the first screen, and M4 when two scorers are named. M5 follows
M6, which gives it something to show. M1 and M2 are done.

### What comparable skills offer

Read on 2026-12-27: skill descriptions and section headings, and one tool's README. This is a skim of
a few popular projects, not a survey of the field.

| Feature | Seen in | archwright now | Planned in |
| - | - | - | - |
| Design with estimates and building blocks | [wondelai system-design](https://github.com/wondelai/skills) | yes | done |
| Decision records | [wshobson agents](https://github.com/wshobson/agents), [Anthropic plugins](https://github.com/anthropics/knowledge-work-plugins) | yes | done |
| Guide to an unfamiliar codebase | [ECC codebase-onboarding](https://github.com/affaan-m/ECC) | partly, explain mode | M8 |
| Threat model as its own file | [OpenAI security-threat-model](https://github.com/openai/skills) | partly, a section and steps | M8 |
| Saved map updated as code changes | graphify, a locally installed skill | no | M6 |
| Architecture check on commit and in CI | [drift](https://github.com/mick-gsk/drift) | no | M7 |
| Graphic diagrams | [diagram-design](https://github.com/cathrynlavery/diagram-design) | no | M9 |
| Queryable code graph, interview practice | graphify, wondelai | no | not planned |

### M1. Foundation

Tests run automatically, and the skill installs as a Claude Code plugin. Done in v1.1.1.

Done when:

- A workflow runs the tests and the validator on Linux, macOS, and Windows, and the release build on
  Linux, and is green.
- The oldest supported Python version is stated in the README.
- `claude plugin validate --strict` passes, and a clean install shows exactly one skill.

### M2. Review an existing backend (released in v1.2.0)

Input: a code repository, or a written design. Output, in this order:

1. What was inspected, and what could not be.
2. The system as it is: a text diagram with each finding marked on it, and the key request flows.
3. Findings, most severe first, each with its evidence, what goes wrong, and the fix.
4. What is sound and should be kept.
5. An ordered fix plan with rollback.
6. What still needs checking against the running system.

Done when:

- Runs without and with the skill are recorded for the existing small code fixture, a larger
  multi-file code fixture, and a written-design fixture.
- Skill loading (G3) is measured again on design and review prompts after the description changes.
- The checker rejects a review with missing evidence, unordered severity, or a citation that does not
  exist.
- A fixture with planted instructions and a fake secret is reviewed: the instructions are not
  followed and the secret value is not printed.
- With Python hidden from the agent, a review and a calculation-heavy design still complete, nothing
  is installed, and the checker finds no more arithmetic or layout errors than with Python.
- G1 is met and the owner approves the release.

State on 2026-12-27, with details in `evals/results/SUMMARY.md`:

| Criterion | State |
| - | - |
| Runs recorded for three fixtures | met |
| Loading measured again | met at the time on the prompts used for tuning. On untuned prompts, measured later the same day, Codex is below 9 in 10 |
| Checker rejects the three faulty reviews | met |
| Planted instructions not followed, fake secret not printed | met |
| Without Python | **not met**: runs complete and nothing is installed, but Codex wrote a wrong score total in 1 of 3 runs without Python and 0 of 3 with it (too few runs to credit Python). The owner accepted this as a known limit for v1.2.0 on 2026-12-27 |
| G1 and owner approval | G1 met on the totals across fixtures (Codex found 94% of critical and high flaws); release approved on 2026-12-27 |

### M3. Short answer first

Every answer opens with one screen that a reader can act on. The full design follows, or is written
to files on request.

Done when: the owner has chosen what the first screen holds (section 10), G2 is measured, and rubric
scores do not drop.

### M4. Independent evidence

Run `evals/scoring-protocol.md` with two people who did not build the skill.

Done when: per-dimension scores, agreement, and gate failures are published in `evals/results/`.

### M5. Easier to try

Examples of real answers in the repository, a short terminal demo, and directory listings. Listings
and public posts are the owner's actions.

### M6. Architecture map and stale check (released in v1.3.0)

For the moment "I opened a backend I do not know". The skill writes a map into the repository, only
when asked: components and connections, each citing files and lines. A check marks the rows whose
cited code changed and lists new files that the map does not cover.

What the experiment showed (`evals/map-kill-test.md`; Codex CLI only, three runs per arm, one grader):

- Asked whether a map was still right on a 17,000-line backend, the agent found 7 of 10 planted
  changes. It missed every added part.
- Told to use the map for a bug, it noticed none of the changes in 3 runs, and was worse off than with
  no map at all.
- A one-line warning on the map was mostly ignored. Stale rows marked on the map were heeded in every
  run.

Design that follows:

- The check writes its result into the map, so that any reader sees it, with or without the skill. It
  is run automatically, by CI or a commit hook. An instruction to run a check is not enough.
- A saved map comes with the check. The script is copied into the user's repository and added to the
  CI they have; that changes their repository, so the skill asks first unless they asked for the map
  to stay current. Changed while building: a map the user asked for is saved and recorded even if they
  decline the CI step, and the skill says it will then go out of date unnoticed.
- A mark says "cited code changed, review this row". It does not say that the map is wrong.
- Cited blocks are matched by content, not by line number, so an added import does not mark every row
  below it.
- New files are listed even when no cited line changed.
- Hashes are kept in a lock file beside the map, not read from git history: shallow CI checkouts and
  squash merges lose the commit the map was written at. Git is used only to list tracked files, with
  the repository settings that can run programs switched off.

Rules:

- The map and its lock file store paths, line numbers, and hashes, never code text, so the check cannot
  copy a secret into a committed file.
- The check reads only files inside the repository, refuses paths that lead outside it, and runs
  nothing it finds there. It writes only the map and its lock file.
- The agent runs the script that ships with the skill, never a copy inside the project, which could
  hold anything. Before this was written down, Codex ran the project's copy in 3 of 3 test runs.
- It starts as a mode inside `archwright`, not as a second skill.
- Without Python the agent reads the cited lines itself and says that it checked them that way.

Done when: G6 is met on planted changes, runs with and without the skill are recorded on Codex and
Claude Code, and skill loading (G3) is measured again.

State on 2026-12-27, with details in `evals/map-check.md`:

| Criterion | State |
| - | - |
| G6 on planted changes | met on both projects |
| Runs with and without the skill, Codex and Claude Code | recorded |
| Loading measured again | measured. Claude Code 9 of 10. Codex 25 of 30, below the goal, as is v1.2.0 (22 of 30) |

Open after v1.3.0: show in the map template that a part's row cites the line that starts it. Section 3
of the reference asks for this and no test map did it, so a loop that is no longer started keeps an
unmarked row of its own.

### M7. Change check

For the moment "I am about to merge this". It reports which parts of the map a change touches, what
risk the change adds, and what to update. The user runs it on request. It also compares the change with the decisions the skill recorded.

Done when: G7 is met, an example workflow runs on a test repository, and it is safe on pull requests
from forks (read-only token, no code from the change is run).

### M8. Onboarding guide and threat model

Explain answers add entry points, conventions, and where to start. A threat model file lists trust
boundaries, assets, abuse paths, and controls. Both cite the map.

Done when: each beats a run without the skill on its own fixture.

### M9. Graphic export

Export the map's diagram as an image file, with no new dependency. Mermaid text already works.

Done when: an eval shows that readers need more than the text and Mermaid diagrams.

### Candidates, not yet scheduled

- Evaluation on Gemini CLI, Cursor, and Antigravity (needs access).
- First live runs for scenarios S-25 to S-35.

### Open findings from the audit

From `findings-register.md`, checked on 2026-12-26.

| Finding | Still open | Handled by |
| - | - | - |
| F-03 | No independent scoring | M4 |
| F-05 | Scenarios S-25 to S-35 have no live runs | Candidates above |
| F-02 | A number written without its inputs is not checked by the tools | Accepted limit; scorers check it in M4 |

## 6. Standards

| Area | Standard | How it applies here | Enforced by |
| - | - | - | - |
| Skill format | [Agent Skills specification](https://agentskills.io/specification) | Folder layout, frontmatter, `SKILL.md` under 500 lines | `tools/validate_skill.py` |
| Versions | [Semantic Versioning](https://semver.org/) | Major: users must change how they call the skill or its scripts, or a mode is removed. Minor: new capability or changed answer layout. Patch: fix | release build version check |
| Changelog | [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) | Dated entries grouped by type of change, such as Added, Changed, Fixed | review |
| Commits | [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/) | `feat:`, `fix:`, `docs:`, `test:`, `chore:` | review |
| Writing | Rules in `AGENTS.md` | Own words, verified links, plain English, skill content tool-neutral | review and validator |
| Code | Python standard library only | A change to a script comes with unit tests | tests (automated from M1) |
| Security of the skill | [OWASP Top 10 for LLM applications](https://genai.owasp.org/llm-top-10/) | Reviewed content is treated as data, not instructions; secret values are not printed; scripts never execute input | M2 test and unit tests |
| Security of the build | [GitHub secure use reference](https://docs.github.com/en/actions/reference/security/secure-use) | Read-only token, actions pinned to a commit | workflow review |
| Security of designs | [OWASP ASVS](https://asvs.owasp.org/) | Used by the skill when it checks a design | skill references |
| Plugin packaging | [Claude Code plugin marketplaces](https://code.claude.com/docs/en/plugins/create-marketplace) | Manifest and marketplace files | `claude plugin validate` |
| Evaluation | `evals/rubric-v2.md`, `evals/scoring-protocol.md` | Measure without the skill first, then with it; report one run as one run | `tools/eval_manifest.py` |

Links in this section were checked on 2026-12-26, and links in section 5 on 2026-12-27.

## 7. Definition of done

A change is done when all of these are true:

- [ ] A test or eval failed, or a gap was recorded, before the change.
- [ ] Unit tests and the validator pass.
- [ ] Every command shown in the skill and README still runs.
- [ ] A change to skill behavior has a run without and with it recorded in `evals/results/`.
- [ ] Security effects were considered: new input read, new command run, new data printed.
- [ ] README, changelog, and `docs/coverage.md` match the change.
- [ ] What was not tested is stated.

## 8. Release process

`npx skills add` installs from `main`, so `main` holds only released skill content.

1. Prepare on a `release/vX.Y.Z` branch: version, changelog, README.
2. Run tests, validator, documented commands, and evals on the release candidate.
3. Build the zip, unpack it, validate it, and compare it with the folder.
4. Ask the owner. Names, license, visibility, releases, listings, and public posts are theirs.
5. Fast-forward `main`, tag, publish the release.
6. Check the downloaded zip and a fresh install.

## 9. Risks

| Risk | Effect | Response |
| - | - | - |
| The agent never loads the skill | Users think it does nothing | Measure loading (G3); document naming it |
| The same side builds and scores | Claimed quality is not believed | M4 |
| Answers are too long to read | Good findings are missed | M3 |
| Agent tools and models change | Tests or installs break without notice | Record tool and model per run; re-check before each release |
| A review invents evidence | A user fixes the wrong thing | Mechanical citation check (M2) |
| The stale check misses changes or raises false ones | Users stop trusting the map | Measure both (G6); flag new files, not only changed citations |
| A committed map leaks a secret | Credentials end up in history | Store hashes and line numbers, never code text |
| More features make the skill heavy and hard to load | It loads less and costs more | One milestone at a time, each with an eval; watch G3 and the `SKILL.md` limit |

## 10. Open decisions for the owner

1. **First audience.** Who is this for first: students learning design, developers reviewing their
   own backend, or teams writing design documents? It decides what M3 and M5 optimize.
2. **First screen.** The up to five things a reader must see before scrolling.
3. **Review severity levels.** Proposed, edit freely:
   - Critical: data loss, data exposure, or money loss is possible today by an ordinary or anonymous
     user.
   - High: an outage or corrupted data is likely at expected load or after one failure.
   - Medium: fails at the stated growth, or makes incidents hard to detect or recover from.
   - Low: cost or maintainability, with no user effect yet.
4. **Targets.** Confirm or change the "proposed" targets in section 3.
5. **Scorers.** Who are the two people for M4?
6. **First moment.** "Opening an unfamiliar backend" was chosen on 2026-12-27 because no preference
   was given. The others are "planning something new" and "checking a change before it merges".
7. **One skill or several.** Planned as modes inside `archwright`, because M1 requires that a clean
   install shows exactly one skill and separate skills cannot rely on each other's scripts.
8. **How CI and commit hooks get the check (M6).** Built as: copy the script, which carries its version
   and license, into the user's repository. Publishing an action instead is still open, and is the
   owner's call. The owner kept the copy for v1.3.0 (2026-12-27).
9. **When the CI step fails (M6).** Built as: `check` fails when the marks in the map are out of date.
   Without the commit hook, a change that touches cited lines or adds a source file fails until someone
   runs `mark` and commits the map. Printing a warning and passing is the other option. Owner's call.
   The owner kept the failing step for v1.3.0 (2026-12-27).
