# Decision block

One block per key decision, in this exact shape. All six fields are required; `Risk` is optional.

```text
D<n>  <Decision title>
    Context   : <the requirement or situation, with IDs (F1, N1)>
    Options   : (a) <option>  (b) <option>  (c) <option, optional>
    Chosen    : (<letter>)
    Because   : <reason that cites a requirement ID, an assumption ID, or a computed number>
    Gave up   : <the real cost: latency, consistency, money, complexity, lock-in>
    Revisit if: <an observable condition that would change the decision -> the new choice>
    Risk      : <optional: failure-mode row or risk ID this decision creates>
```

Rules:
- At least two real options. A decision with one option is not a decision.
- "Best practice", "industry standard", and "scalable" are not reasons.
- "Revisit if" names something that can be measured or observed, never "if needed".
- Number decisions D1, D2, ... in order of importance and cross-reference them from the
  diagram, the failure table, and the code comments.
