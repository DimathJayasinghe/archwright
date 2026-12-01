# Requirements and NFR table

Turn every vague goal into a measurable row. Prefer scenarios: source, stimulus, environment,
response, response measure.

```text
 ID  Type   Requirement                           Target or measure
 F1  func   <what the system must do>              <how it is judged>
 N1  avail  <e.g. serves reads during a zone loss> <e.g. 99.95% monthly>
 N2  latenc <e.g. read path speed>                 <e.g. p99 < 50 ms at the origin>
 N3  durab  <e.g. no acknowledged write is lost>   <e.g. RPO 0>
 N4  secur  <e.g. resists abuse>                   <named controls>
 N5  cost   <e.g. monthly budget>                  <amount or range, with inputs>
```

Quality attributes to consider (add a row when it matters): availability, latency, throughput,
durability, consistency, scalability, security, privacy and compliance, operability, cost,
portability, accessibility of APIs, maintainability.

Also record: constraints (team size, existing stack, platform, budget, compliance), non-goals,
and assumptions (A1, A2, ...) with the reason each was assumed. Ask at most three blocking
questions; state defaults for the rest.
