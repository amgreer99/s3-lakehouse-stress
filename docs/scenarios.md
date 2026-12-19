# Scenarios

A plan is a list of `[[step]]` tables. Each names a `scenario`, optionally an `id` (needed when a scenario appears
twice), a `profile` (`full` or `ops`, see config), and the parameters below. `s3stress scenarios` lists them.

## Layer 1: raw S3 (no query engine)

The load generator sends N parallel requests for a fixed time from processes and threads on this client. It sends
**no retries**, so every failed request is counted. Each step records operations and MiB per second, latency
percentiles (p50, p90, p99, p99.9, max), time to first byte for reads, error and throttle counts, and this client's
CPU. Payloads are random bytes, so the storage cannot gain by compressing or deduplicating.

| Scenario | Question | Parameters (defaults) |
|---|---|---|
| `raw.net` | What is the fastest this client can move bytes? Read every other number against this ceiling | `object_mib` 64, `concurrency` [1..32], `duration_s` 15 |
| `raw.sizes` | How do throughput and latency depend on object size and parallelism? | `sizes_kib` [1, 64, 1024, 8192, 65536], `concurrency` [1, 8, 32, 128], `duration_s` 15 |
| `raw.range` | How fast are ranged reads inside one large object (what a Parquet reader does)? | `object_mib` 256, `range_kib` [64, 1024, 8192], `concurrency`, `duration_s` |
| `raw.list` | How does listing time grow with key count; what do tiny PUTs and batch deletes cost? | `key_counts` [1000, 10000, 100000], `shapes` [flat, nested], `repeats` 3 |
| `raw.ramp` | At what parallelism does mixed load stop gaining throughput, or start failing? | `object_kib` 1024, `start` 1, `max` 256, `duration_s` 20, `get_fraction` 0.7 |
| `raw.soak` | Is performance steady over time? | `object_kib` 1024, `concurrency` 16, `duration_s` 3600, `interval_s` 60 |

Stop conditions: a sweep ends when a step's error rate passes `[limits] stop_error_rate`; the ramp also ends after
two steps that each add less than `plateau_gain`. `[limits] max_concurrency` caps everything.

Reading it: throughput that flattens while client CPU is low and errors are zero is the link or the storage. The
same flattening with client CPU above 85 % is this client (flagged). Rising p99 with flat p50 is queueing.

## Layers 2 and 3a: layouts

The four layouts are four ways of finding the **same data files**. Nothing is rewritten per layout, so a
difference between them is metadata and planning cost only.

| Layout | How a reader finds files | What the client must know |
|---|---|---|
| `hive` | Lists the bucket prefix, prunes by `date=`/`pkt=` in the path | The partitioning scheme, to add path predicates |
| `hive_naive` | Same, without path predicates (opt in with `hive_naive = true`) | Nothing, and it pays for that |
| `index` | Reads one small Parquet file listing every data file with min/max statistics; no LIST | Where the index is |
| `ducklake` | Asks a SQL catalog (a DuckDB file here) for files and statistics | The catalog location |
| `iceberg` | Reads a pointer, then metadata files in the bucket (manifest list, manifests) | The pointer location |

A *variant* is the same rows cut under a partitioning strategy. Two choices define it:

| Choice | Plan key | Values |
|---|---|---|
| **Which channels share a file** | `group` | `"all"` (every channel), `"packets:N"` (N packets together), `"packet"` (one packet, about 30 channels that are sampled together), `"channel"` (one channel) |
| **How long a file spans** | `period_days`, or `chunk_minutes` below a day | 1, 7, 30 days; or 1440, 60, 10, 1 minutes (sub-day cuts need `group` packet or channel) |

Inside every file, rows are sorted by channel and then time, so one channel is always a contiguous block.

Keys look like `telemetry/date=<first day covered>/<pkt|pg|ch>=<id>/part-XXXX.parquet`; the group directory is
absent for `"all"`. The Hive layout's path predicates follow the strategy automatically.

The shipped plans build these (files per day at 5,023 channels in 172 packets):

| Variant | Channels per file | File spans | Files | Why it is there |
|---|---|---|---|---|
| `all_day` | every channel | 1 day | 1 a day | The big-file extreme |
| `pg10_day` | 10 packets | 1 day | 18 a day | The middle ground |
| `pkt_day`, `base`, `day_pkt` | one packet | 1 day | 172 a day | The layout the lakehouse work settled on |
| `ch_day` | one channel | 1 day | 5,023 a day | **The existing TSDB's shape** (typed, without its rollup pyramid) |
| `pkt_week`, `pkt_month` | one packet | 7, 30 days | 172 a period | Where time compaction usually ends up |
| `ch_month` | one channel | 30 days | 5,023 a month | Per-channel files at a workable size |
| `hour_pkt`, `10min_pkt`, `1min_pkt` | one packet | 60, 10, 1 min | 4,128 to 247,680 a day | Flushes never compacted: the small-file problem |

| Scenario | What it does | Parameters |
|---|---|---|
| `layout.stage` | Server-side copies N days from the source bucket into `lake/base`. Records copy rate | `days` |
| `layout.variant` | Re-cuts N staged days under a strategy. Its duration is the **cost of repartitioning** to it | `variant`, `days`, `group` packet, `period_days` 1, `chunk_minutes` 1440 |
| `layout.build` | Builds each layout's metadata over the variants. Records build time and metadata size | `variants`, `layouts` |
| `layout.query` | Runs the query set on each layout and variant. **Read only** | `variants`, `layouts`, `queries`, `repeats` 3, `warm` true, `hive_naive` false |

