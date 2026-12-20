import pytest

from s3stress import config, queries, s3 as s3mod
from s3stress.runner import load_plan


def test_config_rejects_same_source_and_scratch(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text('[s3]\n[s3.source]\nbucket="b"\nprefix="p"\n[s3.scratch]\nbucket="b"\nprefix="p"\n')
    with pytest.raises(config.ConfigError):
        config.load(str(p))


def test_config_requires_prefix(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text('[s3]\n[s3.source]\nbucket="a"\nprefix="p"\n[s3.scratch]\nbucket="b"\nprefix=""\n')
    with pytest.raises(config.ConfigError):
        config.load(str(p))


def test_guard_refuses_keys_outside_scratch_prefix(cfg):
    sc = s3mod.Scratch(cfg)
    for bad in ("other/key", "s3stressX/key", "s3stress/../escape", ""):
        with pytest.raises(s3mod.GuardError):
            sc.check(bad)
    with pytest.raises(s3mod.GuardError):
        sc.put("not-in-prefix", b"x")
    with pytest.raises(s3mod.GuardError):
        sc.delete_keys(["s3stress/ok", "elsewhere/no"])
    assert sc.check("s3stress/runs/x") == "s3stress/runs/x"


def test_digest_ignores_float_noise_but_not_values():
    assert queries.digest([(1, 0.1 + 0.2)]) == queries.digest([(1, 0.3)])
    assert queries.digest([(1, 0.3)]) != queries.digest([(1, 0.31)])
    assert queries.digest([(1,), (2,)]) != queries.digest([(2,), (1,)])


def test_plan_rejects_duplicate_step_ids(tmp_path):
    p = tmp_path / "p.toml"
    p.write_text('[[step]]\nscenario="raw.net"\n[[step]]\nscenario="raw.net"\n')
    with pytest.raises(ValueError):
        load_plan(str(p))


def test_shipped_plans_parse_and_name_real_scenarios():
    import glob
    import os
    from s3stress.scenarios import load_all
    reg = load_all()
    plans = glob.glob(os.path.join(os.path.dirname(__file__), "..", "plans", "*.toml"))
    assert plans
    for path in plans:
        for step in load_plan(path)["step"]:
            assert step["scenario"] in reg, (path, step["scenario"])


def test_hive_predicate_follows_the_partitioning():
    from s3stress import lake
    q = queries.Query("q", "t", "count(*)", "", [7, 9], {2, 3}, 86_400_000 * 10, 86_400_000 * 10 + 3_600_000)
    day = "1970-01-11"
    assert lake.hive_predicate(dict(period_days=1, group_key="pkt"), q) == [f"date BETWEEN DATE '{day}' AND DATE '{day}'", "pkt IN (2, 3)"]
    assert lake.hive_predicate(dict(period_days=1, group_key="ch"), q)[1] == "ch IN (7, 9)"
    assert lake.hive_predicate(dict(period_days=1, group_key=None), q) == [f"date BETWEEN DATE '{day}' AND DATE '{day}'"]
    assert lake.hive_predicate(dict(period_days=1, group_key="pg", groups={"2": 0, "3": 0}), q)[1] == "pg IN (0)"
    # a file spanning 7 days is filed under its first day, so the window must reach back 6 days
    assert lake.hive_predicate(dict(period_days=7, group_key=None), q) == [f"date BETWEEN DATE '1970-01-05' AND DATE '{day}'"]


def test_unknown_group_is_rejected():
    from s3stress import lake
    with pytest.raises(KeyError):
        lake.group_key("subsystem")
    assert lake.group_key("packets:10") == "pg" and lake.group_key("all") is None


def test_sampler_counts_cpu_and_memory():
    import time
    from s3stress.resources import Sampler, parse_bytes
    seen = []
    with Sampler(0.05, on_sample=seen.append, track_pg=False) as s:
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < 0.4:
            sum(i * i for i in range(10_000))
    r = s.summary()
    assert seen and r["resource_samples"] == len(seen)
    assert 0.2 < r["cpu_s"] < 2.0 and r["rss_peak_bytes"] > 0 and r["duration_s"] >= 0.4
    assert parse_bytes("32GB") == 32 * 2**30 and parse_bytes("512MB") == 512 * 2**20 and parse_bytes("") == 0


def test_host_cpu_comes_from_cpu_time_differences():
    import time
    from s3stress.resources import host_cpu, host_cpu_pct, PhaseMeter
    a = host_cpu()
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < 0.5:
        sum(i * i for i in range(10_000))
    pct = host_cpu_pct(a, host_cpu())
    assert 0 < pct <= 100
    m = PhaseMeter(track_pg=False)
    with m("busy"):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < 0.2:
            sum(i * i for i in range(10_000))
    with m("idle"):
        time.sleep(0.2)
    rows = {r["phase"]: r for r in m.rows()}
    assert rows["busy"]["cpu_s"] > 0.1 > rows["idle"]["cpu_s"] and rows["busy"]["n"] == 1


def test_scratch_need_is_about_twice_the_dataset():
    from s3stress.preflight import scratch_need_gb
    assert 190 < scratch_need_gb(100, 270) < 260
