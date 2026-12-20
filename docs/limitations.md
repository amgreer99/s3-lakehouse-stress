# Limitations of version 0.1

Read this before drawing conclusions.

1. **Never run against real S3 yet.** Every code path was exercised against a local in-memory stand-in. Timings
   from that mean nothing, and the first run on the real endpoint may need endpoint, TLS or addressing fixes.
2. **The DuckLake catalog is a local DuckDB file unless you configure Postgres.** The default has no network hop
   and admits one client process, so it is the best case for a catalog, and a second client gets a downloaded copy
   rather than a live shared one. Set `[catalog] ducklake_postgres` to use a Postgres server instead: that is what
   production would run, what the question "do we need a catalog database" needs, and the only fair way to judge
   inlining. The Postgres path was tested against a local Postgres 16, not a remote one.
3. **Iceberg is PyIceberg with a local SQLite catalog**, read through DuckDB's `iceberg_scan` on the metadata file.
   There is no REST catalog. Compaction is an overwrite, not native compaction, and expired data files are not
   deleted.
4. **Data files are registered, not rewritten, by DuckLake and Iceberg** (`ducklake_add_data_files`, `add_files`).
   That isolates metadata cost, which is the point, but it means native write paths are only exercised in the
   maintenance scenarios.
5. **Correctness is cross-layout agreement**, not an independent answer key. If every layout were wrong in the same
   way, this would not catch it. The generator's own answer key exists in `lakehouse-testbed` but is too slow to
   compute at 88 billion rows.
6. **Synthetic telemetry compresses unusually well** (about 1.1 bytes a row). 100 GB of it holds far more rows than
   100 GB of real telemetry would, so query tests are harder than reality per byte stored.
7. **One client machine.** The load generator is one host. If `raw.ramp` flattens with the client near 100 % CPU,
   the storage ceiling was not reached; that needs several clients, which this version does not coordinate.
8. **`warp` is optional and only runs through the wrapper** (`raw.warp`, `plans/07-warp.toml`). On its own it
   deletes everything in the bucket it is pointed at; the wrapper confines it to a prefix and was checked on the
   local stand-in only. Never run warp by hand against these buckets. The built-in load generator is Python, so
   at high parallelism it may be the limit before the storage is: where the two disagree, trust warp.
9. **The `ops` profile caps DuckDB threads and memory and pins CPU cores on Linux.** It does not cap network
   bandwidth, and core pinning is unavailable on macOS.
10. **Session tokens are read once.** Temporary credentials that expire mid-run will fail the remaining steps.
11. **`q7_count_all` on the index layout** opens every file footer, although the index already holds row counts. It
    shows the cost of a generic reader, not the best an index-aware client could do.
12. **Resources are measured on the client machine only.** Every step records this machine's CPU, memory, network
    and disk, and the CPU and memory of Postgres processes if the catalog server runs on the same machine. For
    a Postgres on another server the harness still records what the server reports about itself (WAL bytes,
    commits, rows, and statement time when `pg_stat_statements` is installed), but not its CPU or memory. The
    storage hardware is not seen at all: that needs the storage system's own telemetry, lined up with run
    timestamps. `scripts/pcp_record.sh` records the whole VM with Performance Co-Pilot as an independent check; it
    has not been tested by the author. Network figures leave loopback out. Host-wide counters include anything else running on the machine. Peaks shorter than the
    one-second sampling period can be missed; totals (CPU seconds, bytes) are exact. A query's `cpu_s` comes from
    the operating system's process clock, which ticks in 10 ms steps, so it is coarse for queries under ~50 ms.
13. **Compaction policies are single-tier.** `maint.ingest` compacts each window once into one file per packet. It
    does not model tiers (hour into day into month), and DuckLake's merge is left at its default target file size.
14. **Row group size and in-file sort order are fixed** (122,880 rows; channel then time). They are not variants.
15. **The per-channel variant is not a replica of the existing TSDB.** It has the same one-file-per-channel shape,
    but typed columns and no rollup pyramid, so it isolates the partitioning choice.
