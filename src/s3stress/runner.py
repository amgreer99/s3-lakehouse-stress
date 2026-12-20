"""Runs a plan: an ordered list of steps, each one scenario with parameters. Finished steps are skipped on restart."""
import os
import shutil
import time
import tomllib
import traceback

import psutil

from . import lake
from .pgstats import PgStats
from .resources import Sampler
from .results import Run, collect, host_info, now
from .scenarios import load_all


def load_plan(path):
    with open(path, "rb") as f:
        plan = tomllib.load(f)
    steps = plan.get("step", [])
    seen = set()
    for i, s in enumerate(steps):
        if "scenario" not in s:
            raise ValueError(f"{path}: step {i + 1} has no scenario")
        s.setdefault("id", s["scenario"])
        if s["id"] in seen:
            raise ValueError(f"{path}: duplicate step id {s['id']!r}; give repeated scenarios distinct ids")
        seen.add(s["id"])
    return plan


def apply_profile(profile):
    """Pin this process (and the load workers it starts) to the profile's core count where the OS allows it."""
    proc = psutil.Process()
    if profile.cpus and hasattr(proc, "cpu_affinity"):
        allowed = sorted(proc.cpu_affinity())
        proc.cpu_affinity(allowed[:profile.cpus])
        return True
    return not profile.cpus


def run_plan(cfg, plan_path, run_id=None, only=None, redo=None):
    plan = load_plan(plan_path)
    reg = load_all()
    name = plan.get("name", os.path.splitext(os.path.basename(plan_path))[0])
    run_id = run_id or f"{name}-{cfg.client_label}-{time.strftime('%Y%m%d-%H%M%S')}"
    run = Run(cfg, run_id)
    lake.OWNER[0] = run_id            # private copies and catalogs made from here on carry this run id
    run.state.update(plan=name, plan_path=plan_path, client=cfg.client_label, host=host_info(),
                     endpoint=cfg.endpoint_url or "aws", source=cfg.source.url(), scratch=cfg.scratch.url())
    run.save_state()
    run.log(f"run {run_id}: plan {name}, client {cfg.client_label}, {len(plan.get('step', []))} steps")
    all_affinity = psutil.Process().cpu_affinity() if hasattr(psutil.Process(), "cpu_affinity") else None
    failed = 0
    pg = PgStats(cfg)
    min_free = float(cfg.limits.get("work_dir_min_free_gb", 5))
    for step in plan.get("step", []):
        sid, scen = step["id"], step["scenario"]
        if only and sid not in only:
            continue
        if scen not in reg:
            raise ValueError(f"unknown scenario {scen!r}; have {sorted(reg)}")
        if run.step_status(sid) == "done" and not (redo and sid in redo):
            run.log(f"step {sid}: already done, skipping")
            continue
        prof = cfg.profile(step.get("profile", plan.get("profile", "full")))
        pinned = apply_profile(prof)
        run.ctx = dict(step=sid, scenario=scen, profile=prof.name, client=cfg.client_label,
                       host=run.state["host"]["host"], profile_threads=prof.threads, profile_memory=prof.memory_limit,
                       profile_pinned=pinned)
        run.drop_step_records(sid)
        run.set_step(sid, status="running", started=now(), scenario=scen, profile=prof.name)
        run.log(f"step {sid}: {reg[scen].scenario_doc} [profile {prof.name}]")
        t0 = time.time()
        interval = float(step.get("sample_interval_s", cfg.limits.get("sample_interval_s", 1.0)))
        sampler = Sampler(interval, on_sample=lambda s: run.record(op="resource_sample", **s), work_dir=cfg.work_dir)
        pg0 = pg.snapshot()
        try:
            free = shutil.disk_usage(cfg.work_dir).free / 2**30
            if free < min_free:
                raise RuntimeError(f"only {free:.1f} GiB free in {cfg.work_dir}; this step needs room for DuckDB spill, "
                                   f"catalog files and results ([limits] work_dir_min_free_gb = {min_free:g})")
            with sampler:
                reg[scen](run, {**step, "_profile": prof})
            run.set_step(sid, status="done", finished=now(), seconds=round(time.time() - t0, 1))
            run.log(f"step {sid}: done in {time.time() - t0:.0f} s")
        except KeyboardInterrupt:
            run.set_step(sid, status="interrupted", finished=now())
            raise
        except Exception as e:
            failed += 1
            run.set_step(sid, status="failed", finished=now(), error=f"{type(e).__name__}: {e}")
            run.log(f"step {sid}: FAILED {type(e).__name__}: {e}\n{traceback.format_exc()}")
            if step.get("required") or plan.get("stop_on_failure"):
                break
        finally:
            try:                  # what the step cost this machine, whether it finished or not
                run.record(op="step_resources", status=run.step_status(sid), **sampler.summary(),
                           **PgStats.delta(pg0, pg.snapshot()))
            except Exception as e:
                run.log(f"step {sid}: could not summarise resource use: {e}")
            if all_affinity is not None:
                psutil.Process().cpu_affinity(all_affinity)
    pg.close()
    collect(run.dir)
    run.log(f"run {run_id}: finished, {failed} step(s) failed. Results in {run.dir}")
    return run, failed
