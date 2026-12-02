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
7. Open-box style (when you cannot run the helper)
8. Alignment checklist

## 1. Rules

- Plain monospace text inside a fenced code block. No color, emoji, or images carry meaning.
- At most 100 columns wide (aim for 80). Keep a diagram under about 25 lines; split rather than shrink.
- One idea per diagram. The main diagram shows containers (deployable units and data stores), not
  classes.
- Label every arrow with what flows. Number the steps and match the numbers in the sequence view.
- Show caches, queues, data stores, and external systems as distinct boxes. Mark trust boundaries with
  a labeled dashed line when security matters.
- Never mix Unicode and ASCII characters in one diagram.
- Stack boxes vertically with one box per row. Put at most three boxes side by side; drawing a row
  of four or more is the most common cause of crooked borders. Use a labeled list under the box
  instead of a wide row of services.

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

## 7. Open-box style (when you cannot run the helper)

Counting characters by hand is where crooked right borders come from. When no shell is available, draw
each box open on the right: a top line, a left bar, a bottom line. There is no right border to
misalign, and the text stays readable. Only the arrow column needs to line up with the box above it.

```text
┌ API gateway ──────────
│ auth, rate limits
└──────┬────────────────
       │ 1 HTTPS (sync)
       ▼
┌ Order service ────────
│ seat hold, purchase
└──────┬────────────────
       │ 2 SQL transaction (sync)
       ▼
┌ Order database ───────
│ seats, holds, orders, outbox
└───────────────────────
```

Use closed boxes only when you can generate them with the helper or when every label is short and you
have re-counted each row.

## 8. Alignment checklist

If a shell is available, let the helper draw the boxes. Each input line is a box
(`Title | detail | detail`), a row of boxes side by side (`Cache | hot keys || DB | primary`), or an
arrow (`-> label`). An arrow above a row fans out to every box in it; an arrow below a row merges them.
Boxes share one width, so borders cannot drift. An arrow cannot join two rows; put a box between them.

```text
Client | browser
-> 1 HTTPS
API | stateless x3
-> 2 read and write
Cache | hot keys || Database | primary + replica || Queue | jobs
-> 3 events
Worker | async jobs
```

Save that as `spec.txt` and run `python3 scripts/diagram.py stack spec.txt` (add `--ascii` when asked).
Use it for the main container diagram. Without a shell, follow the procedure below.

Build every box with this procedure instead of typing it freehand:

1. Choose the label lines. Width W = the longest label line + 2.
2. Pad every label line with trailing spaces to exactly W characters.
3. Top border = corner + W horizontal characters + corner. Content rows = vertical bar + padded line
   + vertical bar. Bottom border mirrors the top.
4. For a side-by-side row, build each box this way, then join the rows line by line with a fixed gap
   of spaces. Every joined row must have the same length.
5. Re-count the finished rows. If any row is a different length, fix it before sending.

Then check:


1. Count every box row's characters: all rows of one box must have equal length.
2. The right border character sits in the same column on every row of the box.
3. Arrow rows keep the borders of both boxes they touch.
4. Labels do not overlap borders; leave one space on each side.
5. If a shell is available, run `python3 scripts/lint_output.py <answer-file>`; it reports misaligned boxes
   and over-wide lines.
