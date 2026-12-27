# Service selection: scoring fit honestly

When to read this: choosing a hosting platform, database, cache, queue, storage, identity provider, email
or other managed service for a design; the user asks "which service is best" or "how suitable is X"; or a
production plan needs a justified service per role.

## Contents
1. The method in one paragraph
2. Must-pass gates
3. Scored criteria
4. The suitability table
5. Fit ratings and where a choice stops fitting
6. Common traps
7. Example
8. Unknowns, constraints, and contradictions

## 1. The method in one paragraph

For each role in the design (compute, relational data, cache, object storage, queue, email, identity,
CDN, monitoring), list at least two real candidates, including one simpler or self-run option. Drop any
candidate that fails a must-pass gate. Score the rest on the criteria below, weighted by what this
system needs, show the table, pick the best total, and state in one line where the pick stops fitting.
Never rank from popularity or habit.

## 2. Must-pass gates

A candidate that fails any gate is out, whatever its score:
- Available in the required region, with the required data residency.
- Meets a hard requirement: consistency guarantee, transaction support, protocol, maximum message or
  file size, retention, or compliance attestation the user needs (verify against provider docs).
- Fits the team: someone can run it at the needed level without new hires the budget does not allow.
- Has an exit path: data can be exported in a standard format.

## 3. Scored criteria

Score each from 1 (poor) to 5 (excellent) for this system, not in general. Choose weights that sum to 10
and state them; a typical weighting is shown.

| Criterion | What it measures | Typical weight |
| - | - | - |
| Workload fit | Access pattern, latency, throughput, and consistency match the numbers in section 2 of the answer | 3 |
| Operational burden | Patching, scaling, backups, upgrades, and on-call the team must do | 2 |
| Reliability | Multi-zone options, failover behavior, durability, stated SLA (verify) | 2 |
| Cost at stated scale | Estimated monthly cost at the expected and at 10x load (calculator, verify) | 1.5 |
| Lock-in and portability | Proprietary APIs, migration effort, standard protocols | 0.5 |
| Team familiarity | Existing skills and tooling | 1 |

## 4. The suitability table

Write it in a code fence, at most 100 columns. Weighted total = sum of score x weight, out of 50.
Never add the totals in your head. If Python runs, write one line per candidate
(`name: fit ops rel cost lock team`) and run `python3 scripts/score.py --role <role>`; paste its table.

Without Python, copy this form and fill the `Sum` column on every row: the six products (score x
weight) first, then their total. A total with no sum beside it has not been checked. Check that the
weights add to 10 and order the rows by total.

```text
Role: relational database   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate             Fit Ops Rel Cost Lock Team  Sum                           Total
Managed PostgreSQL      5   4   4    3    4    4  15 + 8 + 8 + 4.5 + 2 + 4       41.5  chosen
Self-run PostgreSQL     5   1   3    4    5    3  15 + 2 + 6 + 6 + 2.5 + 3       34.5
```

Weights are six positive numbers that sum to 10; the script rejects negative, zero, non-numeric, or
non-summing weights, and rejects scores outside 1 to 5, missing scores, duplicate candidate names, and
empty names instead of guessing. Run with `--normalize` when the stated weights do not sum to 10: it
scales them, puts the rounding residual on the last weight so the sum stays exactly 10, and prints the
normalized weights. Copy those normalized weights into the answer's weights line so the reader and
the verifier use the same numbers.

```bash
python3 scripts/score.py --role "relational database" candidates.txt
python3 scripts/score.py --role "relational database" --weights 3,2,2,1.5,0.5,1 --normalize \
  candidates.txt
python3 scripts/score.py --verify ANSWER.md
```

`score.py` prints the table sorted by computed total with ties broken by candidate name, shows the
top row's full formula, and rounds display totals half-up to one decimal with exact decimal
arithmetic. `--json` emits a traceable record (inputs, weights, formula, computed total, rank) for an
evaluation archive. `--verify ANSWER.md` recomputes every recognized score row, checks that any
ranked table is in descending computed order, and checks that a row marked "chosen" is actually the
highest total in its role; it exits 1 on any mismatch.

## 5. Fit ratings and where a choice stops fitting

Translate the total into words the user can act on:
- 40 to 50: strong fit. Use it.
- 30 to 39: acceptable with named compromises.
- Below 30: poor fit; choose another option or change a requirement.

When the text compares candidates in words ("close second", "well behind"), state the gap as the
computed difference, for example "3 points behind (44.5 against 41.5)"; never describe a gap you
have not subtracted.

For the chosen service, always add "Stops fitting when": an observable limit tied to the numbers, for
example "writes exceed what one primary sustains in the load test", "file sizes exceed the provider's
request limit", "egress cost passes the compute cost". That line becomes the decision's "Revisit if".

## 6. Common traps

- Scoring a service on its best-case marketing instead of this workload.
- Mixing a serverless compute layer with a database that limits connections, without a pooler.
- Ignoring egress and cross-zone transfer, which often outgrow compute.
- Choosing a different vendor per role for small gains; each adds an account, a bill, and a failure mode.
- Treating free tiers as production tiers (sleep, quotas, no SLA).
- Picking a global or multi-region service when the requirement is one region.
- Trusting an SLA number from memory. Mark it "verify".

## 7. Example

A nightly image-resize batch: 200,000 files a night, must finish in 4 hours, team of two. Scores
come from this workload; a different system gets different scores. Never reuse these numbers.
This is what `score.py` prints. Without Python, use the form in section 4, which shows every sum.

```text
Role: compute (nightly batch)   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate                   Fit  Ops  Rel Cost Lock Team   Total  Rating
Serverless containers         5    4    4    4    3    4    42.5  strong fit
Functions + managed queue     4    5    4    5    3    3    42.0  strong fit
VMs in a scaling group        4    2    3    4    5    3    33.5  acceptable
Top: Serverless containers = 5x3 + 4x2 + 4x2 + 4x1.5 + 3x0.5 + 4x1 = 42.5
Stops fitting when: a single file takes longer than the platform's request or job time limit
```

The top two are within one point: say so, and let the tie-breaker be the criterion this system
cares most about (here, finishing inside the window, which favors no per-invocation time limit).

## 8. Unknowns, constraints, and contradictions

- When a requirement or candidate score is unknown, label it as an assumption and use the stated
  score for the assumption; do not leave a blank cell that makes the total unrecomputable. If a
  candidate fails a must-pass gate, remove it and say which gate failed rather than lowering its
  score to make it lose.
- When the user's stated weights do not sum to 10, normalize them once with `--normalize`, show the
  normalized values, and keep the same normalized weights for every candidate in the table.
- When two constraints conflict (for example high availability with no new infrastructure), do not
  drop either from the table or invent a service that meets both. State which one the chosen option
  trades away, show the computed cost of the conflict, and give the trigger or decision the user
  must make.
- Do not change the default weights silently to make a preferred candidate win; state weights on
  the line above the table and let `score.py --verify` reproduce them.
