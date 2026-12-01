# archwright

> An agent skill that turns a vague product idea into a durable, reliable, industry-ready backend
> architecture, and shows its reasoning in the terminal.

**Status: v0.1 (pre-release, private).** The skill is installable and its helper scripts are tested
(`python3 -m unittest discover -s tools/tests`). It ships a core `SKILL.md`, seventeen reference files
(workflow, output contract, estimation, decisions, diagrams, architecture styles, hosting, three cloud
files, review mode, seven topic packs), two worked examples, and three helper scripts.

Evidence so far: on Codex CLI only, the skill raised the author's rubric score from about 27% to about
84% across seven scenarios (`evals/results/SUMMARY.md`). That is a soft, single-reader number from one
agent. It has **not** been verified on Gemini CLI, Claude Code, or any other agent, and one failure
(hurried prompts with a named technology) is unresolved. Do not read this as "works on all agents".
Per-cloud deep dives, reference designs, and cross-agent smoke tests come next
(`docs/superpowers/plans/`).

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

It covers the mainstream architecture styles (modular monolith, microservices, event-driven,
serverless, CQRS, cell-based, data pipelines, and more) and says when each is the wrong tool.

It is meant to work on every frontier coding agent that supports the open
[Agent Skills](https://agentskills.io/specification) format (`SKILL.md` plus optional `references/`,
`scripts/`, `assets/`), not just one vendor's.

## Install (v0.1)

```bash
bash tools/install.sh --agent claude --scope user      # ~/.claude/skills/archwright
bash tools/install.sh --agent codex  --scope user      # ~/.agents/skills/archwright
bash tools/install.sh --agent gemini --scope user      # ~/.agents/skills/archwright (alias)
bash tools/install.sh --agent generic --dest /path/to/skills
```

Add `--dry-run` to preview and `--scope project` to install into the current project. Skill
locations for Claude Code, Codex, and Gemini CLI are documented by their vendors; other agents are
unverified (see `docs/skill-build-guide.md`, section 10). Start a new session and ask a system design
question to activate the skill.

Helper scripts (stdlib-only Python, run through `python3`):

```bash
python3 skills/archwright/scripts/napkin.py avail 99.95          # capacity and availability math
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
