# Design documents as files

When to read this: the user asks for the design as files ("write it up", "create docs", "add an ADR",
"generate diagrams"), or the work happens inside a repository the user wants documented, and you can
write files. If you cannot write files, print each file's content in the answer under its path.

## Contents
1. Which files to write
2. Layout
3. What each file contains
4. Rules for every file

## 1. Which files to write

Write only the files the request needs. Match the request to a set:

| Request | Files |
| - | - |
| "Document this design" | `README.md`, `diagrams.md`, one ADR per key decision |
| "Plan production" or "go-live plan" | `production-plan.md`, `edge-cases.md`, `runbooks.md`, plus `diagrams.md` with the deployment view and rollout timeline |
| "Generate diagrams" or a named diagram type | `diagrams.md` with the requested views (see `diagram-types.md`) |
| "Record this decision" | One ADR file |
| "Design this feature" or an endpoint | `features/<feature>.md` |
| A review of an existing system | `review.md` with the as-is diagram, risk table, and ordered fixes |

If Python runs, create the skeleton with `python3 scripts/scaffold_docs.py --set design`
(or `--set production`, `--feature "<name>"`, `--adr "<title>"`, `--dir <folder>`); it never
overwrites a file and continues ADR numbering. Without Python, create the files yourself from the
layout below: never overwrite an existing file, and continue the ADR numbering. Then fill every
placeholder.

If the repository already has a docs folder or an ADR folder, write there and follow its numbering and
format. Otherwise use the layout below. Tell the user which files you wrote, with paths.

## 2. Layout

```text
docs/architecture/
  README.md              overview: summary, requirements, numbers, container diagram, index
  diagrams.md            context, container, sequence, activity, state, ER, deployment views
  production-plan.md     hosting, service selection, readiness gates, go-live, cutover, operations
  edge-cases.md          the E1..En table and the full list
  runbooks.md            one section per top failure row: symptom, check, action, escalate
  features/<feature>.md  feature sheet, state and sequence diagrams, endpoint and job cards
  adr/
    0001-<short-title>.md
    0002-<short-title>.md
```

## 3. What each file contains

- `README.md`: the twelve sections of the answer, or a summary of each with links to the other files.
  Starts with the date, status (draft, accepted), and the assumptions list.
- `diagrams.md`: one heading per view. Each view has the text diagram in a `text` fence and, below it,
  the same view in a `mermaid` fence so code hosts render it. Labels and step numbers match.
- ADR files: one decision each, in this order: title with number, date, status (proposed, accepted,
  superseded by NNNN), context, options considered, decision, consequences (what we gave up), revisit
  when. The content is the six-field decision block written out as prose and lists. Never rewrite an
  accepted ADR; add a new one that supersedes it.
- `production-plan.md`: the output shape in section 9 of `production-planning.md`.
- `edge-cases.md`: the table format in `edge-cases.md`, top ten first, then the rest.
- `runbooks.md`: for each high-impact failure row: how it shows up (alert and symptom), how to confirm,
  the safe first action, how to roll back, who to call. Short and command-oriented.

## 4. Rules for every file

- Plain markdown that reads well as raw text; diagrams in code fences at most 100 columns.
- IDs (F1, N1, A1, D1, E1) are the same across all files so they can refer to each other.
- Every number keeps its arithmetic; every price, limit, and SLA says "verify against provider docs".
- Do not overwrite existing files without saying so; when a file exists, update the part that changed.
- Keep the terminal answer too: the files hold the detail, the answer holds the summary and the paths.
