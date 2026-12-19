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
hours = 1
flush_minutes = 5
packets = 2
compact_every = 4
probe_every = 4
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
    assert layouts == {"hive", "index", "ducklake", "iceberg", "hive_naive"}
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
    assert set(ing) == {"hive:none", "hive:compact", "index:compact", "ducklake:none", "ducklake:compact",
                        "ducklake:inline", "iceberg:none", "iceberg:compact"}
    assert ing["hive:compact"]["final_data_files"] < ing["hive:none"]["final_data_files"]
    assert ing["hive:compact"]["write_amplification"] > 1.0 and ing["hive:none"]["write_amplification"] == 1.0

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

    from s3stress.cli import main                              # cleanup stays inside the scratch prefix
    assert main(["--config", cfg.path, "cleanup", "--all", "--yes"]) == 0
    assert s3mod.list_keys(sc.cl, sc.bucket, "") == []
    assert sorted(s3mod.list_keys(s3mod.source_reader(cfg), cfg.source.bucket, "", with_size=True)) == src_before
