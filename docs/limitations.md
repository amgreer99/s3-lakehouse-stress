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
12. **Server-side resources are not measured.** The harness records this client's CPU and the size of the catalog,
    not the CPU, memory or I/O of the Postgres server or of the storage hardware. A trade that includes "what the
    servers cost to run" needs monitoring on those machines during the runs (for example `pg_stat_statements` and
    host metrics on the catalog server, and the storage system's own telemetry), lined up with run timestamps.
13. **Compaction policies are single-tier.** `maint.ingest` compacts each window once into one file per packet. It
    does not model tiers (hour into day into month), and DuckLake's merge is left at its default target file size.
14. **Row group size and in-file sort order are fixed** (122,880 rows; channel then time). They are not variants.
15. **The per-channel variant is not a replica of the existing TSDB.** It has the same one-file-per-channel shape,
    but typed columns and no rollup pyramid, so it isolates the partitioning choice.
