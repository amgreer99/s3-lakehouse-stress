# s3-lakehouse-stress

Stress tests for an S3 deployment, and a side-by-side trade of lakehouse layouts on a representative synthetic
telemetry dataset. It answers two questions:

1. **How does this S3 deployment perform, and where does it break?** Throughput, latency, listing, ranged reads,
   saturation and steadiness, from whichever client you run it on.
2. **What does a catalog buy us?** The same data files found four ways (Hive paths with no catalog, Hive paths plus
   an index file, DuckLake, Iceberg), as the files go from large to very small, plus what compaction costs and what
   readers see while it runs.

Everything it writes is **synthetic**. It is a separate project from the lakehouse itself.

## Two steps, kept apart

| Step | Command | Writes to | Run it |
|---|---|---|---|
| **1. Populate** fake telemetry | `s3stress generate` | the **source** bucket (`s3-prelaunch`) | once, from the VM |
| **2. Test** | `s3stress run plans/<plan>.toml` | the **scratch** bucket (`s3-test-lakehouse`) only | as often as you like, from the VM or a laptop |

Step 2 never writes to the source bucket. Every write and delete it makes is confined to one prefix in the scratch
bucket, and the code refuses anything outside it.

## Quick start

```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install vendor/lakehouse_testbed-0.2.0-py3-none-any.whl
pip install -e .
cp config.example.toml config.toml        # edit: endpoint, buckets, client label. No credentials go in it
export AWS_ACCESS_KEY_ID=... AWS_SECRET_ACCESS_KEY=...

s3stress generate --days 3                # step 1 (small first pass)
s3stress preflight                        # must pass before any run
s3stress run plans/smoke.toml             # a few minutes, toy sizes: proves the setup works
s3stress report <run id>                  # writes results/<run id>/report.html and report.md
```

Then follow [docs/RUNBOOK.md](docs/RUNBOOK.md) for the real plans.

## The plans

| Plan | Question | Needs the dataset | Changes anything shared |
|---|---|---|---|
| `plans/smoke.toml` | Does the setup work end to end? (numbers are meaningless) | yes | builds small lake copies |
| `plans/01-raw.toml` | Raw S3: link ceiling, object sizes, ranged reads, listing, ramp to saturation, one-hour soak | no | no |
| `plans/02-layouts-build.toml` | Stage the data, cut the small-file variants, build all four layouts | yes | builds the shared lake area |
| `plans/03-layouts-query.toml` | Query every layout over every variant. **Read only: run it from the VM and from a laptop** | built lake | no |
| `plans/04-maintenance.toml` | Compaction with a live reader; thousands of small commits | built lake | no (private copies, deleted) |

## Where to read more

- [docs/RUNBOOK.md](docs/RUNBOOK.md): setup, the order to run things in, running from two clients, cleanup.
- [docs/scenarios.md](docs/scenarios.md): every scenario, the question it answers, its parameters, how to read it.
- [docs/results.md](docs/results.md): what is recorded and how to query it.
- [docs/limitations.md](docs/limitations.md): what this version does not measure. Read before drawing conclusions.
- [CLAUDE.md](CLAUDE.md): rules for an agent operating this repository.

## Status

Version 0.1. Every code path has been run against a local in-memory S3 stand-in (`pytest`, 7 tests), which checks
logic only. **It has not yet been run against real S3**; expect to adjust the endpoint settings in `config.toml` on
first contact, and treat the first real smoke run as part of the test.
