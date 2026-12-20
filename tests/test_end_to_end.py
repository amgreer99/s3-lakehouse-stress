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

    lines = []
    assert preflight(cfg, log=lines.append)
    assert [l for l in lines if "WARN" in l and "scratch_budget_gb is not set" in l]      # unset budget warns, loudly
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
    from s3stress import duck
    base_keys = sorted(f["key"] for d in lake.variant_days(sc_, "base") for f in d["files"])
    gcon = duck.connect(cfg, extensions=("httpfs", "ducklake"))
    with pytest.raises(s3mod.GuardError):                                  # DuckLake maintenance never touches shared files
        lake.ducklake_maintain(gcon, cfg, sc_, "base", "cleanup")
    # A private catalog that registers SHARED files, exactly what layout.growth builds: the name says tmp-, the files
    # are everyone's. The guard looks at the files, so every maintenance call is refused and the files stay.
    shared = "tmp-e2e-growth-ducklake-base"
    lake.ducklake_drop(cfg, shared, gcon)
    lake.attach_ducklake(gcon, cfg, sc_, shared)
    urls = [f"s3://{sc_.bucket}/{k}" for k in base_keys]
    gcon.execute(f"CREATE TABLE lake.telemetry AS SELECT {lake.COLUMNS} FROM read_parquet('{urls[0]}') LIMIT 0")
    gcon.execute("CALL ducklake_add_data_files('lake', 'telemetry', [" + ", ".join(f"'{u}'" for u in urls) + "])")
    assert lake.ducklake_foreign_files(gcon, cfg, sc_, shared)[0] == len(urls)
    for what in lake.DUCKLAKE_MAINTENANCE:
        with pytest.raises(s3mod.GuardError, match="outside its own prefix"):
            lake.ducklake_maintain(gcon, cfg, sc_, shared, what)
    gcon.close()
    lake.ducklake_drop(cfg, shared)
    have = set(s3mod.list_keys(sc_.cl, sc_.bucket, lake.vroot(sc_, "base") + "/"))
    assert set(base_keys) <= have                                          # growth and the guard test left base whole

    # every layout is charged for the metadata it had to write, not only DuckLake
    for pol in ("index:compact", "scheme:compact", "iceberg:none", "iceberg:compact", "ducklake:compact"):
        assert ing[pol]["metadata_bytes_written"] > 0 and ing[pol]["metadata_bytes_written_how"], pol
        assert ing[pol]["write_amplification_total"] > ing[pol]["write_amplification"], pol
    assert ing["hive:none"]["metadata_bytes_written"] == 0
    assert ing["index:compact"]["metadata_bytes_written"] > ing["index:compact"]["metadata_peak_bytes"]   # rewritten each flush
    # the fixed scheme's setup (loading its fixed facts) is timed, in the open record, not hidden before the clock
    so = [r for r in recs if r["op"] == "open" and r["layout"] == "scheme"]
    assert so and all(r["scheme_setup_s"] > 0 and r["open_s"] >= r["scheme_setup_s"] and r["scheme_setup_requests"] >= 2 for r in so)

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
    # a killed run's leftovers: a private copy, a local catalog file and an unfinished multipart upload (no owner
    # record: written before ownership existed, or the run died before writing one)
    sc.put("s3stress/lake/tmp-dead-run-compact-hive/telemetry/x.parquet", b"x")
    stale = os.path.join(cfg.work_dir, "catalogs", "tmp-dead-run-compact-ducklake.ducklake")
    open(stale, "w").close()
    # two runs whose ids share a prefix ("a" and "a-2"), each with a private copy; run "a" also has a warp prefix
    own = lambda rid: json.dumps(dict(run_id=rid, created="2026-01-01T00:00:00Z"))      # noqa: E731
    for name, rid in (("lake/tmp-a-compact-hive", "a"), ("lake/tmp-a-2-compact-hive", "a-2"), ("warp/a-warp.mixed", "a")):
        sc.put(f"s3stress/{name}/_owner.json", own(rid))
        sc.put(f"s3stress/{name}/data/x.parquet", b"x")
    count = lambda: len(s3mod.list_keys(sc.cl, sc.bucket, ""))                          # noqa: E731
    tmp_names = lambda: sorted({k.split("/")[2] for k in s3mod.list_keys(sc.cl, sc.bucket, "")           # noqa: E731
                                if k.startswith(("s3stress/lake/tmp-", "s3stress/warp/"))})
    n_before = count()
    assert main(["--config", cfg.path, "cleanup", "--tmp", "--older-than", "0"]) == 0   # without --yes nothing is deleted
    assert count() == n_before and os.path.exists(stale)
    # Default age (6h): all of this was touched seconds ago, like a run in progress. Nothing may go.
    assert main(["--config", cfg.path, "cleanup", "--tmp", "--yes"]) == 0
    assert main(["--config", cfg.path, "cleanup", "--run-id", "a", "--tmp", "--yes"]) == 0
    assert count() == n_before and os.path.exists(stale)
    # (The stand-in reports every multipart upload as started in 2010, so the age rule for uploads cannot be tested
    # here; the upload is created only now.)
    sc.cl.create_multipart_upload(Bucket=sc.bucket, Key="s3stress/lake/tmp-dead-run-compact-hive/big.parquet")
    # Scoped to run "a", age check off: exactly a's copy and a's warp prefix. Not "a-2", not the unowned leftovers.
    assert main(["--config", cfg.path, "cleanup", "--run-id", "a", "--tmp", "--older-than", "0", "--yes"]) == 0
    assert tmp_names() == ["tmp-a-2-compact-hive", "tmp-dead-run-compact-hive"] and os.path.exists(stale)
    assert len(sc.cl.list_multipart_uploads(Bucket=sc.bucket).get("Uploads", [])) == 1
    # Unscoped, age check off: everything private goes, the shared lake area stays.
    assert main(["--config", cfg.path, "cleanup", "--tmp", "--older-than", "0", "--yes"]) == 0
    left = s3mod.list_keys(sc.cl, sc.bucket, "")
    assert tmp_names() == [] and not os.path.exists(stale)
    assert not sc.cl.list_multipart_uploads(Bucket=sc.bucket).get("Uploads")
    assert set(base_keys) <= set(left)                                     # shared data untouched

    # cleanup --all stays inside the scratch prefix
    assert main(["--config", cfg.path, "cleanup", "--all", "--yes"]) == 0
    assert s3mod.list_keys(sc.cl, sc.bucket, "") == []
    assert sorted(s3mod.list_keys(s3mod.source_reader(cfg), cfg.source.bucket, "", with_size=True)) == src_before
