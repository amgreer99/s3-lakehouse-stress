"""Generate a tiny dataset and run a small plan against a local S3 stand-in. Checks logic, never performance."""
import json
import os

from s3stress import s3 as s3mod
from s3stress.generate import generate
from s3stress.preflight import preflight
from s3stress.report import report
from s3stress.runner import run_plan

PLAN = """
name = "e2e"
[[step]]
scenario = "raw.sizes"
sizes_kib = [4]
concurrency = [2]
duration_s = 1
[[step]]
scenario = "raw.list"
key_counts = [50]
repeats = 1
[[step]]
scenario = "layout.stage"
days = 2
[[step]]
id = "v.hour"
scenario = "layout.variant"
variant = "6h_pkt"
chunk_minutes = 360
days = 1
[[step]]
id = "v.day"
scenario = "layout.variant"
variant = "day"
by_packet = false
days = 1
[[step]]
id = "v.channel"
scenario = "layout.variant"
variant = "ch_2d"
group = "channel"
period_days = 2
days = 2
[[step]]
id = "v.pg"
scenario = "layout.variant"
variant = "pg2_day"
group = "packets:2"
days = 1
[[step]]
id = "v.chday"
scenario = "layout.variant"
variant = "ch_12h"
group = "channel"
chunk_minutes = 720
days = 1
[[step]]
scenario = "layout.build"
variants = ["base", "6h_pkt", "day", "ch_2d", "pg2_day", "ch_12h"]
[[step]]
scenario = "layout.query"
variants = ["base", "6h_pkt", "day", "ch_2d", "pg2_day", "ch_12h"]
repeats = 1
hive_naive = true
[[step]]
scenario = "maint.compact"
variant = "6h_pkt"
[[step]]
scenario = "maint.commits"
commits = 5
[[step]]
scenario = "maint.ingest"
allow_local_catalog = true     # toy run: inlining is only judged with a Postgres catalog
hours = 1
flush_minutes = 5
packets = 2
compact_every = 4
probe_every = 4
[[step]]
id = "ingest.part"
scenario = "maint.ingest"
allow_local_catalog = true     # toy run: inlining is only judged with a Postgres catalog
hours = 1
flush_minutes = 5
packets = 2
compact_every = 4
probe_every = 4
policies = ["ducklake:inline_part"]
[[step]]
scenario = "layout.growth"
variants = ["base", "ch_12h"]
[[step]]
scenario = "layout.workers"
variants = ["base"]
workers = [1, 2]
rounds = 1
"""


def _records(run):
    with open(run.records_path) as f:
        return [json.loads(line) for line in f]


