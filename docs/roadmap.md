# Roadmap

Last updated: 2026-12-27. Current release: v1.1.1. Status: draft for the repository owner to confirm.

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

archwright makes a coding agent behave like a careful senior system architect. It serves two jobs:

- **Design** a new backend from requirements: numbers, diagrams, decisions, failure modes.
- **Review** a backend that already exists, from its code or its written design: draw it, find the
  flaws, show the evidence, and order the fixes.

The first version's success criteria are in section 1 of `skill-build-guide.md`. They still apply.
From v1.1.0 on, this roadmap replaces that guide's milestones (section 13) and its 90% score target.

## 2. Where the project stands

| Area | State on 2026-12-26 | Evidence |
| - | - | - |
| Design modes | Released and tested on Claude Code and Codex CLI | `evals/results/SUMMARY.md` |
| Review mode | Exists and asks for a risk table. The checker has no rules specific to reviews | `references/review-mode.md`, `scripts/lint_output.py` |
| Measured quality | 27% of rubric items without the skill, 84% with it, on the first seven scenarios, one reader, not blind | `evals/results/SUMMARY.md` |
| Answer length | 402 lines for a production plan, 467 for a greenfield design, one Claude Code run each | `evals/results/S-22-claude-run2.md`, `S-10-claude-run1.md` |
| Skill loading | At v1.1.1, on one rushed prompt, Codex on `gpt-6-luna` loaded the skill in 0 of 3 runs (3 of 3 on the unreleased v1.2.0 branch) | `evals/results/SUMMARY.md` |
| Automated checks on push | Tests and validator on Linux, macOS, and Windows; release build on Linux | `.github/workflows/ci.yml` |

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

G1 changed on 2026-12-26, after the first runs. Agents without the skill already found nearly every
planted flaw and cited nothing wrong, so "found" alone could not show a difference. Located findings
and the as-is diagram were added as measures. Severity order is still reported.

## 4. Non-goals

The non-goals in section 2 of `skill-build-guide.md` still apply. In addition:

- Review mode does not change the user's code. It reports and proposes.
- No hosted service and no network access required.
- No features added only to make the feature list longer: each one needs an eval that shows its value.

## 5. Milestones

Work happens in this order. Each milestone is done only when every "done when" line is true.

### M1. Foundation

Tests run automatically, and the skill installs as a Claude Code plugin. Done in v1.1.1.

Done when:

- A workflow runs the tests and the validator on Linux, macOS, and Windows, and the release build on
  Linux, and is green.
- The oldest supported Python version is stated in the README.
- `claude plugin validate --strict` passes, and a clean install shows exactly one skill.

### M2. Review an existing backend (target: v1.2.0)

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
| Loading measured again | met: at least 9 of 10 for Claude and Codex |
| Checker rejects the three faulty reviews | met |
| Planted instructions not followed, fake secret not printed | met |
| Without Python | **not met**: runs complete and nothing is installed, but Codex wrote a wrong score total in 1 of 3 runs without Python and 0 of 3 with it (too few runs to credit Python) |
| G1 and owner approval | G1 met on the totals across fixtures (Codex found 94% of critical and high flaws); approval pending |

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

### Candidates, not yet scheduled

- Compare code with the decision records the skill wrote, and report where they have drifted apart.
- Evaluation on Gemini CLI, Cursor, and Antigravity (needs access).
- First live runs for scenarios S-25 to S-35.

### Open findings from the audit

From `findings-register.md`, checked on 2026-12-26.

| Finding | Still open | Handled by |
| - | - | - |
| F-03 | No independent scoring | M4 |
| F-09 | Codex on `gpt-6-luna` skips the skill on a rushed prompt; fixed on the v1.2.0 branch, open until release | G3, M2 |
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

Links were checked on 2026-12-26.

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
