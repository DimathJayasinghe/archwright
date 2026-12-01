# Terminal diagrams

When to read this: drawing an architecture diagram, sequence diagram, or table that must render in a plain
terminal, or converting a diagram to an ASCII-only or Mermaid form.

## Contents
1. Rules
2. Character set
3. Box and arrow patterns
4. Sequence pattern
5. ASCII-only fallback
6. Optional Mermaid
7. Alignment checklist

## 1. Rules

- Plain monospace text inside a fenced code block. No color, emoji, or images carry meaning.
- At most 100 columns wide (aim for 80). Keep a diagram under about 25 lines; split rather than shrink.
- One idea per diagram. The main diagram shows containers (deployable units and data stores), not
  classes.
- Label every arrow with what flows. Number the steps and match the numbers in the sequence view.
- Show caches, queues, data stores, and external systems as distinct boxes. Mark trust boundaries with
  a labeled dashed line when security matters.
- Never mix Unicode and ASCII characters in one diagram.

## 2. Character set

```text
 boxes   : ┌ ─ ┐ │ └ ┘      junctions : ┬ ┴ ├ ┤ ┼
 arrows  : ──▶  ◀──  ▼  ▲   dashed    : ╌╌╌▶ (responses or async)
```

## 3. Box and arrow patterns

Boxes of the same column share left and right border columns. Give every box an interior width equal to
its longest label plus two spaces. Compute widths first, then draw.

```text
 ┌──────────────────┐         ┌──────────────┐
 │ API (stateless)  │────────▶│ Cache        │
 └─────────┬────────┘   1 get └──────────────┘
           │ 2 on miss
           ▼
 ┌──────────────────┐
 │ Store, 3 replicas│
 └──────────────────┘
```

Trust boundary example:

```text
 Internet │ public subnet        │ private subnet
 Client ──┼──▶ Load balancer ────┼──▶ API ──▶ Database
          │                      │
```

## 4. Sequence pattern

Participants across the top, a vertical line under each, one arrow per row, solid for requests and
dashed for responses. Put the label inside the arrow.

```text
 Client           API            Store
    │─ GET /x ─────▶│               │
    │               │─── get ──────▶│
    │               │◀╌ row ╌╌╌╌╌╌╌╌│
    │◀╌ 200 ╌╌╌╌╌╌╌╌│               │
```

## 5. ASCII-only fallback

Offer it when the user's terminal garbles Unicode, or when asked. Replace characters consistently:

```text
 ┌ ┐ └ ┘ ┬ ┴ ├ ┤ ┼   becomes   +
 ─                     becomes   -
 │                     becomes   |
 ▶ ◀ ▼ ▲               becomes   > < v ^
 ╌                     becomes   .
```

```text
 +------------------+       +--------------+
 | API (stateless)  |------>| Cache        |
 +------------------+       +--------------+
```

## 6. Optional Mermaid

Offer Mermaid after the text diagram, never instead of it, and never assume a renderer is installed.

```text
 flowchart LR
   client --> lb[Load balancer] --> api[API x3 zones]
   api -->|1 get| cache[(Redis)]
   api -->|2 on miss| kv[(KV store)]
   api -.->|3 click event| stream[[Event stream]]
```

## 7. Alignment checklist

1. Count every box row's characters: all rows of one box must have equal length.
2. The right border character sits in the same column on every row of the box.
3. Arrow rows keep the borders of both boxes they touch.
4. Labels do not overlap borders; leave one space on each side.
5. If a shell is available, run `python3 scripts/lint_output.py <answer-file>`; it reports misaligned boxes
   and over-wide lines.
