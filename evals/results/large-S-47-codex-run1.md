<!-- Codex CLI, S-47 prompt on healthchecks at 54c16e9243a4, skill bdaff3a -->
<!-- files written: .github/workflows/tests.yml, docs/architecture-map.lock.json, docs/architecture-map.md, tools/map_check.py -->

**Map mode — complete.**

Added:

- [docs/architecture-map.md](docs/architecture-map.md) — request flow, major parts, and connections, with source citations. It does not verify production topology or external provider availability.
- [docs/architecture-map.lock.json](docs/architecture-map.lock.json) — fingerprints for cited code.
- [tools/map_check.py](tools/map_check.py) and a check in the existing GitHub Actions workflow. CI checks the map once per workflow run and fails when cited code or source files need review.

The freshness check passes locally. Update the map and its recorded marks when CI flags changes.
