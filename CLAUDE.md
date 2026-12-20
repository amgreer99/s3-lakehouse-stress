# For agents operating this repository

You are running S3 stress tests and lakehouse layout tests for a person who is not watching. The repository is the
tool; [docs/RUNBOOK.md](docs/RUNBOOK.md) is the procedure. Read it fully before running anything.

## Hard rules

- **Synthetic data only.** Never upload real telemetry, and never put credentials, keys, internal hostnames or
  controlled technical data in this repository, a commit, an issue or a published result.
- **Credentials stay out of files.** `config.toml` is git-ignored and still must not contain keys or a Postgres
  password. Use environment variables, `~/.aws/credentials` profiles and `~/.pgpass`. Never print a secret.
- **Only `s3stress generate` writes to the source bucket.** Do not write, move or delete anything there by any
  other means (no `aws s3 rm`, no ad-hoc scripts). Deleting the dataset is the person's decision.
- **All test writes stay under the scratch prefix.** The code enforces it (`s3.Scratch`). Do not bypass it, do not
  widen the prefix to a bucket root, and do not point `[s3.scratch]` at a bucket that holds anything else.
- **The buckets share hardware with real users.** Do not start `plans/01-raw.toml`, or raise `max_concurrency` or
  `stop_error_rate`, without the person confirming a quiet window. If error rates climb or the operator complains,
  stop (Ctrl-C is safe; runs resume).
- **Correct before fast.** If the report's "Read first" box shows layouts disagreeing on a query, do not report
  timings for that query. Find out why first.
- **Never edit a result.** `results/` is the record. If a step was wrong, re-run it with `--redo`; do not hand-fix
  `records.jsonl`.
- **Report what happened.** Failed steps, early stops and client-limited steps go in your summary, not only the
  good numbers. Say which numbers are [measured] and which are [arithmetic].

## Order of work

1. Install and run `pytest -q` (local stand-in; must pass before touching real S3).
2. Write `config.toml` with the person: endpoint, addressing style, CA bundle, buckets, `[client] label`,
   `[profiles.ops]` sized to the operational host. Ask rather than guess the endpoint.
3. `s3stress generate --days 3`, then `s3stress preflight`. Every line must PASS. Fix causes, not symptoms: a TLS
   failure wants `ca_bundle`, never `verify_tls = false` unless the person says so.
4. `s3stress run plans/smoke.toml`, `s3stress report <id>`, and read the report yourself before going on.
5. `s3stress generate` (full), then the plans in order: `01-raw` (quiet window), `02-layouts-build`,
   `03-layouts-query`, `04-maintenance`, `05-ingest`, `06-scaling`, and optionally `07-warp` (quiet window, like `01-raw`). Use `tmux`; resume with `--run-id`.
6. `s3stress report` each run, `s3stress publish` each run, and hand the person the report files with a short
   summary.
7. Ask before `s3stress cleanup --lake` or `--all`: a laptop comparison may still need the lake area.

## When something breaks

- A failed step does not stop the plan. Read `results/<id>/run.log`, fix, and re-run the same command with
  `--run-id <id>`.
- `SignatureDoesNotMatch` or redirects: wrong `addressing_style` or `region`.
- TLS errors: set `[s3] ca_bundle`. For DuckDB the same file is used.
- Checksum or `x-amz-content-sha256` errors on PUT from an S3-compatible server: say so to the person; the client
  already sends checksums only when required.
- DuckDB cannot install an extension: `pip install -e '.[offline-ext]'`.
- A run was killed or the VM rebooted: `s3stress cleanup --tmp --run-id <id>` shows what that run left (private
  copies, warp prefixes, catalogs); add `--yes` to remove them. It never touches the shared lake area or results.
  Cleanup leaves alone anything touched in the last 6 hours (`--older-than`), because that is what a run in
  progress looks like, here or on the other client. Use `--older-than 0` only for a run you know is dead, and
  always with `--run-id`. Unscoped `cleanup --tmp` sweeps every run's leftovers that are old enough, and is the
  only form that aborts unfinished multipart uploads.
- Out of scratch space: `s3stress cleanup --tmp --yes`, then `s3stress cleanup --run-id <id> --yes` for a finished
  run's own objects; reduce `days` in the variant steps.
- A bug in the harness: fix it in a branch with a test, keep the guard rails, and note the change in your summary
  because it affects comparability with earlier runs.

## Changing the code

- Layout: `src/s3stress/` has `config.py`, `s3.py` (guarded access), `load.py` (load generator), `generate.py` and
  `dataset.py` (step 1), `lake.py` (staging, variants, layout builders, readers), `queries.py`, `duck.py` (DuckDB
  connection and request counting), `resources.py` (CPU, memory, disk and network sampling), `scenarios/` (`raw.py`, `layouts.py`, `maintenance.py`, `ingest.py`, `scaling.py`), `runner.py`,
  `results.py`, `report.py`, `preflight.py`, `cleanup.py`, `pgstats.py` (Postgres's own statistics per step), `cli.py`.
  Scenarios also include `warp.py` (guarded wrapper around MinIO warp).
- A new scenario is a function decorated with `@scenario(name, question)` that calls `run.record(...)`. Add it to
  [docs/scenarios.md](docs/scenarios.md) and [docs/results.md](docs/results.md), and to the end-to-end test.
- DuckLake maintenance (merge, expire, cleanup, flush) goes through `lake.ducklake_maintain`, which refuses shared
  variants: DuckLake deletes files registered with `ducklake_add_data_files` once they are merged and cleaned up,
  and the shared files are read by every other layout. It also refuses a private `tmp-` catalog that names any
  file outside its own prefix (`layout.growth` builds such catalogs). Do not call those functions any other way.
- A scenario that makes a private copy or prefix calls `lake.claim(sc, root)` right after clearing it, so cleanup
  knows which run owns it.
- No MD5 or SHA-1 anywhere, not even for names: the VM may run in FIPS mode, where they raise. Use SHA-256.
- `raw.warp` owns warp's bucket, prefix and clearing flags; `extra_args` is an allowlist (`ALLOWED_EXTRA`), and a
  flag is added to it only if it cannot change where warp writes or what it deletes. Never run warp by hand against these buckets: its
  default is to delete everything in the bucket.
- Never run `CHECKPOINT` on an attached DuckLake inside a measurement: it triggers DuckLake maintenance and changes
  what is being measured.
- This study turns DuckLake inlining on in `maint.ingest` on purpose, in private tables. Do not carry that into the
  lakehouse repositories, whose rules forbid it.
- Never change what an existing query or scenario means; add a new id instead, so old runs stay comparable.
- Keep [docs/limitations.md](docs/limitations.md) honest when you add or remove a limitation.
- Charts in `report.py` follow fixed rules: colour follows the layout (never its rank), one y axis per chart, a
  table under every chart.
