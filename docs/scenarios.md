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

A *variant* is the same rows cut into different file sizes:

| Variant | Files per day at 5,023 channels | Meaning |
|---|---|---|
| `day` | 1 | One large file a day holding every packet |
| `base`, `day_pkt` | 172 | The accepted layout: one file per day and packet |
| `hour_pkt` | 4,128 | Hourly flushes, never compacted |
| `10min_pkt` | 24,768 | Ten-minute flushes, never compacted |
| `1min_pkt` | 247,680 | One-minute flushes, never compacted: the small-file problem out of hand |

| Scenario | What it does | Parameters |
|---|---|---|
| `layout.stage` | Server-side copies N days from the source bucket into `lake/base`. Records copy rate | `days` |
| `layout.variant` | Re-cuts N staged days into `chunk_minutes` files (or one file a day with `by_packet = false`). Its duration is the **cost of repartitioning** | `variant`, `chunk_minutes`, `days`, `by_packet` |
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

## Layer 3b: maintenance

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