16. **`layout.workers` runs every worker on one machine.** It shows how one query host behaves under concurrent
    clients. It does not imitate many separate hosts, and with a DuckDB-file DuckLake catalog every worker reads
    its own read-only attachment of the same local file.
17. **Catalog growth is measured over the days that exist** (30 for the strategies) and extended to a year by
    arithmetic. It assumes one commit a day and no snapshot expiry; Iceberg metadata in particular grows with the
    number of commits as well as files, so a writer that commits every minute will grow faster than shown.
18. **A partitioned DuckLake table cannot take this dataset's files through `ducklake_add_data_files`** (the key
    layout uses `pkt=`, not the column name), so DuckLake's merge mixes packets in its output files in
    `maint.compact` and the `ducklake:compact` policy. `ducklake:inline_part` shows the partitioned behaviour.
19. **`hive_direct` computes directories, not file names.** It lists each directory it needs (one small LIST each),
    because file names inside a directory are not predictable once files roll by size. A system with fully
    predictable object names would save those LISTs too. For a query with no channel or packet filter it globs
    whole date directories, which is the honest cost of that scheme, not a shortcut.
20. **Catalog size in Postgres includes dead rows.** Sizes come from `pg_total_relation_size`, which does not
    shrink until vacuum runs. After inlined rows are flushed and snapshots expired, the catalog can look larger
    than its live content. To tell dead space from rows DuckLake never removed, inline policies record
    `inline_state` rows (report: "Inlined rows inside Postgres"): the row count of the inlined tables, Postgres's
    live and dead tuple counters, the last autovacuum, and the size before and after a manual `VACUUM`. Plain
    `VACUUM` only returns space from the end of a table, so "no smaller after VACUUM" with zero rows left means
    reusable free space, not growth. The tuple counters are Postgres's estimates and lag by about a second.
    On the local stand-in (Postgres 16, a toy run of seconds, [measured], see the sample report): the inlined
    tables held 0 rows straight after each flush, so DuckLake does delete flushed rows; the space left was dead
    tuples that autovacuum had not reached in so short a run ("never"), and a manual `VACUUM` returned all of it
    (inlined tables 10.7 MiB to 0, whole catalog 11.1 MiB to 0.4 MiB). Whether autovacuum keeps up at the real
    flush rate on the real catalog host is what `ingest.1min` against `ingest.1min.vacuum` is there to show.
21. **DuckLake's metadata bytes written is the whole Postgres server's WAL** over a policy, so anything else using
    that server at the time is counted too, and WAL includes full-page images (the first change to a page after a
    checkpoint logs the whole 8 kB page), which overstates logical bytes, most on short runs. Without Postgres it
    is the catalog file's peak size, a lower bound. The other layouts are charged the exact bytes of the metadata
    objects they PUT, so the DuckLake column is comparable in kind, not to the byte. Iceberg's local SQLite
    catalog file is not counted.
22. **The fixed scheme assumes every expected file exists.** A reader computes keys for every channel or packet in
    a time range; a channel with no data in a period would be a missing object and the query would fail. The
    synthetic set has no such gaps. A real deployment needs a rule for them (always write a file, or tolerate 404).
23. **Scratch space cannot be measured.** S3 has no free-space call. Preflight compares an estimate of what the
    plans need [arithmetic] with `[limits] scratch_budget_gb`, which someone has to ask the operator for.
24. **Cleanup's age rule relies on timestamps.** A private copy counts as in use if any of its objects, its catalog's
    last snapshot or its local catalog file changed within `--older-than` (6 h by default). A run stuck for longer
    than that inside one step that writes nothing would look dead; a step that long is not in the shipped plans.
    Unfinished multipart uploads carry no owner, so only an unscoped `cleanup --tmp` aborts them, by their start
    time. The stand-in reports a fixed start time for every upload, so that one rule is untested.
25. **Child CPU is counted when the child is reaped.** CPU of a worker that exits between samples is kept through
    the parent's reaped-children counters, which the kernel fills when the parent waits for the child. It then
    appears in the sample after the wait, not at the moment it was used: step totals are right, the per-second
    series can show it late.
