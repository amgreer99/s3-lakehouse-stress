"""How compute and the catalog scale: more query workers on one machine, and more days of data in a catalog.

  layout.workers   N query workers at once (separate processes, each its own DuckDB) against a layout: queries per
                   second, latency, CPU seconds per query, memory, and what the catalog server spent. READ ONLY.
  layout.growth    Add a variant's files to each layout one day at a time and record the size of the catalog
                   (index file, DuckLake catalog, Iceberg metadata) after every day. Writes only private scratch
                   metadata; the data files and the built layouts are not touched.

Both answer sizing questions: how many cores and how much memory a query host needs for a kind of query at a level
of concurrency, and how large the catalog becomes per day of data under each partitioning strategy.
"""
import dataclasses
import json
import os
import queue as queue_mod
import time

from .. import duck, lake, queries
from .. import s3 as s3mod
from ..resources import Sampler, parse_bytes
from ..results import percentiles
from . import scenario
from .layouts import _variants
from .maintenance import _drop_catalogs


# ---------------------------------------------------------------- layout.workers

def _query_worker(cfg, variant, layout, profile, query_ids, rollup_days, rounds, wid, barrier, out):
    """One query client. Opens its reader, waits for every other worker, then runs the query set `rounds` times."""
    res = dict(wid=wid, rows=[], error=None)
    r = None
    try:
        sc = s3mod.Scratch(cfg)
        days = lake.variant_days(sc, variant)
        qs = queries.build(sc, lake.vroot(sc, variant), days, query_ids, rollup_days)
        r = lake.Reader(cfg, variant, layout, profile=profile, cold=True)
        r.open()
        barrier.wait(timeout=900)
        for i in range(rounds):
            for q in qs[wid % len(qs):] + qs[:wid % len(qs)]:      # workers start at different queries
                rows, m = r.run(q)
                res["rows"].append(dict(query=q.id, round=i, wall_s=m["wall_s"], cpu_s=m.get("cpu_s", 0.0),
                                        peak_buffer_bytes=m.get("peak_buffer_bytes", 0),
                                        peak_temp_bytes=m.get("peak_temp_bytes", 0),
                                        http_requests=m.get("http_requests", 0), http_bytes_in=m.get("http_bytes_in", 0),
                                        digest=queries.digest(rows)))
    except Exception as e:
        res["error"] = f"{type(e).__name__}: {str(e)[:300]}"
        try:
            barrier.abort()
        except Exception:
            pass
    finally:
        if r is not None:
            r.close()
        out.put(res)


def _run_level(cfg, variant, layout, profile, query_ids, rollup_days, rounds, workers, interval):
    barrier = lake.CTX.Barrier(workers + 1)
    out = lake.CTX.Queue()
    procs = [lake.CTX.Process(target=_query_worker, args=(cfg, variant, layout, profile, query_ids, rollup_days, rounds,
                                                         w, barrier, out)) for w in range(workers)]
    for p in procs:
        p.start()
    results, err = [], None
    try:
        barrier.wait(timeout=900)          # every worker has opened its reader; the clock starts here
    except Exception as e:
        err = f"workers did not all start: {type(e).__name__}"
    sampler = Sampler(interval, children_only=True)      # the workers only, not the idle parent
    with sampler:
        while len(results) < workers:
            try:
                results.append(out.get(timeout=5))
            except queue_mod.Empty:
                if not any(p.is_alive() for p in procs):
                    break
    for p in procs:
        p.join(timeout=30)
        if p.is_alive():
            p.kill()
    return results, sampler.summary(), err


