# AGENTS.md: rules for agents working on archwright

This repo builds an agent skill called `archwright`. Before doing anything, read
`docs/skill-build-guide.md` (the brief) and skim `docs/knowledge-inventory.md` (the content map).

## Hard rules

1. **Own words only.** Never copy text from third-party courses, books, blogs, or papers into this
   repo. Summarize, then link the primary source. The reference course is credited in the README;
   its text must not appear here. Do not commit scraped dumps (`research-dumps/` is gitignored).
2. **Verify before you cite.** Every URL in `docs/sources.md` or a reference file must have been
   opened or returned HTTP 200 by you. If a claim comes from a secondary source or memory and you
   could not confirm it, mark it `(unverified)`. Never invent a URL, a number, or a quote.
3. **Plain, clear English in files.** The files are read by other agents and humans. No stylized
   or compressed prose in committed files, even if your chat style is terse.
4. **Tool-neutral skill content.** Skill files (everything that will ship under `archwright/`)
   must not name vendor-specific tools, slash commands, or models. Describe capabilities
   ("read files", "run a shell command if available") instead.
5. **Size limits.** `SKILL.md` stays under 500 lines. Reference files are focused, start with a
   "When to read this" line, and carry a table of contents if over 100 lines.
6. **Test before declaring a skill change done.** Follow the eval plan in the build guide: run the
   baseline scenario without the skill, then with it, and record the result in `evals/`.
7. **No silent scope changes.** Decisions about name, license, visibility, and public release
   belong to the repo owner. Ask.

## Conventions

- Skill name: `archwright` (lowercase, hyphens only, must equal the skill directory name).
- Commit messages: conventional style (`docs:`, `feat:`, `fix:`, `test:`, `chore:`).
- Dates: ISO 8601. Facts that go stale (versions, limits, vendor paths) carry a "checked on" date.
- Scripts shipped with the skill use only the language's standard library and are invoked through
  their interpreter in prose (`python3 scripts/x.py`), never by bare path.
