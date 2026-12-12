# archwright

> An agent skill that turns a vague product idea into a durable, reliable, industry-ready backend
> architecture, and shows its reasoning in the terminal.

**Status: v1.0.0, public.** Installable with one command, helper scripts tested
(`python3 -m unittest discover -s tools/tests`), and evaluated on seven scenarios with and without
the skill (`evals/results/SUMMARY.md`): 27% of the rubric without the skill, 84% with it, scored by
the author, against a 90% target that is not met yet. Most runs used Codex CLI; Claude Code and
opencode have fewer scenarios.

| Agent | Status (checked 2026-12-02) |
| - | - |
| Claude Code | Tested: greenfield, hurried greenfield, production plan, feature design |
| Codex CLI | Tested: greenfield, review, decide, production plan, feature design |
| opencode | Tested: greenfield, production plan, feature design |
| Gemini CLI, Cursor, Antigravity | Expected to work (they read the same Agent Skills format); not yet evaluated |

Known limitation: under strong time pressure ("fast, no explanations") Codex keeps the arithmetic
but may rename sections and skip decision blocks.

## How this was built

archwright was built with AI coding agents in two days; every commit carries an agent co-author
trailer. The skill is measured, not assumed: scenario prompts run with and without it and are scored
against a fixed rubric, and the results are kept in `evals/results/`. The scoring is by one person
(the author), so read the numbers as a first measurement, not a benchmark.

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
6. **Review** an existing system or repo the same way (explain the architecture as it is, then
   find the risks).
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

Manual install: download `archwright-v1.0.0.zip` from the
[releases page](https://github.com/DimathJayasinghe/archwright/releases) and unzip it into your agent's
skills folder (for example `~/.agents/skills/` or `~/.claude/skills/`), so the result is
`<skills folder>/archwright/SKILL.md`.

Without Node.js, clone the repository and use the bundled installer:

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
design question to activate the skill.

Helper scripts (stdlib-only Python, run through `python3`):

```bash
python3 skills/archwright/scripts/napkin.py avail 99.95          # capacity and availability math
python3 skills/archwright/scripts/napkin.py chain 99.99 99.9x3    # availability of a request path
python3 skills/archwright/scripts/score.py < candidates.txt      # weighted service-fit scores
python3 skills/archwright/scripts/scaffold_docs.py --set all     # architecture docs skeleton
python3 skills/archwright/scripts/lint_output.py answer.md       # check an answer against the contract
printf 'A | x\n-> 1 sync\nB | y\n' | python3 skills/archwright/scripts/diagram.py stack   # aligned boxes
python3 -m unittest discover -s tools/tests -v                   # repository tests
python3 tools/validate_skill.py skills/archwright                # skill format check
```

## Read in this order

| File | What it is |
| - | - |
| [`docs/skill-build-guide.md`](docs/skill-build-guide.md) | **Start here.** The brief for agents that will build the skill: goals, constraints, layout, workflow, output contract, cross-agent rules, eval plan, milestones. |
| [`docs/knowledge-inventory.md`](docs/knowledge-inventory.md) | The theory and practice the skill must encode: ~40 core topics, ~25 topics beyond the reference course, decision triggers, reference designs. |
| [`docs/sources.md`](docs/sources.md) | Verified primary sources, with a note on what was and was not verified. |
| [`AGENTS.md`](AGENTS.md) | Rules for any agent contributing to this repo. |

## Inspiration and credit

The topic coverage was benchmarked against the free interactive course
[System Design](https://designed-to-scale.vercel.app/#/) by Dilum Sanjaya (40 lessons, 9 modules).
This repository contains no text copied from that course. The inventory is written in our own
words and extended with primary sources the course does not cover.

## License

MIT. See [`LICENSE`](LICENSE).
