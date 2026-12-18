# Limitations of version 0.1

Read this before drawing conclusions.

1. **Never run against real S3 yet.** Every code path was exercised against a local in-memory stand-in. Timings
   from that mean nothing, and the first run on the real endpoint may need endpoint, TLS or addressing fixes.
2. **The DuckLake catalog is a local DuckDB file.** Its lookups do not cross a network, and it admits one client
   process at a time. A production catalog would be Postgres on a server, which adds a round trip per query that
   this version does not measure. For the question "do we need a catalog database", treat the DuckLake numbers as
   the best case for a catalog, and note that a second client gets a downloaded copy of the catalog file, not a
   live shared one. Adding a Postgres-backed catalog is the most valuable next step.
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
