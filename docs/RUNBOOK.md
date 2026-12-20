# Runbook

Written for whoever (person or agent) runs this on the VM next to the storage, and later on a laptop.

## 0. What you need to know first

- **Two buckets.** `source` (s3-prelaunch) holds the synthetic dataset and is read-only for tests. `scratch`
  (s3-test-lakehouse) is where tests write. Both are set in `config.toml`.
- **The buckets share hardware.** Heavy load on the scratch bucket slows anyone using the source bucket. Agree a
  quiet window with the storage operator before `plans/01-raw.toml`, and tell them when it starts and ends.
- **Capacity.** Check the scratch bucket's quota before `plans/02-layouts-build.toml`. Budget about 1.3 times the
  dataset size for the staged copy and the variants, plus about 20 GiB of short-lived objects during raw tests.
- **Credentials never go in the repository.** Not in `config.toml`, not in a commit, not in a log you publish.

## 1. Install (RHEL 9, also works on macOS)

```bash
sudo dnf install -y python3.12 python3.12-pip git tmux     # RHEL 9; on macOS use python.org or brew python@3.12
git clone https://github.com/amgreer99/s3-lakehouse-stress && cd s3-lakehouse-stress
python3.12 -m venv .venv && . .venv/bin/activate
pip install --upgrade pip
pip install vendor/lakehouse_testbed-0.2.0-py3-none-any.whl
pip install -e '.[dev]'
```

DuckDB downloads its `httpfs`, `ducklake`, `avro` and `iceberg` extensions from `extensions.duckdb.org` on first
use. If the host cannot reach that site, install them as wheels instead: `pip install -e '.[offline-ext]'`. The
wheels must match the installed DuckDB version exactly; if pip changes the DuckDB version, that is expected.

Check the install without touching real S3: `pytest -q` (about a minute; uses a local in-memory stand-in).

## 2. Configure

```bash
cp config.example.toml config.toml
```

Edit `config.toml`:

| Setting | What to put |
|---|---|
| `[client] label` | `"vm"` on the VM, `"laptop"` on the laptop. It is stamped on every result row |
| `[s3] endpoint_url` | The S3 endpoint for the on-prem deployment, with `https://`. Ask the storage operator |
| `[s3] region` | The region name the deployment expects (often still `us-east-1` or the region it is tied to) |
| `[s3] addressing_style` | `"path"` unless the operator says virtual-hosted addressing is set up in DNS |
| `[s3] ca_bundle` | Path to the PEM file of the private certificate authority, if TLS verification fails without it |
| `[s3.source]`, `[s3.scratch]` | Bucket names and a prefix each. Keep the default prefix `s3stress` unless it collides |
| `profile` / `write_profile` | Names of AWS profiles, only if you use `~/.aws/credentials` instead of environment variables |
| `[profiles.ops]` | Set `threads`, `memory_limit` and `cpus` to the size of the operational host (about half the VM) |
| `[catalog] ducklake_postgres` | Leave `""` for a first pass. For the real comparison, a libpq string for a Postgres database the VM can reach (`dbname=... host=... user=...`), with the password in `~/.pgpass` or `PGPASSWORD`. Needed to judge inlining and the cost of a catalog server |
| `[local] work_dir` | A directory on fast local disk with tens of GB free (catalog files, DuckDB spill space) |

Credentials: either `export AWS_ACCESS_KEY_ID=... AWS_SECRET_ACCESS_KEY=...` in the shell that runs the tool, or
named profiles in `~/.aws/credentials`. Best practice is two identities: one that can only read the source bucket
(tests) and one that can write it (`write_profile`, used only by `generate`). The scratch identity needs to read,
write, list and delete in the scratch bucket and read the source bucket.

Long-lived keys are assumed. If the keys carry a session token, a multi-hour run can outlive it; `preflight` warns.

## 3. Step 1: populate the source bucket (once)

```bash
tmux new -s s3stress                       # so the job survives a dropped connection
s3stress generate --days 3                 # small first pass: about 1.1 GB, a minute or two
s3stress preflight                         # every line must say PASS
s3stress run plans/smoke.toml              # a few minutes; toy sizes
s3stress report <run id printed by the run>
```

Open `results/<run id>/report.html`. If the smoke run is clean, generate the full dataset:

```bash
s3stress generate                          # [dataset] days = 270: about 88 billion rows, about 100 GB
```

- It is resumable. A day that finished is skipped; run the same command again after any interruption.
- Sizing is arithmetic, not a measurement on your hardware: about 326 M rows and 0.36 to 0.39 GB per simulated day
  at 5,023 channels. The final line prints the real bytes per row; if 270 days lands far from 100 GB, adjust
  `--days` (more days only appends).
- Speed in a 4-core sandbox against a local stand-in was about 10 M rows a second [measured, not real S3], which
  would be 2 to 3 hours for the full set on 4 cores and less on 16. Upload speed may be the real limit.

## 4. Step 2: test

Run the plans in this order. Each `run` prints its run id; `--run-id <id>` resumes it, skipping finished steps.

