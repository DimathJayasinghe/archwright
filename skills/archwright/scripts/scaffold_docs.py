#!/usr/bin/env python3
"""Create the architecture docs skeleton described in references/design-docs.md.

Usage:
    python3 scaffold_docs.py [--dir docs/architecture] [--set design|production|all]
                             [--feature NAME ...] [--adr TITLE ...] [--date YYYY-MM-DD]

Writes only files that do not exist yet and prints one line per file ("created" or "kept").
Fill the headings with the design afterward. Standard library only.
"""
from __future__ import annotations

import argparse
import datetime
import os
import re
import sys

README = """# {title}

Date: {date}. Status: draft.

## Summary
<three lines: what, shape, the decisions that matter most>

Follows: <standards and named patterns used>

## Requirements and assumptions
<F, N, A items with measurable targets>

## Napkin math
<inputs and arithmetic>

## Architecture
See `diagrams.md` (context and container views) and the communication map below.

## Communication map
<one row per edge: style, protocol, timeout, retry, idempotency, on failure>

## Decisions
See `adr/`.

## Failure modes, single points of failure, edge cases
See `edge-cases.md` and the tables here.

## Security
<threats and controls>

## Deployment and data protection
<hosting, services, zones, data protection table>

## Operations
<SLOs, alerts, rollout, runbooks in `runbooks.md`>

## Evolution
<what changes at 10x, revisit triggers, open questions>
"""

DIAGRAMS = """# Diagrams

Each view: text form first, Mermaid form second, same labels and step numbers.

## Context
```text
<people and external systems around the system>
```

## Container
```text
<deployable parts and stores, numbered labeled arrows>
```

## Sequence: <main action>
```text
<participants across the top, one message per row>
```

## State: <object with a lifecycle>
```text
<state --event [guard]--> state>
```

## Deployment
```text
<regions, zones, network boundaries, managed services>
```
"""

PRODUCTION = """# Production plan

Date: {date}. Status: draft.

Follows: <standards and named patterns used>

1. Production requirements
2. Hosting model and how it runs this app
3. Service selection (scored, with "stops fitting when")
4. Production architecture (deployment view in `diagrams.md`)
5. Failure: single point of failure table, failure table, edge cases (`edge-cases.md`)
6. Data protection: backup method, copies and places, RPO, RTO, tested
7. Readiness gates
8. Go-live plan, cutover, rollback
9. Operations and first weeks
10. Decisions (`adr/`)
"""

EDGE_CASES = """# Edge cases

```text
#   Edge case                                   Handling                          Test
E1  <specific case>                             <how the design handles it>        <test>
```
"""

RUNBOOKS = """# Runbooks

## <failure name>
- Symptom and alert:
- Confirm:
- First safe action:
- Roll back:
- Escalate to:
"""

ADR = """# {number}. {title}

Date: {date}. Status: proposed.

## Context
<requirement or situation, with IDs>

## Options considered
- (a) <option>
- (b) <option>

## Decision
<chosen option>, because <requirement ID or computed number>.

## Consequences
<what we gave up>

## Revisit when
<observable condition and the new choice>
"""

FEATURE = """# Feature: {title}

Date: {date}. Status: draft.

## Feature sheet
```text
Actors     :
Rules      :
Data       :
States     :
Endpoints  :
Events     :
Jobs       :
Edge cases :
Tests      :
```

## State diagram
```text
```

## Sequence diagrams
```text
```

## Endpoint cards
```text
METHOD /path                                                    feature, decision
Auth       :
Input      :
Limits     :
Steps      : 1
Response   :
Side effects:
Errors     :
Retry safe :
Budget     :
Observe    :
```

## Job and handler cards
```text
```
"""


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    if not s:
        raise ValueError(f"cannot make a file name from {text!r}")
    return s


def plan_files(root: str, which: str, features: list[str], adrs: list[str], date: str,
               existing_adrs: int = 0) -> dict[str, str]:
    files: dict[str, str] = {}
    if which in ("design", "all"):
        files[os.path.join(root, "README.md")] = README.format(title="Architecture", date=date)
        files[os.path.join(root, "diagrams.md")] = DIAGRAMS
    if which in ("production", "all"):
        files[os.path.join(root, "production-plan.md")] = PRODUCTION.format(date=date)
        files[os.path.join(root, "edge-cases.md")] = EDGE_CASES
        files[os.path.join(root, "runbooks.md")] = RUNBOOKS
        files.setdefault(os.path.join(root, "diagrams.md"), DIAGRAMS)
    for name in features:
        files[os.path.join(root, "features", slug(name) + ".md")] = FEATURE.format(title=name, date=date)
    for offset, title in enumerate(adrs, start=1):
        number = f"{existing_adrs + offset:04d}"
        path = os.path.join(root, "adr", f"{number}-{slug(title)}.md")
        files[path] = ADR.format(number=number, title=title, date=date)
    return files


def count_adrs(root: str) -> int:
    folder = os.path.join(root, "adr")
    if not os.path.isdir(folder):
        return 0
    numbers = [int(m.group(1)) for f in os.listdir(folder) if (m := re.match(r"(\d{4})-", f))]
    return max(numbers, default=0)


def write_files(files: dict[str, str]) -> list[str]:
    report = []
    for path, content in files.items():
        if os.path.exists(path):
            report.append(f"kept     {path}")
            continue
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)
        report.append(f"created  {path}")
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Create the architecture docs skeleton.")
    parser.add_argument("--dir", default=os.path.join("docs", "architecture"))
    parser.add_argument("--set", dest="which", choices=["design", "production", "all", "none"], default="design")
    parser.add_argument("--feature", action="append", default=[], help="feature name; repeatable")
    parser.add_argument("--adr", action="append", default=[], help="decision title; repeatable")
    parser.add_argument("--date", default=datetime.date.today().isoformat())
    args = parser.parse_args(argv)
    try:
        datetime.date.fromisoformat(args.date)
        files = plan_files(args.dir, args.which, args.feature, args.adr, args.date, count_adrs(args.dir))
        if not files:
            raise ValueError("nothing to create; choose --set or add --feature or --adr")
        report = write_files(files)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print("\n".join(report))
    return 0


if __name__ == "__main__":
    # Windows pipes default to a legacy code page before Python 3.15.
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
