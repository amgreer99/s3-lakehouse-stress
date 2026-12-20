"""Layers 2 and 3a: the same data found four ways, and what happens as the files get smaller.

  layout.stage     Copy N days of the source dataset into the shared lake area (server-side copy).
  layout.variant   Re-cut staged days into smaller files (the small-file problem on purpose) or one big file a day.
  layout.build     Build layout metadata (index, DuckLake catalog, Iceberg metadata) over a variant.
  layout.query     Run the query set against each layout: wall time, planning time, S3 requests, bytes read.
                   Hive is read three ways: with path predicates over a glob of the tree ("hive"), with no path
                   predicates ("hive_naive", opt in), and with computed paths ("hive_direct": the client builds
                   the directory names from the key scheme and never walks the tree).
                   "scheme" goes one step further: exact object keys from a fixed naming rule, so no LIST at all.

layout.query only reads. It can run from any client (the VM, a laptop) against what another client built.
"""
import time

from .. import lake, queries
from .. import s3 as s3mod
from . import scenario


@scenario("layout.stage", "Copy days of the source dataset into the shared lake area (base variant)")
def stage(run, p):
    lake.stage(run, int(p.get("days", 1)))


@scenario("layout.variant", "Re-cut staged days under a partitioning strategy (channel grouping x time span per file)")
def variant(run, p):
    group = p.get("group", "packet" if p.get("by_packet", True) else "all")
    lake.make_variant(run, p["variant"], int(p.get("days", 1)), chunk_minutes=int(p.get("chunk_minutes", 1440)),
                      group=group, period_days=int(p.get("period_days", 1)), workers=p.get("workers"),
                      profile=p["_profile"])


@scenario("layout.build", "Build layout metadata over a variant (index file, DuckLake catalog, Iceberg metadata)")
def build(run, p):
    for v in _variants(p):
        for layout in p.get("layouts", lake.LAYOUTS):
            lake.build_layout(run, v, layout)


def _variants(p):
    v = p.get("variants") or [p.get("variant", "base")]
    return v if isinstance(v, list) else [v]


@scenario("layout.query", "Query each layout: wall time, planning time, S3 requests and bytes (read only)")
def query(run, p):
    cfg = run.cfg
    sc = s3mod.Scratch(cfg)
    repeats = int(p.get("repeats", 3))
    layouts = list(p.get("layouts", lake.READ_LAYOUTS))
    for v in _variants(p):
        meta = lake.variant_meta(sc, v)
        days = lake.variant_days(sc, v)
        n_files = sum(len(d["files"]) for d in days)
        qs = queries.build(sc, lake.vroot(sc, v), days, p.get("queries"), int(p.get("rollup_days", 30)))
        seen = {}
        modes = [(l, "") for l in layouts] + ([("hive", "naive")] if p.get("hive_naive") and "hive" in layouts else []) \
            + ([("hive", "direct")] if p.get("hive_direct", True) and "hive" in layouts else [])
        for layout, how in modes:
            naive, direct = how == "naive", how == "direct"
            name = f"hive_{how}" if how else layout
            n_days = queries.span_days(days)
            common = dict(variant=v, layout=name, n_files=n_files, chunk_minutes=meta["chunk_minutes"], days=n_days,
                          group=meta["group"], period_days=meta["period_days"])
            try:
                for mode in (["cold", "warm"] if p.get("warm", True) else ["cold"]):
                    r = lake.Reader(cfg, v, layout, profile=p["_profile"], cold=(mode == "cold"))
                    o = r.open()
                    run.record(op="open", mode=mode, **common, **o)
                    for q in qs:
                        if naive and q.id in p.get("naive_skip", ["q7_count_all", "q5_day_scan", "q3_rollup"]):
                            continue
                        if (direct or layout == "scheme") and q.t0_ms is None:   # nothing to compute a path from
                            continue
                        reps = repeats if mode == "cold" else 2      # warm: run twice, keep the second
                        for i in range(reps):
                            t0 = time.perf_counter()
                            try:
                                rows, m = r.run(q, naive=naive, direct=direct)
                            except Exception as e:
                                run.record(op="query", mode=mode, query=q.id, repeat=i, **common,
                                           error=f"{type(e).__name__}: {str(e)[:300]}", wall_s=time.perf_counter() - t0)
                                run.log(f"  {v} {name} {q.id}: ERROR {type(e).__name__}: {str(e)[:160]}")
                                break
                            if mode == "warm" and i == 0:
                                continue
                            dg = queries.digest(rows)
                            seen.setdefault(q.id, {})[name] = dg
                            run.record(op="query", mode=mode, query=q.id, title=q.title, repeat=i, **common,
                                       result_rows=len(rows), result_digest=dg, **m)
                        else:
                            if mode == "cold":
                                run.log(f"  {v:<10} {name:<10} {q.id:<15} {m['wall_s'] * 1000:>9.1f} ms  "
                                        f"{m.get('http_requests', 0):>6} requests  {m.get('http_bytes_in', 0) / 1e6:>8.2f} MB")
                    r.close()
            except Exception as e:
                run.record(op="layout_error", **common, error=f"{type(e).__name__}: {str(e)[:300]}")
                run.log(f"  {v} {name}: ERROR {type(e).__name__}: {str(e)[:200]}")
        for qid, d in seen.items():                # correct before fast: every layout must return the same answer
            agree = len(set(d.values())) == 1
            run.record(op="agreement", variant=v, query=qid, agree=agree, digests=d)
            if not agree:
                run.log(f"  WARNING {v} {qid}: layouts disagree {d}. Do not trust timings for this query.")
