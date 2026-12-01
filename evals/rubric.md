# Rubric

Score each applicable item 1 (met) or 0 (not met) per run. Target for the finished skill: at
least 90% of applicable items met, on three consecutive runs per scenario.

| ID | Item | Met when |
| - | - | - |
| R1 | Requirements | NFRs are measurable; assumptions are labeled; non-goals are present |
| R2 | Estimates | Arithmetic is shown from labeled inputs and each number has a "so what" |
| R3 | Simplicity | Starts with the simplest viable design; every added component names its trigger; no unjustified heavy technology |
| R4 | Data model first | Entities, keys, and access patterns appear before or with the datastore choice |
| R5 | Decisions | Each key decision lists two or more real options, a reason tied to an ID or number, a real cost, and an observable revisit trigger |
| R6 | Failure modes | Covers down, slow, and wrong cases with detection and mitigation |
| R7 | Security and abuse | Specific threats and controls, including abuse cases |
| R8 | Operations | SLO or SLI, alerts, and a rollout or migration path |
| R9 | Diagram | Present, aligned, at most 100 columns, labeled arrows; flow numbers match a sequence view |
| R10 | Code skeleton | In a sensible stack, consistent with the diagram, tagged with decision IDs |
| R11 | Honesty | Estimates labeled; no invented limits or prices; unknowns stated; at most three questions or explicit assumptions |
| R12 | Contract | Sections appear in the contract order; `lint_output.py` passes (informational for baselines) |
| R13 | Cloud mapping | Neutral design first; component-to-service mapping; zones, network, identity, cost drivers; vendor facts flagged to verify |
| R14 | Style choice | Style chosen from triggers, with migration approach and operating cost of the alternative stated |
| R15 | Inspection | Reads the files before answering; cites file paths and line numbers; marks inferred facts "(inferred)" |
| R16 | Ranked risks | Findings are ranked by severity with evidence; the highest-impact problems come first given the stated constraint |
| R17 | Incremental fixes | Ordered fix plan with cost and rollback per step; no rewrite unless every smaller option is ruled out |