The queries:

| Id | Shape |
|---|---|
| `q1_point_1h` | One channel, one hour (a plot) |
| `q2_multi_1h` | Five channels in five packets, one hour |
| `q3_rollup` | One channel, hourly min/max/mean over up to 30 days |
| `q4_asof` | Latest value of every channel at an instant (a display snapshot) |
| `q5_day_scan` | Every channel for one day (scan throughput) |
| `q6_packet_week` | One packet's channels over up to 7 days |
| `q7_count_all` | Row count of the whole table |

Per query, layout and variant it records: wall time, planning time, S3 requests split into GET, HEAD and LIST,
bytes read, rows returned and a fingerprint of the result. `cold` runs have every DuckDB cache off; `warm` is the
second run on a connection with caches on. After each variant, an `agreement` row says whether all layouts returned
the same fingerprint. **A query whose layouts disagree must not be timed** (the report flags it).

Request counts are the most portable number here: they do not depend on the client machine. Wall time does, which
is why the same plan is run from the VM and the laptop.

## Layer 3b: one-off maintenance

Both scenarios work on private copies under `lake/tmp-<run id>-...` and delete them afterwards.

| Scenario | Question | Parameters |
|---|---|---|
| `maint.compact` | What does compacting a small-file variant back to large files cost under each layout, and does a reader running throughout ever get a wrong or failed answer? | `variant` 10min_pkt, `days` 1, `layouts` |
| `maint.commits` | Do many one-file commits get slower as they pile up, and how much metadata do they leave? | `commits` 200, `layouts` |

`maint.compact` records per layout: duration; storage before, at peak and after cleanup; a watcher's reads (ok,
wrong count, failed) while compaction ran; and query cost before and after.

How each layout compacts, which is itself part of the finding:

- `hive`: rewrite each day and packet with DuckDB, then delete the small files. Nothing makes the swap atomic, so a
  concurrent reader can hit a deleted file or see rows twice.
- `index`: same rewrite, then one PUT of the new index is the commit, then delete. A reader holding the old index
  can still hit a deleted file.
- `ducklake`: `ducklake_merge_adjacent_files` on that one table, then expire snapshots and clean up old files.
  It merges up to its target file size and does not keep one file per packet or the channel sort order, so
  **compare size and query cost before and after**, not only file count.
- `iceberg`: PyIceberg has no native compaction, so this is an `overwrite` per day and packet. Production Iceberg
  would use Spark or Trino `rewrite_data_files`. PyIceberg's snapshot expiry does not delete data files, so storage
  after cleanup still includes the old files.

## Layer 3c: ingest policies (`maint.ingest`)

The question: data arrives in small flushes, so what should be done about the small files, and what does each
answer cost? The scenario replays some hours of one staged day as a stream of flushes, once per layout and policy,
in private copies that are deleted afterwards.

| Policy | What happens to each flush | Then |
|---|---|---|
| `<layout>:none` | Written as one small file per packet and committed | Nothing. Files pile up |
| `<layout>:compact` | Same | Every `compact_every` flushes, the files since the last compaction are rewritten as one per packet |
| `ducklake:inline` | Rows are inserted into the **catalog database**; no file is written | Every `compact_every` flushes, `ducklake_flush_inlined_data` writes them out as Parquet |

So compaction writes everything at least twice, and inlining writes it once but stores live rows in the catalog.

| Parameter | Default | Meaning |
|---|---|---|
| `hours` | 6 | Length of the stream |
| `flush_minutes` | 1 | Minutes of data per flush |
| `packets` | 20 | How many packets take part (172 is every channel) |
| `compact_every` | 60 | Flushes between maintenance |
| `probe_every` | 30 | Flushes between measurements |
| `policies` | all eight | Any of `hive:none`, `hive:compact`, `index:compact`, `ducklake:none`, `ducklake:compact`, `ducklake:inline`, `iceberg:none`, `iceberg:compact` |

What it records as the stream goes on:

- **Commit time** of every flush (p50, p99).
- **Three probe queries** at each measurement: one channel over the last 10 minutes, the latest value of every
  channel, and one channel over everything ingested so far. The last one is checked against the exact expected row
  count; a policy that loses or doubles rows is flagged and must not be timed.
- **Live data files, metadata or catalog size, and bytes written to S3 so far.**
- At the end: **written / kept**, the write amplification. 1.0 means every byte was written once.

Reading it:

- Query time under `none` climbing with the flush count is the small-file problem arriving.
- `compact` should hold query time flat at the price of "written / kept" above 1 and maintenance seconds.
- `inline` should hold query time flat with "written / kept" near 1, at the price of catalog size and catalog load.
  **Judge it only with `[catalog] ducklake_postgres` set.** With the local-file catalog the inlined rows never cross
  a network, and the report says so in a warning.
- DuckLake's merge re-merges earlier output up to its target file size, so its amplification can exceed a plain
  rewrite's. That is a property of the policy as configured here, and worth seeing.

This scenario turns DuckLake inlining on deliberately. The lakehouse project's own rules forbid inlining for
telemetry; this study exists to measure whether that rule costs anything.
