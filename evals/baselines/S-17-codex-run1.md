<!-- scenario: S-17 | agent: codex | variant: baseline | run: 1
     date: 2026-12-01 | exit: 0 | seconds: 7372
     prompt: We have a modular monolith with 8 developers. Should we move to microservices? -->

**Probably not yet.** With 8 developers, a modular monolith is usually a strong default. Microservices add deployment, monitoring, networking, and data consistency work that the same team must maintain.

The deciding factor is whether you have concrete problems that service boundaries would solve:

| Reason to extract a service | Evidence to look for |
|---|---|
| Independent scaling | One module drives disproportionate infrastructure costs |
| Failure isolation | One workload repeatedly takes down unrelated functionality |
| Independent releases | Coordinating deployments regularly blocks delivery |
| Security or compliance isolation | A capability needs a distinct access or infrastructure boundary |
| Clear ownership | A stable team can build, deploy, and operate the service |

If your main problems are tangled dependencies, unclear ownership, or slow tests, address those inside the monolith first. Splitting deployment units can turn those problems into network dependencies.

**My recommendation:** keep the modular monolith, enforce module boundaries and data ownership, and measure deployment friction and operational bottlenecks. If one module presents a strong case, extract that one and assess the results before splitting further.

What’s driving the discussion: scaling, reliability, release coordination, or code complexity?
