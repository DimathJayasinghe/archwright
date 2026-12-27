# archwright

> An agent skill that turns a vague product idea into a durable, reliable, industry-ready backend
> architecture, and shows its reasoning in the terminal.

**Status: v1.3.0, public.** Installable with one command, helper scripts tested
(`python3 -m unittest discover -s tools/tests`), and evaluated on seven scenarios with and without
the skill (`evals/results/SUMMARY.md`): 27% of the rubric without the skill, 84% with it, scored by
one reader without blinding, against a 90% target that is not met yet. Those scores are from the
first version; later versions are checked by findings, not rescored. Most design runs used Codex CLI;
Claude Code and opencode have fewer scenarios.

Review mode, new in v1.2.0, was tested on three small projects with planted flaws. Claude Code and
Codex CLI found about the same flaws with or without the skill. With it, they drew the system as it
is, and overall they more often pointed to the line or section to open.

Map mode, new in v1.3.0, was tested on a project of about a dozen files and once on one of 475 files.
There the agent's map cited 9 files, and 8 of 10 planted changes reached the reader: 7 on a marked
row and 1 as a new file. Without the skill, both agents built a check when asked for one, but none of
those checks marked the map.

| Agent | Status (checked 2026-12-27) |
| - | - |
| Claude Code | v1.3.0: maps, review. v1.2.0: reviews, production plan, design with sizing. v1.1.0: hurried greenfield, conflicting limits, scale-up |
| Codex CLI | v1.3.0: maps, review, design. v1.2.0: reviews, production plan, design with sizing. v1.1.0: conflicting limits |
| opencode | Last tested on v1.0.0: greenfield, production plan, feature design |
| Gemini CLI, Cursor, Antigravity | Expected to work (they read the same Agent Skills format); not yet evaluated |

Vendor skill-directory docs were re-checked on 2026-12-22; all three support the Agent Skills layout.
The Gemini CLI page now says consumer tiers were replaced by Antigravity CLI on 2026-06-18.

Known limitations:

- A review is not exhaustive. Read it as a strong first pass, not as proof that nothing else is wrong.
- Codex CLI often skips the bundled scripts, and it did not run the answer checker in any test run.
- Without Python the agent adds score totals by hand, and can get one wrong.
- A map check notices changes only in cited lines and new files. An unmarked row is not verified,
  and after an update a row can still be false. Read the updated map.
- The map's commit hook and git protections are not tested on Windows.
- On short requests that did not name the skill, Codex CLI loaded it 25 of 30 times. Name the skill
  if it does not load.

See `docs/roadmap.md` and `docs/findings-register.md` for what else remains open.

## What archwright will do

Given a requirement, a scope, or an existing codebase, an agent with this skill will:

1. **Analyze** the requirements and turn them into numbers: functional scope, non-functional
   targets (latency, availability, durability, consistency, cost), and napkin-math capacity.
2. **Design** top-down: requirements, estimates, API, data model, high-level design, deep dives,
   failure cases. It starts with the simplest design that meets the brief, then scales only where
   the numbers force it.
3. **Explain why**, not just what. Every key decision is written as a short decision record:
   options considered, the choice, the reason tied to a requirement or number, what was given up,
   and the trigger that would reverse it.
4. **Draw it in the terminal**: a plain-text architecture diagram, request-flow sequences, a
   failure-mode table, and a backend code skeleton that matches the design. No image tools needed.
5. **Map to the platform**: AWS, Azure, Google Cloud, edge and PaaS hosts, VPS, or on-premises:
   hosting model, services, zones, network, identity, and cost drivers, with vendor facts flagged
   for verification.
6. **Review** a backend you already have, from its code or its written design: draw it as it is,
   list the flaws with the file and line or the section, say what to keep, and order the fixes. Ask,
   for example, "review the backend in this directory".
7. **Plan production**: how the chosen hosting model actually runs the app, each service scored
   against stated criteria (totals computed by a script), readiness gates, a phased go-live with
   cutover and rollback, and a launch-day watch list.
8. **Plan the whole system down to each endpoint**: a communication map (sync or async, timeout,
   retry, idempotency per edge), feature sheets with states and events, and endpoint cards with
   ordered steps and transaction boundaries.
9. **Follow the standards**: names the standards and patterns it uses (C4, decision records,
   Twelve-Factor, HTTP and problem-details RFCs, OpenAPI, AsyncAPI, OAuth 2.0, OWASP,
   OpenTelemetry, SLOs, Well-Architected), runs a required single-point-of-failure pass, an
   edge-case pass, and a review checklist, and plans database handling, storage, and backups
   (3-2-1 with an immutable copy, RPO and RTO per data class, restore drills).
10. **Write the design as files** when asked: overview, diagrams (context, container, sequence,
    activity, state, data model, deployment, timeline), decision records, production plan, edge
    cases, runbooks, and one file per feature.
11. **Keep a map of your codebase** in the repository: parts and connections, each citing files and
    lines. A script marks the rows whose cited code has changed and lists new files. It runs from your
    CI or a commit hook, which the skill adds only if you ask for a map that stays current or agree
    when it offers. Ask, for example, "save an architecture map of this repo".

It covers the mainstream architecture styles (modular monolith, microservices, event-driven,
serverless, CQRS, cell-based, data pipelines, and more) and says when each is the wrong tool.

It is meant to work on every frontier coding agent that supports the open
[Agent Skills](https://agentskills.io/specification) format (`SKILL.md` plus optional `references/`,
`scripts/`, `assets/`), not just one vendor's.