@scenario("layout.workers", "Several query workers at once on this machine: throughput, latency, CPU and memory per level")
def workers(run, p):
    cfg = run.cfg
    sc = s3mod.Scratch(cfg)
    prof = p["_profile"]
    host_threads = prof.threads or prof.cpus or os.cpu_count() or 1
    levels = [int(w) for w in p.get("workers", [1, 2, 4, 8])]
    budgets = [int(t) for t in p.get("threads", [host_threads])]     # DuckDB threads shared by all workers of a level
    rounds = int(p.get("rounds", 3))
    qids = p.get("queries", ["q1_point_1h", "q2_multi_1h", "q3_rollup", "q4_asof", "q6_packet_week"])
    mem = parse_bytes(prof.memory_limit)
    for v in _variants(p):
        meta = lake.variant_meta(sc, v)
        for layout in p.get("layouts", lake.READ_LAYOUTS):
            reference = {}
            for budget in budgets:
                for w in levels:
                    per = max(1, budget // w)
                    wp = dataclasses.replace(prof, threads=per, memory_limit=f"{max(1, mem // w // 2**20)}MB" if mem else "")
                    common = dict(variant=v, layout=layout, group=meta["group"], period_days=meta["period_days"],
                                  chunk_minutes=meta["chunk_minutes"], workers=w, threads_budget=budget,
                                  threads_per_worker=per, rounds=rounds)
                    results, res, err = _run_level(cfg, v, layout, wp, qids, int(p.get("rollup_days", 30)), rounds, w,
                                                   float(p.get("sample_interval_s", 0.5)))
                    rows = [dict(x, wid=r_["wid"]) for r_ in results for x in r_["rows"]]
                    errors = [r_["error"] for r_ in results if r_["error"]] + ([err] if err else [])
                    if len(results) < w:
                        errors.append(f"{w - len(results)} worker(s) died without reporting")
                    agree = True
                    for x in rows:                              # every worker must see the same answers at every level
                        agree &= reference.setdefault(x["query"], x["digest"]) == x["digest"]
                    n = len(rows)
                    rec = dict(op="workers_level", **common, queries_done=n, queries_per_s=n / res["duration_s"] if n else 0.0,
                               cpu_s_per_query=res["cpu_s"] / n if n else None, agree=agree,
                               http_requests=sum(x["http_requests"] for x in rows),
                               http_bytes_in=sum(x["http_bytes_in"] for x in rows), **res)
                    if n:
                        rec.update(percentiles([x["wall_s"] for x in rows]))
                    if errors:
                        rec["error"] = "; ".join(errors)[:500]
                    run.record(**rec)
                    for qid in sorted({x["query"] for x in rows}):
                        qr = [x for x in rows if x["query"] == qid]
                        run.record(op="workers_query", **common, query=qid, n=len(qr),
                                   query_cpu_s=sum(x["cpu_s"] for x in qr) / len(qr),
                                   peak_buffer_bytes=max(x["peak_buffer_bytes"] for x in qr),
                                   peak_temp_bytes=max(x["peak_temp_bytes"] for x in qr),
                                   **percentiles([x["wall_s"] for x in qr]))
                    run.log(f"  {v:<10} {layout:<9} {w:>2} workers x {per} threads: {rec['queries_per_s']:>7.2f} queries/s, "
                            f"{res['cores_used']:.1f} cores busy, peak memory {res['rss_peak_bytes'] / 2**20:,.0f} MiB"
                            + (f"  ERRORS: {rec['error'][:120]}" if errors else "")
                            + ("" if agree else "  WARNING: workers returned different answers"))


# ---------------------------------------------------------------- layout.growth

def _ducklake_detail(con, cfg, name):
    """Row counts of the catalog tables that grow with the data. Best effort: table names move between versions."""
    out = {}
    prefix = f'__ducklake_metadata_lake."{lake.ducklake_schema(name)}"' if cfg.ducklake_postgres else "__ducklake_metadata_lake"
    for col, tbl in (("catalog_file_rows", "ducklake_data_file"), ("catalog_stat_rows", "ducklake_file_column_stats"),
                     ("catalog_snapshots", "ducklake_snapshot")):
        try:
            out[col] = int(con.execute(f"SELECT count(*) FROM {prefix}.{tbl}").fetchall()[0][0])
        except Exception:
            pass
    return out


@scenario("layout.growth", "Catalog size after each day of data, per layout and partitioning strategy")
def growth(run, p):
    cfg = run.cfg
    sc = s3mod.Scratch(cfg)
    step_days = max(1, int(p.get("step_days", 1)))
    batch = int(p.get("batch", 2000))
    for v in _variants(p):
        meta = lake.variant_meta(sc, v)
        by_day = lake.variant_days(sc, v)[:int(p.get("days", 10**9))]
        chunks = []                                         # (days so far, files added in this step)
        for i in range(0, len(by_day), step_days):
            part = by_day[i:i + step_days]
            chunks.append((queries.span_days(by_day[:i + len(part)]), [dict(f, date=d["date"]) for d in part for f in d["files"]]))
        for layout in p.get("layouts", lake.LAYOUTS):
            tmp = f"tmp-{run.run_id}-growth-{layout}-{v}"
            root = lake.vroot(sc, tmp)
            common = dict(variant=v, layout=layout, group=meta["group"], period_days=meta["period_days"],
                          chunk_minutes=meta["chunk_minutes"])
            con = tbl = None
            try:
                sc.delete_prefix(root + "/")
                lake.claim(sc, root)
                _drop_catalogs(cfg, tmp, layout)
                if layout == "ducklake":
                    con = duck.connect(cfg, extensions=("httpfs", "ducklake"))
                    lake.attach_ducklake(con, cfg, sc, tmp)
                    first = chunks[0][1][0]["key"]
                    con.execute(f"CREATE TABLE lake.telemetry AS SELECT {lake.COLUMNS} FROM "
                                f"read_parquet('s3://{sc.bucket}/{first}') LIMIT 0")
                elif layout == "iceberg":
                    cat = lake.iceberg_catalog(cfg, sc, tmp)
                    cat.create_namespace("lake")
                    tbl = lake.iceberg_new_table(cat, sc, meta, chunks[0][1][0]["key"])
                seen = []
                for days, files in chunks:
                    seen += files
                    urls = [f"s3://{sc.bucket}/{f['key']}" for f in files]
                    t0 = time.perf_counter()
                    rec = dict(op="catalog_growth", **common, days=days, n_files=len(seen),
                               data_bytes=sum(f["bytes"] for f in seen), rows=sum(f["rows"] for f in seen))
                    if layout == "hive":
                        rec.update(metadata_bytes=0, metadata_objects=0)
                    elif layout == "index":
                        rec.update(metadata_bytes=len(lake.index_bytes(sc, seen)), metadata_objects=1)
                    elif layout == "ducklake":
                        for i in range(0, len(urls), batch):
                            paths = ", ".join(f"'{u}'" for u in urls[i:i + batch])
                            con.execute(f"CALL ducklake_add_data_files('lake', 'telemetry', [{paths}])")
                        rec.update(metadata_bytes=lake.ducklake_bytes(con, cfg, tmp), metadata_objects=1,
                                   catalog=lake.ducklake_kind(cfg), **_ducklake_detail(con, cfg, tmp))
                    elif layout == "iceberg":
                        for i in range(0, len(urls), batch):
                            tbl.add_files(urls[i:i + batch], check_duplicate_files=False)
                        objs = sc.list(f"{root}/_iceberg/", with_size=True)
                        rec.update(metadata_bytes=sum(s for _, s in objs), metadata_objects=len(objs),
                                   catalog_snapshots=len(tbl.metadata.snapshots))
                    rec["add_s"] = time.perf_counter() - t0
                    run.record(**rec)
                last = rec
                run.log(f"  {v:<10} {layout:<9} {last['days']:>4} days, {last['n_files']:>8,} files: metadata "
                        f"{last['metadata_bytes']:>12,} bytes ({last['metadata_bytes'] / max(1, last['n_files']):,.0f} per file)")
            except Exception as e:
                run.record(op="catalog_growth_error", **common, error=f"{type(e).__name__}: {str(e)[:300]}")
                run.log(f"  {v} {layout}: ERROR {type(e).__name__}: {str(e)[:200]}")
            finally:
                if con is not None:
                    try:
                        con.execute("DETACH lake")
                    except Exception:
                        pass
                    con.close()
                sc.delete_prefix(root + "/")
                _drop_catalogs(cfg, tmp, layout)
