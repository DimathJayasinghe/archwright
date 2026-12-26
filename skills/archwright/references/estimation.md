# Estimation (napkin math)

When to read this: any time a design needs numbers: users, requests per second, storage, bandwidth, cache
size, fleet size, availability budgets, or cost tier.

## Contents
1. Method
2. Reference values (approximate)
3. Formulas
4. The calculator script
5. Sanity checks and common mistakes

## 1. Method

1. List inputs as assumptions with IDs (A1, A2, ...): users, actions per user per day, read to write
   ratio, record or payload sizes, retention, peak factor, replication factor.
2. Convert to rates and sizes: daily totals, requests per second (average and peak), storage growth,
   bytes served, working-set size.
3. Write the arithmetic out. Round aggressively (a day is about 10^5 seconds for mental math, 86,400 for
   the script).
4. After every number write what it forces ("about 12,000 reads/s at peak, so a cache is required").
5. If the number says the problem is small, say so. "One server and one database are enough" is a
   valid and valuable result.

## 2. Reference values (approximate, hardware dependent)

| Item | Order of magnitude |
| - | - |
| Memory access | about 100 ns |
| SSD random read | about 0.1 ms |
| Same-datacenter round trip | about 0.5 ms |
| Cross-continent round trip | about 100 to 150 ms |
| Spinning disk seek | about 10 ms |
| 1 Gbit/s network | about 125 MB/s |
| Seconds per day | 86,400 (use 10^5 for mental math) |
| Peak to average traffic | 2x to 3x typical; higher for events and launches |

Label these as approximate when used. For vendor limits, throughput, and prices, check the provider's
documentation.

## 3. Formulas

- Requests per second = daily requests / 86,400; peak = average x peak factor.
- Concurrent requests in flight = arrival rate x average time in system (Little's Law).
- Storage = records per day x bytes per record x 365 x years x replication factor.
- Bandwidth out = bytes served per day x 8 / 86,400 (bit/s); peak = average x peak factor.
- Fleet size = ceil(peak load / (capacity per instance x (1 - headroom))) + spare, then round up to
  an even spread across zones.
- Cache average latency = hit rate x cache time + (1 - hit rate) x backend time. Hit rate moves the
  result nonlinearly: from 80% to 95% hits cuts a 20 ms backend to under half the average.
- Availability budget = (100 - target) percent of the period. 99.9% allows about 43 minutes a month;
  99.95% about 22; 99.99% about 4.4. Serial dependencies multiply availabilities.
- ID space: base 62 with 7 characters is about 3.5 x 10^12 values; truncated random or hash codes
  collide after about the square root of the space (birthday bound).
- Quorum: with N replicas, W write acks and R read acks, R + W > N gives overlap.

## 4. The calculator script

If Python runs, use these instead of computing by hand:

```text
python3 scripts/napkin.py avail 99.95
python3 scripts/napkin.py rps --daily 3.3e8 --peak 3
python3 scripts/napkin.py storage --records-per-day 3.3e6 --bytes 500 --years 5 --replication 3
python3 scripts/napkin.py egress --daily-bytes 2e14
python3 scripts/napkin.py servers --peak-rps 12000 --per-server 3000
python3 scripts/napkin.py cache --hit-rate 0.9 --cache-ms 1 --db-ms 20
python3 scripts/napkin.py percent --part 150 --whole 2000
python3 scripts/napkin.py convert --value 86400 --from seconds --to days
python3 scripts/napkin.py growth --start 100 --rate 0.2 --periods 12
python3 scripts/napkin.py chain 99.9 99.9x2
```

Each command prints the formula with the inputs substituted. Paste the lines into the answer. Without
Python, show the same arithmetic by hand, then work each line a second time before using it.

The script rejects non-finite inputs and zero denominators instead of printing a number. Fixed
constants: 86,400 seconds per day, 30-day months, 365-day years. Availability is computed in
percentage points, and the `chain` command only reports a single point of failure when some part has
exactly one copy (a part with `x2` or more is redundant).

For several numbers that must stay tied to their inputs, write a JSON record and run
`python3 scripts/napkin.py check CALCULATIONS.json`. The record holds `requirement`, `assumptions`,
and `records`; each record names `id`, `quantity`, `unit`, `operation`, `inputs`, and the `displayed`
outputs the answer shows. Supported operations are `rps`, `storage`, `egress`, `availability`,
`chain`, `cache`, `servers`, `percent`, `convert`, and `growth`. The command prints the formula and
PASS/FAIL per shown value and exits 1 on a mismatch. Availability tolerances are 0.05 percentage
points, server counts 0.001, and other outputs 5 percent by default unless the record's `tolerance`
says otherwise. Fix the draft or the input assumption on any FAIL; never edit the displayed number to
match the script without checking whether the underlying input was wrong.

## 5. Sanity checks and common mistakes

- Size for peak, not average. An average-sized system fails at the busiest moment.
- Storage never resets; request rate does. Include growth and retention.
- Estimate bytes out as well as requests: media systems hit bandwidth before CPU.
- Check whether the hot set fits in memory before designing a cache cluster or a shard layout.
- A throughput number from a blog is not your system's capacity. Mark per-instance capacity as an
  assumption to load test.
- Do not claim precision: write "about", keep one or two significant figures.
- Recompute any rate or division you show in the answer ("100,000 / 86,400 = 1.16"); the lint script
  checks shown divisions and flags a wrong result or a division by zero.
- Do not invent a unit conversion (for example a "month" of 30 or 31 days) silently; state which
  constant the script uses, 30 days per month and 365 days per year.
- A wrong total is worse than no total: rerun the script rather than reasoning about rounding.
