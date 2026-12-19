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
8. **`warp` is not integrated.** It clears the bucket it is pointed at, which is not safe next to the lake area.
   Use it by hand against a dedicated empty bucket if a second opinion is wanted.
9. **The `ops` profile caps DuckDB threads and memory and pins CPU cores on Linux.** It does not cap network
   bandwidth, and core pinning is unavailable on macOS.
10. **Session tokens are read once.** Temporary credentials that expire mid-run will fail the remaining steps.
11. **`q7_count_all` on the index layout** opens every file footer, although the index already holds row counts. It
    shows the cost of a generic reader, not the best an index-aware client could do.
12. **Resources are measured on the client machine only.** Every step records this machine's CPU, memory, network
    and disk, and the CPU and memory of Postgres processes if the catalog server runs on the same machine. A
    Postgres on another server and the storage hardware itself are not seen: that needs monitoring on those
    machines (for example `pg_stat_statements`, host metrics, the storage system's own telemetry), lined up with
    run timestamps. Host-wide counters include anything else running on the machine. Peaks shorter than the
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
