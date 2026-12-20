"""Command line: s3stress <command>. See docs/RUNBOOK.md."""
import argparse
import json
import os
import sys

from . import config as cfgmod


def main(argv=None):
    ap = argparse.ArgumentParser(prog="s3stress", description=__doc__)
    ap.add_argument("--config", default=None, help="config file (default: config.toml or $S3STRESS_CONFIG)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("preflight", help="check credentials, both buckets, guard rails and DuckDB before a run")
    g = sub.add_parser("generate", help="STEP 1: write the synthetic dataset to the source bucket (resumable)")
    g.add_argument("--days", type=int, default=None, help="days to generate (default: [dataset] days)")
    g.add_argument("--workers", type=int, default=None, help="parallel processes (default: all cores)")
    r = sub.add_parser("run", help="STEP 2: run a test plan (resumable; finished steps are skipped)")
    r.add_argument("plan")
    r.add_argument("--run-id", default=None, help="resume or name a run (default: <plan>-<client>-<time>)")
    r.add_argument("--only", nargs="*", help="run only these step ids")
    r.add_argument("--redo", nargs="*", help="re-run these step ids even if done")
    sub.add_parser("scenarios", help="list the scenarios a plan can use")
    st = sub.add_parser("status", help="show the steps of a run")
    st.add_argument("run_id", nargs="?")
    rp = sub.add_parser("report", help="write report.md and report.html for one or more runs")
    rp.add_argument("run_ids", nargs="+", help="run ids; give several (for example a VM run and a laptop run) to compare")
    rp.add_argument("--out", default=None)
    pb = sub.add_parser("publish", help="copy a run's results to the scratch bucket so another client can fetch them")
    pb.add_argument("run_id")
    ft = sub.add_parser("fetch", help="download a published run's results from the scratch bucket")
    ft.add_argument("run_id")
    c = sub.add_parser("cleanup", help="delete scratch data: one run's objects, or the shared lake copies")
    c.add_argument("--run-id", default=None)
    c.add_argument("--lake", action="store_true", help="delete the shared staged dataset copies and layouts")
    c.add_argument("--tmp", action="store_true", help="delete what crashed or killed runs left behind: every private "
                   "lake/tmp-* copy, their catalogs, and unfinished multipart uploads")
    c.add_argument("--older-than", default="6h", help="with --tmp or --run-id: only remove private copies idle at least "
                   "this long (default 6h; e.g. 30m, 2d; 0 = no age check). Protects runs still in progress")
    c.add_argument("--all", action="store_true", help="delete everything under the scratch prefix")
    c.add_argument("--yes", action="store_true", help="actually delete (without it, only counts are shown)")
    a = ap.parse_args(argv)

    if a.cmd == "scenarios":
        from .scenarios import load_all
        for name, fn in sorted(load_all().items()):
            print(f"{name:<18} {fn.scenario_doc}")
        return 0
    try:
        cfg = cfgmod.load(a.config)
    except cfgmod.ConfigError as e:
        print(f"config error: {e}", file=sys.stderr)
        return 2

    if a.cmd == "preflight":
        from .preflight import preflight
        return 0 if preflight(cfg) else 1
    if a.cmd == "generate":
        from .generate import generate
        generate(cfg, days=a.days, workers=a.workers)
        return 0
    if a.cmd == "run":
        from .runner import run_plan
        _, failed = run_plan(cfg, a.plan, run_id=a.run_id, only=a.only, redo=a.redo)
        return 1 if failed else 0
    if a.cmd == "status":
        runs = sorted(os.listdir(cfg.results_dir)) if os.path.isdir(cfg.results_dir) else []
        if not a.run_id:
            print("\n".join(runs) or "no runs yet")
            return 0
        with open(os.path.join(cfg.results_dir, a.run_id, "state.json")) as f:
            st_ = json.load(f)
        print(f"run {st_['run_id']}  plan {st_.get('plan')}  client {st_.get('client')}")
        for sid, s in st_["steps"].items():
            print(f"  {s.get('status', '?'):<12} {sid:<28} {s.get('seconds', '')!s:>8} s  {s.get('error', '')}")
        return 0
    if a.cmd == "report":
        from .report import report
        print(report(cfg, a.run_ids, a.out))
        return 0
    if a.cmd in ("publish", "fetch"):
        from .report import fetch, publish
        print((publish if a.cmd == "publish" else fetch)(cfg, a.run_id))
        return 0
    if a.cmd == "cleanup":
        from .cleanup import cleanup
        if not (a.all or a.lake or a.run_id or a.tmp):
            print("choose --run-id ID, --tmp, --lake or --all", file=sys.stderr)
            return 2
        cleanup(cfg, run_id=a.run_id, tmp=a.tmp, lake_area=a.lake, everything=a.all, yes=a.yes, older_than=a.older_than)
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
