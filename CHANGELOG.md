# Changelog

All notable changes to the archwright skill. Dates are ISO 8601.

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