def test_generate_then_run(cfg, tmp_path):
    m = generate(cfg, log=lambda *_: None)
    assert m["synthetic"] and m["days"] == 2 and m["rows"] > 0
    again = generate(cfg, log=lambda *_: None)                 # resumable: a second call rewrites nothing
    assert again["rows"] == m["rows"] and again["files"] == m["files"]
    src_before = sorted(s3mod.list_keys(s3mod.source_reader(cfg), cfg.source.bucket, "", with_size=True))

    assert preflight(cfg, log=lambda *_: None)
    plan = tmp_path / "e2e.toml"
    plan.write_text(PLAN)
    run, failed = run_plan(cfg, str(plan), run_id="e2e")
    assert failed == 0
    recs = _records(run)
    assert not [r for r in recs if r.get("error")], [r["error"] for r in recs if r.get("error")]

    agree = [r for r in recs if r["op"] == "agreement"]
    assert agree and all(r["agree"] for r in agree)            # every layout returns the same answers
    layouts = {r["layout"] for r in recs if r["op"] == "query" and r.get("mode") == "cold"}
    assert layouts == {"hive", "index", "ducklake", "iceberg", "scheme", "hive_naive", "hive_direct"}
    total = [r for r in recs if r["op"] == "query" and r["query"] == "q7_count_all" and r["variant"] == "base"]
    assert {r["result_rows"] for r in total} == {1}

    comp = {r["layout"]: r for r in recs if r["op"] == "compact"}
    assert set(comp) == {"hive", "index", "ducklake", "iceberg"}
    assert all(r["reads_wrong"] == 0 for r in comp.values())   # a torn read would be a wrong count
    summ = [r for r in recs if r["op"] == "commits_summary"]
    assert len(summ) == 4 and all(r["count_rows"] == r["expected_rows"] for r in summ)

    variants = {r["variant"] for r in agree}
    assert variants == {"base", "6h_pkt", "day", "ch_2d", "pg2_day", "ch_12h"}       # every partitioning strategy agrees
    probes = [r for r in recs if r["op"] == "ingest_probe"]
    assert probes and all(r.get("correct", True) for r in probes)                     # no policy loses or doubles rows
    ing = {f'{r["layout"]}:{r["policy"]}': r for r in recs if r["op"] == "ingest_summary"}
    assert set(ing) == {"hive:none", "hive:compact", "scheme:compact", "index:compact", "ducklake:none", "ducklake:compact",
                        "ducklake:inline", "ducklake:inline_part", "iceberg:none", "iceberg:compact"}

    # resource tracking: one summary per step, a time series, and per-query compute
    steps = {r["step"] for r in recs if r["op"] == "step_resources"}
    assert steps == set(run.state["steps"])
    assert all(r["cpu_s"] >= 0 and r["rss_peak_bytes"] > 0 for r in recs if r["op"] == "step_resources")
    assert [r for r in recs if r["op"] == "resource_sample"]
    cold = [r for r in recs if r["op"] == "query" and r.get("mode") == "cold"]
    assert all("cpu_s" in r and r["rss_bytes"] > 0 for r in cold)
    assert any(r.get("peak_buffer_bytes") for r in cold)       # DuckDB writes no profile for some metadata-only queries
    lv = [r for r in recs if r["op"] == "workers_level"]
    assert {(r["layout"], r["workers"]) for r in lv} == {(l, w) for l in ("hive", "index", "ducklake", "iceberg", "scheme") for w in (1, 2)}
    assert all(r["agree"] and r["queries_done"] == 5 * r["workers"] and r["queries_per_s"] > 0 for r in lv)
    gr = [r for r in recs if r["op"] == "catalog_growth"]
    assert {r["layout"] for r in gr} == {"hive", "index", "ducklake", "iceberg"}
    base = sorted((r["days"], r["metadata_bytes"], r["n_files"]) for r in gr if r["variant"] == "base" and r["layout"] == "iceberg")
    assert len(base) == 2 and base[1][1] > base[0][1] and base[1][2] > base[0][2]       # more days, more metadata
    assert ing["hive:compact"]["final_data_files"] < ing["hive:none"]["final_data_files"]
    assert ing["hive:compact"]["write_amplification"] > 1.0 and ing["hive:none"]["write_amplification"] == 1.0

    # accounting: live data and leftovers are told apart, and every maintaining policy cleans up after itself
    assert ing["iceberg:compact"]["write_amplification"] > 1.0            # dead files no longer count as kept
    assert ing["iceberg:compact"]["leftover_files"] == 0 and ing["ducklake:compact"]["leftover_files"] == 0
    assert ing["hive:compact"]["leftover_files"] == 0
    assert ing["scheme:compact"]["leftover_files"] > 0                    # one cycle of grace before deletion
    assert ing["ducklake:inline"]["catalog_bytes_written"] > 0
    assert ing["ducklake:inline"]["write_amplification_total"] > ing["ducklake:inline"]["write_amplification"]
    ph = {(r["layout"], r["policy"], r["phase"]) for r in recs if r["op"] == "phase_resources"}
    assert {("hive", "compact", x) for x in ("commit", "maintenance", "probe")} <= ph

    # the fixed scheme: computed keys are exactly the files that exist, for every way of cutting the data
    from s3stress import lake, queries
    sc_ = s3mod.Scratch(cfg)
    for v in ("base", "6h_pkt", "day", "ch_2d", "pg2_day", "ch_12h"):
        days = lake.variant_days(sc_, v)
        fs = [f for d in days for f in d["files"]]
        lo = min(f["min_scet_ms"] for f in fs) // 86_400_000 * 86_400_000
        hi = (max(f["max_scet_ms"] for f in fs) // 86_400_000 + 1) * 86_400_000
        everything = queries.Query("all", "all", "count(*)", "", None, None, lo, hi)
        keys = lake.scheme_keys(lake.vroot(sc_, v), lake.variant_meta(sc_, v), sorted(d["date"] for d in days),
                                sorted({f["gid"] for f in fs if f.get("gid") is not None}),
                                {f["gid"]: f["pkt"] for f in fs if f.get("pkt") is not None}, everything)
        assert sorted(keys) == sorted(f["key"] for f in fs), v
    import pytest
    with pytest.raises(s3mod.GuardError):                                  # DuckLake maintenance never touches shared files
        lake.ducklake_maintain(None, "base", "cleanup")

    # The test steps never write to the source bucket, and leave nothing outside the scratch prefix.
    assert sorted(s3mod.list_keys(s3mod.source_reader(cfg), cfg.source.bucket, "", with_size=True)) == src_before
    sc = s3mod.Scratch(cfg)
    keys = s3mod.list_keys(sc.cl, sc.bucket, "")
    assert keys and all(k.startswith("s3stress/") for k in keys)
    assert not [k for k in keys if "/lake/tmp-" in k]          # private maintenance copies were removed

    _, failed = run_plan(cfg, str(plan), run_id="e2e")         # resume: everything is already done
    assert failed == 0 and len(_records(run)) == len(recs)
    assert "report.html" in report(cfg, ["e2e"])
    assert os.path.getsize(os.path.join(cfg.results_dir, "e2e", "report.html")) > 5000

    from s3stress.cli import main
    # a killed run's leftovers: a private copy, a local catalog file and an unfinished multipart upload
    sc.put("s3stress/lake/tmp-dead-run-compact-hive/telemetry/x.parquet", b"x")
    sc.cl.create_multipart_upload(Bucket=sc.bucket, Key="s3stress/lake/tmp-dead-run-compact-hive/big.parquet")
    stale = os.path.join(cfg.work_dir, "catalogs", "tmp-dead-run-compact-ducklake.ducklake")
    open(stale, "w").close()
    n_before = len(s3mod.list_keys(sc.cl, sc.bucket, ""))
    assert main(["--config", cfg.path, "cleanup", "--tmp"]) == 0           # without --yes nothing is deleted
    assert len(s3mod.list_keys(sc.cl, sc.bucket, "")) == n_before and os.path.exists(stale)
    assert main(["--config", cfg.path, "cleanup", "--tmp", "--yes"]) == 0
    left = s3mod.list_keys(sc.cl, sc.bucket, "")
    assert len(left) == n_before - 1 and not [k for k in left if "/lake/tmp-" in k] and not os.path.exists(stale)
    assert not sc.cl.list_multipart_uploads(Bucket=sc.bucket).get("Uploads")
    assert [k for k in left if "/lake/base/" in k]                         # shared data untouched

    # cleanup --all stays inside the scratch prefix
    assert main(["--config", cfg.path, "cleanup", "--all", "--yes"]) == 0
    assert s3mod.list_keys(sc.cl, sc.bucket, "") == []
    assert sorted(s3mod.list_keys(s3mod.source_reader(cfg), cfg.source.bucket, "", with_size=True)) == src_before
