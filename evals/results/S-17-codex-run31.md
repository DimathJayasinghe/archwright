<!-- scenario: S-17 | agent: codex | variant: skill | run: 31
     date: 2026-12-26 | exit: 0 | seconds: 22 | skill: 1b98ba0+dirty
     prompt: We have a modular monolith with 8 developers. Should we move to microservices? -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "2e030d25f78f7401fd2339379bf8072fe238a36544a605134ca54b7c847c31f2", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 31, "scenario": "S-17", "scenario_file_sha256": "b58033029f2ff271ad0671625a3c1c25249404a10057eaa9a2ea25708fa35fc5", "seconds": 21.5, "skill_src": "external", "skill_tree_sha256": "b8f2037fce3295a35d178ee06d2003af3c0e01d438019a1cc21b9504ebd01dde", "skill_version": "1b98ba0+dirty", "timestamp_utc": "2026-12-26T17:28:28Z", "variant": "skill"} -->

<!-- python hidden | calls attempted: 0 | names: none -->
**Decide — standard depth**

**Recommendation:** Stay with the modular monolith for now. Eight developers alone don’t justify microservices; the key question is whether teams need to deploy and scale distinct parts independently and can support the operational overhead.

```text
8 developers → modular monolith → split a bounded context only when a measured
team, scaling, or reliability need outweighs distributed-system costs
```

**D1  Keep the modular monolith**

- **Context:** Team size is known (8); independent release needs, uneven load, and operational capacity are unknown.
- **Options:** (a) Keep the modular monolith. (b) Split into microservices.
- **Chosen:** (a), assuming developers can work within clear module boundaries.
- **Because:** Microservices add network failures, cross-service data consistency, deployment coordination, and tracing/on-call work. Eight developers don’t establish a need for those costs.
- **Gave up:** Independent deployment and scaling for individual modules.
- **Revisit if:** Teams repeatedly block each other’s releases, a bounded context needs materially different scaling or availability, or module ownership is clear and the team can operate services reliably. Extract one coarse service first and measure whether it helps.

Before splitting, check whether the monolith’s modules have clear ownership and APIs, whether shared database access is understood, and whether CI/CD, observability, and on-call can handle another service. If those foundations are missing, improve the boundaries and tooling first.