```bash
s3stress run plans/01-raw.toml             # QUIET WINDOW. ~1.5 to 2 h. Loads the storage hard
s3stress run plans/02-layouts-build.toml   # many hours; dominated by ch_day (150,690 files) and 1min_pkt (743,040)
s3stress run plans/03-layouts-query.toml   # read only
s3stress run plans/04-maintenance.toml     # private copies, cleaned up afterwards
s3stress run plans/05-ingest.toml          # compaction against inlining; set [catalog] ducklake_postgres first
s3stress run plans/06-scaling.toml         # catalog growth per strategy; 1 to 16 query workers (read only after growth)
s3stress report <raw id> ; s3stress report <query id> ; s3stress report <maintenance id> ; s3stress report <ingest id> ; s3stress report <scaling id>
```

A shorter first pass that still shows every curve: in `02-layouts-build.toml` set `layout.stage` days to 30 and
delete the `f.1min` and `s.ch_day` steps (and `1min_pkt` and `ch_day` from the variant lists in 02, 03 and 04).

The Postgres catalog: a database on any server the VM can reach is enough (`createdb lakecat`). Each variant's
catalog lives in its own schema named `s3s_...`; private test catalogs are dropped when their step ends. Every
step records what Postgres reports about itself (WAL written, commits, rows), wherever it runs. For statement time
too, install `pg_stat_statements` (`shared_preload_libraries = 'pg_stat_statements'` in postgresql.conf, restart,
then `CREATE EXTENSION pg_stat_statements;` in the database). If Postgres runs on the VM itself, its CPU seconds
and memory are recorded as well (the harness finds the processes by name), which makes the VM the simpler place
to run it for sizing. Keep other work off that Postgres during a run: WAL is counted for the whole server.
`05-ingest.toml` skips the inlining policies without a Postgres catalog and says so in the report.

Space: ask the storage operator how much the scratch prefix may hold and set `[limits] scratch_budget_gb`.
`s3stress preflight` then checks the plans' need against it; without it preflight prints the estimate and says it
could not check. Each step also refuses to start with less than `[limits] work_dir_min_free_gb` of local disk.

An independent record of the VM (optional): `scripts/pcp_record.sh start` before the plans and `stop` after
records CPU, memory, disk, network and per-process figures with Performance Co-Pilot, which ships with RHEL 9. The
script is untested by its author; check its commands on the VM first.

A second opinion on raw S3 (optional, quiet window): install MinIO warp, set `[tools] warp`, and run
`plans/07-warp.toml`. Only ever run warp through that plan.

Resource use: every step is sampled once a second (`[limits] sample_interval_s`). Keep other work off the VM
during a run, because host-wide CPU, network and disk counters include everything on the machine.

While it runs: `s3stress status <run id>` shows each step; `results/<run id>/run.log` is the live log.

If a step fails, the run continues with the next step and the failure is recorded. Fix the cause, then
`s3stress run <plan> --run-id <id>` re-runs only what did not finish. `--redo <step id>` forces one step again.

### What to check before believing a number

The report opens with a "Read first" box. It lists failed steps, load steps where **this client** was above 85 %
CPU (those measured the client, not the storage), any query where the layouts returned different answers, and
sweeps that stopped early. An empty box is green.

## 5. Running the read-only tests from a second client (the laptop)

The lake area in the scratch bucket is shared, so a laptop can query what the VM built.

On the VM, after `03-layouts-query.toml`:

```bash
s3stress publish <vm query run id>         # copies that run's results into the scratch bucket
```

On the laptop: install and configure as above with `[client] label = "laptop"`, then

```bash
s3stress preflight
s3stress run plans/03-layouts-query.toml   # same file, read only
s3stress fetch <vm query run id>           # download the VM's results
s3stress report <vm query run id> <laptop run id>
```

The report then has a "Clients side by side" table: each query and layout, milliseconds from each client and the
ratio. That ratio per layout is the evidence for whether a catalog matters more or less when the client is far
from the storage. `plans/01-raw.toml` can also be run from the laptop to compare link ceilings (it writes
short-lived objects and loads the storage, so the quiet-window rule applies).

Do not run `02-layouts-build.toml`, `04-maintenance.toml` or `05-ingest.toml` from the laptop: they move a lot of data through the
client.

## 6. Cleanup

```bash
s3stress cleanup --tmp --run-id <id>       # after a crash or kill: that run's private copies, warp prefixes, catalogs
s3stress cleanup --tmp                     # every run's leftovers, plus unfinished multipart uploads
s3stress cleanup --run-id <id>             # one run's own objects and private copies; add --yes to delete
s3stress cleanup --lake                    # the staged dataset copy, variants and layouts
s3stress cleanup --all --yes               # everything under the scratch prefix
```

`--tmp` and `--run-id` leave alone anything that was active in the last 6 hours, so they cannot pull the files out
from under a run that is still going on this machine or the other one. `--older-than 2h` changes the threshold and
`--older-than 0` turns it off: use that only with `--run-id`, for a run you know is dead. Each private copy records
the run that made it (`_owner.json`, and a comment on its Postgres schema), so `--run-id a` never matches run
`a-2`. Leftovers with no owner record are removed only by an unscoped `--tmp`. The output lists what was left
alone and why.

`cleanup` only ever touches the scratch prefix. The dataset in the source bucket is never deleted by this tool;
remove `s3://<source bucket>/<prefix>/datasets/<name>/` by hand when it is no longer wanted.

Keep `results/` (or `s3stress publish` each run first): it is the only record.