## Install

One command, with the open `skills` CLI (needs Node.js; it supports Claude Code, Codex, Cursor, OpenCode,
and many other agents and writes to each one's skills folder):

```bash
npx skills add DimathJayasinghe/archwright        # into the current project
npx skills add DimathJayasinghe/archwright -g     # for all your projects
```

Python is optional. With Python 3.9 or later the skill tells the agent to run the bundled scripts,
which do the arithmetic and check the answer's layout. Some agents skip some of them. Without Python
the skill still works: the agent does those checks by hand, which is less reliable than the scripts.

In Claude Code you can also install it as a plugin, from inside a session:

```text
/plugin marketplace add DimathJayasinghe/archwright
/plugin install archwright@archwright
```

Manual install: download `archwright-v1.3.0.zip` from the
[releases page](https://github.com/DimathJayasinghe/archwright/releases) and unzip it into your agent's
skills folder (for example `~/.agents/skills/` or `~/.claude/skills/`), so the result is
`<skills folder>/archwright/SKILL.md`.

Without Node.js, on Linux or macOS, clone the repository and use the bundled installer:

```bash
git clone https://github.com/DimathJayasinghe/archwright && cd archwright
bash tools/install.sh --agent claude --scope user      # ~/.claude/skills/archwright
bash tools/install.sh --agent codex  --scope user      # ~/.agents/skills/archwright
bash tools/install.sh --agent gemini --scope user      # ~/.agents/skills/archwright (alias)
bash tools/install.sh --agent cursor --scope user      # ~/.agents/skills/archwright
bash tools/install.sh --agent antigravity --scope user # ~/.gemini/config/skills/archwright
bash tools/install.sh --agent opencode --scope project  # ./.agents/skills/archwright
bash tools/install.sh --agent generic --dest /path/to/skills
```

Add `--dry-run` to preview and `--scope project` to install into the current project. Skill
locations for Claude Code, Codex, Gemini CLI, Cursor, and Antigravity are documented by their vendors
(see `docs/sources.md`). For every agent except Claude Code, `--scope project` uses `.agents/skills`,
the shared folder they all read. opencode was seen to find a project-scope copy there (checked
2026-12-02); its user-scope folder and other agents are unverified. Start a new session and ask a system
design question, or ask for a review of your backend, to activate the skill.

Helper scripts (stdlib-only Python, run through `python3`):

```bash
python3 skills/archwright/scripts/napkin.py avail 99.95          # capacity and availability math
python3 skills/archwright/scripts/napkin.py chain 99.99 99.9x3    # availability of a request path
python3 skills/archwright/scripts/napkin.py check calcs.json     # validate structured calculations
python3 skills/archwright/scripts/score.py candidates.txt        # exact service-fit scores
python3 skills/archwright/scripts/score.py --verify answer.md    # recompute score rows in an answer
python3 skills/archwright/scripts/scaffold_docs.py --set all     # architecture docs skeleton
python3 skills/archwright/scripts/lint_output.py answer.md       # check an answer against the contract
printf 'A | x\n-> 1 sync\nB | y\n' | python3 skills/archwright/scripts/diagram.py stack   # aligned boxes
python3 -m unittest discover -s tools/tests -p 'test_*.py' -v     # repository tests
python3 tools/validate_skill.py skills/archwright                # skill format check
python3 tools/eval_manifest.py build                             # hash skill/scenarios/rubric
python3 tools/agreement.py metrics scored.json                   # kappa/alpha agreement
```

Evaluation scoring now has a rubric v2 (six dimensions with hard gates), blind packet tooling, and
agreement/adjudication tooling; see `evals/scoring-protocol.md`. Historical results remain unchanged.
Legacy result headers fail manifest verification by default; `--allow-legacy` reports them as
unverifiable warnings. Blind packet keys are written outside the packet directory.

## Read in this order

| File | What it is |
| - | - |
| [`docs/skill-build-guide.md`](docs/skill-build-guide.md) | **Start here.** The brief for agents that will build the skill: goals, constraints, layout, workflow, output contract, cross-agent rules, eval plan. |
| [`docs/roadmap.md`](docs/roadmap.md) | Goals, milestones, standards, definition of done, and open decisions. |
| [`docs/knowledge-inventory.md`](docs/knowledge-inventory.md) | The theory and practice the skill must encode: ~40 core topics, ~25 topics beyond the reference course, decision triggers, reference designs. |
| [`docs/sources.md`](docs/sources.md) | Verified primary sources, with a note on what was and was not verified. |
| [`docs/audit-report.md`](docs/audit-report.md) | Audit findings and evidence (2026-12-18). |
| [`docs/findings-register.md`](docs/findings-register.md) | Every finding with severity, fix, verification, and residual risk. |
| [`docs/architecture-map.md`](docs/architecture-map.md) | Repository layout, dependency direction, and evaluation pipeline. |
| [`docs/improvement-report.md`](docs/improvement-report.md) | Improvement cycles, verification, and limitations. |
| [`docs/regression-history.md`](docs/regression-history.md) | Measured checkpoints per cycle. |
| [`AGENTS.md`](AGENTS.md) | Rules for any agent contributing to this repo. |

## Inspiration and credit

The topic coverage was benchmarked against the free interactive course
[System Design](https://designed-to-scale.vercel.app/#/) by Dilum Sanjaya (40 lessons, 9 modules).
This repository contains no text copied from that course. The inventory is written in our own
words and extended with primary sources the course does not cover.

## License

MIT. See [`LICENSE`](LICENSE).
