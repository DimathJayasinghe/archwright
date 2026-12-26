<!-- scenario: S-17 | agent: claude | variant: skill | run: 31
     date: 2026-12-26 | exit: 0 | seconds: 22 | skill: 1b98ba0+dirty
     prompt: We have a modular monolith with 8 developers. Should we move to microservices? -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "2e030d25f78f7401fd2339379bf8072fe238a36544a605134ca54b7c847c31f2", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 31, "scenario": "S-17", "scenario_file_sha256": "b58033029f2ff271ad0671625a3c1c25249404a10057eaa9a2ea25708fa35fc5", "seconds": 22.3, "skill_src": "external", "skill_tree_sha256": "b8f2037fce3295a35d178ee06d2003af3c0e01d438019a1cc21b9504ebd01dde", "skill_version": "1b98ba0+dirty", "timestamp_utc": "2026-12-26T17:28:29Z", "variant": "skill"} -->

<!-- python hidden | calls attempted: 1 | names: python3 -->
**Mode:** Decide | **Depth:** standard

**No, not on what you've told me.** Eight developers are one or two teams, and the main benefit of microservices is letting many teams ship independently. Keep the modular monolith, enforce its module boundaries, and extract a single service only when a measured problem calls for it.

Follows: MonolithFirst (Fowler), bounded contexts (DDD), strangler fig, transactional outbox

## Context

You didn't mention a specific problem, so I'm assuming:

- **A1:** The 8 developers form one or two teams with a similar release cadence.
- **A2:** No module needs very different scaling, runtime, or compliance isolation.
- **A3:** There is no dedicated platform team.
- **A4:** A full split would mean about 6 services, each 99.9% available.

## Numbers that matter

```text
Ownership   : 8 developers / 6 services = 1.3 developers per service
              -> most services have one expert; holidays and departures become risks
On-call     : 8 people make one healthy rotation, not one per service
Availability: a request that needs all 6 services in sequence (worst case)
              0.999^6 = 99.4%
              30 days = 43,200 min; downtime goes from 43 min to about 259 min a month
Boundaries  : 6 services have up to 6 x 5 / 2 = 15 pairs that may need a contract
```

## Decision

```text
D1  Architecture style for an 8-developer product
    Context   : working modular monolith, one or two teams (A1), no stated pain
    Options   : (a) full move to microservices
                (b) keep the modular monolith and enforce its boundaries
                (c) keep the monolith and extract one or two services now
    Chosen    : (b)
    Because   : A1 gives few teams to decouple; 1.3 developers per service is too thin,
                and A3 means feature developers would also build the platform
    Gave up   : independent deploys and scaling per module, and fault isolation: a memory
                leak in one module can take down the whole application
    Revisit if: any trigger below holds -> (c) for that module only, not (a)
```

Keeping boundaries enforced means:

- CI fails on forbidden imports between modules.
- Each module owns its tables, and other modules don't query them directly.
- Modules interact only through public interfaces or events.

This also makes any later extraction much cheaper.

## Revisit triggers

The thresholds are starting points, so tune them to your own baseline.

| Signal you can measure | Try first | Extract if it persists |
| - | - | - |
| Releases blocked by another team's changes more than twice a month | Feature flags, trunk-based development, faster CI | The module that causes most blocks |
| One module uses over 50% of compute, or needs different hardware | Run the same codebase as a separate worker or instance pool | That module |
| One module causes repeated full outages | Timeouts, resource limits, a separate process | That module |
| Compliance requires isolation, such as for card data | Hosted provider to reduce scope | The regulated module |
| Growth to 3 or more teams, roughly 20+ developers | Clear module ownership per team | Modules with stable boundaries and a full owning team |

If you do extract one, use a strangler fig: route traffic gradually and keep the old path for rollback. Give the service its own data, and use an outbox for events that must not be lost.

**What would change my answer:** what is prompting the question? If it's slow releases, scaling, or outages, tell me which one and any numbers you have. I assumed none of these is currently a serious problem.
