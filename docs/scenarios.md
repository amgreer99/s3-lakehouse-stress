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
| `hive_direct` | No catalog and no walk of the tree: the client computes the directories from the key scheme (dates x channel, packet or group) and lists only those. On by default; `hive_direct = false` turns it off. Skips queries with no time range | The key scheme, the dates that exist, and which packet or group a channel belongs to |
| `scheme` | **Fixed scheme, exact keys.** No catalog, no index, no LIST. Per-query numbers are the best case: they assume the reader already holds the fixed facts in the last column. Loading them is timed once per connection in the `open` record (`scheme_setup_s`, `scheme_setup_requests`). Readers and writers share the naming rule, so the reader computes every object key from the query's channels and time range (`lake.scheme_keys`). Nothing is built for it. Skips queries with no time range | The naming rule, how the variant is cut, the dates that hold data, the ids that exist, and each channel's packet |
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
| `layout.query` | Runs the query set on each layout and variant. **Read only** | `variants`, `layouts`, `queries`, `repeats` 3, `warm` true, `hive_naive` false, `hive_direct` true |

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

A further policy outside the default set, `ducklake:inline_part`, is `inline` with the table partitioned by packet,
so the flush writes one file per packet. Use it to see whether mixed-packet files are what slows queries after a
DuckLake merge or flush.

## Sizing: resources, workers and catalog growth

**Every step of every plan** is sampled once a second while it runs. The runner writes a `step_resources` row
(CPU seconds and cores kept busy by the harness and its child processes, peak memory, host-wide CPU, network and
disk bytes, Postgres CPU and memory when Postgres is on the same machine) and the `resource_sample` time series.
**Every query** also records its own CPU seconds, cores busy, DuckDB peak buffer memory and spill size. Wall time
far above CPU time means the query waited on storage; the two close together means it was limited by cores.

### `layout.workers` (read only)

N query workers at once, each a separate process with its own DuckDB connection, all started together, each
running the query set cold `rounds` times.

| Parameter | Meaning |
|---|---|
| `variants`, `layouts` | what to query |
| `workers` | list of levels, default `[1, 2, 4, 8]` |
| `threads` | list of total DuckDB thread budgets, default the profile's threads. Each level shares the budget between its workers, so `workers = [1]` with `threads = [1, 2, 4, 8]` shows how one query scales with cores |
| `rounds` | times each worker runs the query set (default 3) |
| `queries` | query ids (default: the five selective ones; add `q5_day_scan` for scans) |

Per level it records queries per second, latency percentiles, CPU seconds per query, cores kept busy, the peak
memory of all workers together, network rate, and Postgres CPU per query. Every worker's answers must match
(`agree`). Reading it: throughput that stops rising while cores are idle is the storage or the catalog; throughput
that stops rising with cores full is the host.

### `layout.growth`

Builds each layout's metadata over a variant's files one day at a time (`step_days`, default 1; one commit per
step) and records the metadata size after every step: the index file, the DuckLake catalog (file size, or the
Postgres schema's tables and indexes, with row counts of its file and statistics tables), and every Iceberg
metadata object. It writes only private metadata under `lake/tmp-<run id>-growth-...`, deleted afterwards; data
files and the built layouts are untouched. The report charts size against days per strategy and extends the
measured daily growth to a year, labelled [arithmetic].

## The fixed scheme in the ingest test

`scheme:compact` is the no-catalog design with writers and readers built around one naming rule:

- a flush writes `.../pkt=P/part-<flush number>.parquet`; compaction writes `.../pkt=P/compacted-<window end>.parquet`;
- one small object, `_compacted.json`, says how many flushes have been compacted. Writing it is the commit;
- a reader GETs the marker, then computes the exact keys: compacted files up to the marker, flush files after it;
- replaced flush files are deleted one compaction cycle later, so a reader that fetched the old marker still finds
  them. They show as "left over" in the report, which is the price of that safety.

It issues no LIST at any point. Compare it with `hive:compact` (same files, found by listing, deleted at once) and
with the catalogs.

## How the ingest numbers are counted

- **Live** files and bytes are what the table's current state names (the harness's own list for Hive, index and
  scheme; the catalog's file table for DuckLake; the current snapshot for Iceberg). **Left over** is everything else
  still in the bucket.
- **Written / live** counts data-file bytes. **With metadata** adds what each layout had to write besides data
  (`metadata_bytes_written`): every rewrite of `_index.parquet` for the index, every marker PUT for the fixed
  scheme, every metadata, manifest and pointer object for Iceberg, nothing for Hive, and for DuckLake what its
  catalog wrote: Postgres WAL across the policy, or the catalog file's peak size without Postgres. The DuckLake
  figure is not like-for-like with the others: WAL is the whole server's and includes full-page images
  (limitation 21).
- With a Postgres catalog, inline policies record `inline_state` rows before and after each flush of inlined rows,
  after expire and cleanup, and at the end of the policy: `count(*)` of DuckLake's inlined tables, Postgres's
  `n_live_tup`, `n_dead_tup` and `last_autovacuum`, and the tables' size. A manual `VACUUM` with the size read
  again runs at the end of every inline policy, after all other numbers are recorded. `vacuum_probe = true` on a
  step also vacuums after each flush and each cleanup; that changes what the step measures, so plans keep it in
  its own step (`ingest.1min.vacuum`) to compare against the un-vacuumed `ingest.1min`.
- Every policy that maintains also cleans up: DuckLake expires snapshots and cleans old files after a merge and
  after an inline flush alike; Iceberg expires snapshots and the harness deletes the data objects the table no
  longer names (PyIceberg has no orphan removal).
- Inline policies are **skipped** unless `[catalog] ducklake_postgres` is set, because with a local catalog file
  inlined rows never cross a network. `allow_local_catalog = true` on the step runs them anyway; the report then
  carries a warning. A skipped policy is listed in the report's "Read first" box.
- DuckLake's inlining limit is per insert and inclusive (measured: 100 rows inlined at a limit of 100, 101 rows
  written whole to a Parquet file, no cumulative cap). The harness sets it to four flushes' worth and records
  `rows_per_flush` and `inline_row_limit`, so a run where a flush exceeded the limit is visible.
- `phase_resources` rows total wall time, client CPU, Postgres CPU and network bytes for the commit, maintenance and
  probe phases of each policy.

## `raw.warp` (optional)

Runs MinIO warp for one operation (`get`, `put`, `mixed`, `stat`, `list`, `delete`) at each `concurrent` level and
records warp's own analysis per operation type (`tool = "warp"`). Parameters: `op`, `obj_size`, `objects`,
`concurrent`, `duration`, `extra_args`. The wrapper always passes `--noclear` and a `--prefix` under the scratch
prefix. `extra_args` is an allowlist: only the distribution, autoterm, random-size, range and analysis flags pass
(`ALLOWED_EXTRA` in `warp.py`), in any spelling (`-flag`, `--flag`, `=value`); everything else, and any positional
argument, is refused. It records the run as owner of its prefix so `cleanup` can sweep it after a kill, sends credentials through the
environment, and deletes only its own prefix afterwards. Needs `[tools] warp`. Quiet window, like `raw.ramp`.
