"""Layer 3b: maintenance. What does it cost to dig out of the small-file problem, and what do readers see meanwhile?

  maint.compact   Take a small-file variant, compact it back to one file per day and packet under each layout,
                  with a reader querying the whole time. Records duration, storage before / at peak / after cleanup,
                  wrong or failed reads during the rewrite, and query cost before and after.
  maint.commits   Many small commits in a row under each layout: how commit time and metadata grow.

Both work on private copies under lake/tmp-<run id>-..., deleted at the end. The shared lake area is never changed.
"""
import concurrent.futures as cf
import io
import json
import threading
import time

import pyarrow as pa
import pyarrow.parquet as pq

from .. import dataset as ds
from .. import duck, lake, queries
from .. import s3 as s3mod
from ..results import percentiles
from . import scenario


def _clone(run, sc, src_variant, tmp, days):
    """Server-side copy of the first `days` days of a variant into a private variant."""
    meta = lake.variant_meta(sc, src_variant)
    src_root, root = lake.vroot(sc, src_variant), lake.vroot(sc, tmp)
    sc.delete_prefix(root + "/")
    lake.claim(sc, root)
    sc.put(f"{root}/_variant.json", json.dumps(dict(meta, variant=tmp)))
    sc.cl.copy({"Bucket": sc.bucket, "Key": f"{src_root}/dictionary.parquet"}, sc.bucket, sc.check(f"{root}/dictionary.parquet"))
    t0 = time.perf_counter()
    n = 0
    for d in lake.variant_days(sc, src_variant)[:days]:
        def one(f):
            key = root + f["key"][len(src_root):]
            sc.cl.copy({"Bucket": sc.bucket, "Key": f["key"]}, sc.bucket, sc.check(key))
            return dict(f, key=key)
        with cf.ThreadPoolExecutor(32) as ex:
            files = list(ex.map(one, d["files"]))
        sc.put(f"{root}/_days/date={d['date']}.json", json.dumps(dict(date=d["date"], files=files)))
        n += len(files)
    dt = time.perf_counter() - t0
    run.record(op="clone", variant=src_variant, n_files=n, duration_s=dt, ops_per_s=n / dt if dt else 0.0)
    return root


def _drop_catalogs(cfg, tmp, layout):
    """Remove a private variant's local catalog files (and its Postgres schema, when DuckLake uses Postgres)."""
    import os
    try:
        if layout == "ducklake":
            lake.ducklake_drop(cfg, tmp)
    except Exception:
        pass
    path = os.path.join(cfg.work_dir, "catalogs", tmp + "-iceberg.db")
    if os.path.exists(path):
        os.remove(path)


def _storage(sc, root):
    objs = sc.list(root + "/", with_size=True)
    data = [(k, s) for k, s in objs if k.startswith(root + "/telemetry/") or "/_ducklake_data/" in k
            or "/_iceberg/lake/telemetry/data/" in k]
    return dict(objects=len(objs), bytes=sum(s for _, s in objs), data_objects=len(data), data_bytes=sum(s for _, s in data))


class _Watcher(threading.Thread):
    """Counts one channel-day over and over while maintenance runs. A wrong count means a reader saw a torn state."""

    def __init__(self, fn, expected):
        super().__init__(daemon=True)
        self.fn, self.expected = fn, expected
        self.stop_flag = threading.Event()
        self.lat, self.errors, self.wrong, self.first_error = [], 0, 0, None

    def run(self):
        while not self.stop_flag.is_set():
            t0 = time.perf_counter()
            try:
                n = self.fn()
                self.lat.append(time.perf_counter() - t0)
                if n != self.expected:
                    self.wrong += 1
            except Exception as e:
                self.errors += 1
                self.first_error = self.first_error or " ".join(f"{type(e).__name__}: {e}".split())[:220]
            time.sleep(0.05)

    def summary(self):
        return dict(reads_ok=len(self.lat), reads_failed=self.errors, reads_wrong=self.wrong,
                    first_error=self.first_error, **percentiles(self.lat))


def _groups(files):
    """Small files grouped by the directory they sit in (one day of one packet, channel or packet group)."""
    g = {}
    for f in files:
        g.setdefault(f["key"].rsplit("/", 1)[0], []).append(f)
    return g


def _merge_group(con, sc, directory, files, name="compacted-0000.parquet"):
    """Rewrite one directory's small files as a single sorted file. Returns its key and statistics."""
    key = f"{directory}/{name}"
    srcs = ", ".join(f"'s3://{sc.bucket}/{f['key']}'" for f in files)
    con.execute(f"""COPY (SELECT {lake.COLUMNS} FROM read_parquet([{srcs}]) ORDER BY channel_id, scet)
                    TO 's3://{sc.bucket}/{sc.check(key)}'
                    (FORMAT parquet, COMPRESSION zstd, PARQUET_VERSION v2, ROW_GROUP_SIZE {ds.ROW_GROUP})""")
    return dict(key=key, pkt=files[0].get("pkt"), gid=files[0].get("gid", files[0].get("pkt")), date=files[0]["date"],
                bytes=sc.cl.head_object(Bucket=sc.bucket, Key=key)["ContentLength"],
                rows=sum(f["rows"] for f in files), min_channel=min(f["min_channel"] for f in files),
                max_channel=max(f["max_channel"] for f in files), min_scet_ms=min(f["min_scet_ms"] for f in files),
                max_scet_ms=max(f["max_scet_ms"] for f in files))


def _write_days(sc, root, files):
    by = {}
    for f in files:
        by.setdefault(f["date"], []).append({k: v for k, v in f.items() if k != "date"})
    for date, fs in by.items():
        sc.put(f"{root}/_days/date={date}.json", json.dumps(dict(date=date, files=fs)))


@scenario("maint.compact", "Compact a small-file variant under each layout while a reader keeps querying")
def compact(run, p):
    cfg = run.cfg
    sc = s3mod.Scratch(cfg)
    src_variant, days = p.get("variant", "10min_pkt"), int(p.get("days", 1))
    prof = p["_profile"]
    for layout in p.get("layouts", lake.LAYOUTS):
        tmp = f"tmp-{run.run_id}-compact-{layout}"
        common = dict(variant=src_variant, layout=layout, days=days)
        try:
            root = _clone(run, sc, src_variant, tmp, days)
            files = lake.variant_files(sc, tmp)
            lake.build_layout(run, tmp, layout)
            qs = queries.build(sc, root, lake.variant_days(sc, tmp), p.get("queries", ["q1_point_1h", "q4_asof", "q5_day_scan"]))
            before = _storage(sc, root)
            run.record(op="storage", phase="before", **common, **before)

            def measure(phase):
                r = lake.Reader(cfg, tmp, layout, profile=prof)
                r.open()
                for q in qs:
                    rows, m = r.run(q)
                    run.record(op="query", phase=phase, query=q.id, **common, result_rows=len(rows),
                               result_digest=queries.digest(rows), **m)
                r.close()
            if layout != "ducklake":
                measure("before")

            # The watcher counts one channel over the copied days through the layout's own access path.
            day0 = min(f["min_scet_ms"] for f in files) // 86_400_000 * 86_400_000
            wq = queries.Query("watch", "watch", "count(*)", "", [qs[0].channels[0]], qs[0].packets, day0,
                               day0 + days * 86_400_000)
            expected = None
            con = cat = tbl = None
            if layout == "ducklake":
                # A DuckDB-file catalog admits one client process, so the watcher shares the writer's process.
                con = duck.connect(cfg, profile=prof, extensions=("httpfs", "ducklake"))
                lake.attach_ducklake(con, cfg, sc, tmp)
                for q in qs:
                    rows, m = duck.timed(con, q.sql("lake.telemetry", q.where))
                    run.record(op="query", phase="before", query=q.id, **common, result_rows=len(rows),
                               result_digest=queries.digest(rows), **m)
                wcur = con.cursor()
                watch = lambda: wcur.execute(wq.sql("lake.telemetry", wq.where)).fetchall()[0][0]   # noqa: E731
            else:
                wr = lake.Reader(cfg, tmp, layout, profile=prof)
                wr.open()
                if layout == "iceberg":
                    cat = lake.iceberg_catalog(cfg, sc, tmp)
                    tbl = cat.load_table("lake.telemetry")

                    def watch():
                        loc = cat.load_table("lake.telemetry").metadata_location
                        return wr.con.execute(wq.sql(f"iceberg_scan('{loc}')", wq.where)).fetchall()[0][0]
                else:
                    watch = lambda: wr.run(wq)[0][0][0]                                          # noqa: E731
                con = duck.connect(cfg, profile=prof)
            expected = watch()
            w = _Watcher(watch, expected)
            w.start()
            t0 = time.perf_counter()
            note = ""
            try:
                if layout in ("hive", "index"):
                    new = []
                    for directory, fs in sorted(_groups(files).items()):
                        new.append(_merge_group(con, sc, directory, fs))
                        if layout == "hive":            # no catalog: nothing can make the swap atomic
                            sc.delete_keys([f["key"] for f in fs])
                    if layout == "index":               # one PUT of the new index is the commit; then delete
                        _write_days(sc, root, new)
                        lake.build_layout(run, tmp, "index")
                        peak = _storage(sc, root)
                        sc.delete_keys([f["key"] for f in files])
                    else:
                        peak = None
                        _write_days(sc, root, new)
                    note = "rewrite with DuckDB, one file per day and packet"
                elif layout == "ducklake":
                    lake.ducklake_maintain(con, cfg, sc, tmp, "merge")
                    peak = _storage(sc, root)
                    note = "ducklake_merge_adjacent_files on this table only (files merge up to the target file size)"
                elif layout == "iceberg":
                    from pyiceberg.expressions import And, GreaterThanOrEqual, LessThan, LessThanOrEqual
                    for _, fs in sorted(_groups(files).items()):
                        d0 = min(f["min_scet_ms"] for f in fs) // 86_400_000 * 86_400_000
                        iso = lambda ms: time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(ms / 1000))   # noqa: E731
                        lo, hi = min(f["min_channel"] for f in fs), max(f["max_channel"] for f in fs)
                        flt = And(GreaterThanOrEqual("channel_id", lo), LessThanOrEqual("channel_id", hi),
                                  GreaterThanOrEqual("scet", iso(d0)), LessThan("scet", iso(d0 + 86_400_000)))
                        part = tbl.scan(row_filter=flt).to_arrow().sort_by([("channel_id", "ascending"), ("scet", "ascending")])
                        tbl.overwrite(part, overwrite_filter=flt)
                    sc.put(f"{root}/_iceberg/latest.json", json.dumps(dict(metadata_location=tbl.metadata_location)))
                    peak = _storage(sc, root)
                    note = ("rewrite with PyIceberg overwrite, one commit per day and packet (PyIceberg has no native "
                            "compaction; production Iceberg would use Spark or Trino rewrite_data_files)")
            finally:
                dt = time.perf_counter() - t0
                w.stop_flag.set()
                w.join(timeout=120)
            run.record(op="compact", **common, duration_s=dt, files_before=len(files), note=note, expected_rows=expected,
                       **w.summary())
            if peak:
                run.record(op="storage", phase="peak", **common, **peak)
            t0 = time.perf_counter()
            if layout == "ducklake":
                lake.ducklake_maintain(con, cfg, sc, tmp, "expire")
                lake.ducklake_maintain(con, cfg, sc, tmp, "cleanup")
            elif layout == "iceberg":
                try:
                    import datetime as dt_
                    tbl.maintenance.expire_snapshots().older_than(dt_.datetime.now()).commit()
                    sc.put(f"{root}/_iceberg/latest.json", json.dumps(dict(metadata_location=tbl.metadata_location)))
                except Exception as e:
                    run.record(op="note", **common, note=f"expire_snapshots failed: {type(e).__name__}: {str(e)[:200]}")
            run.record(op="cleanup", **common, duration_s=time.perf_counter() - t0)
            after = _storage(sc, root)
            run.record(op="storage", phase="after", **common, **after)
            if layout == "ducklake":
                for q in qs:
                    rows, m = duck.timed(con, q.sql("lake.telemetry", q.where))
                    run.record(op="query", phase="after", query=q.id, **common, result_rows=len(rows),
                               result_digest=queries.digest(rows), **m)
                con.close()
            else:
                wr.close()
                con.close()
                measure("after")
            s = w.summary()
            run.log(f"  compact {layout}: {len(files):,} -> {after['data_objects']:,} data objects in {dt:.1f} s; reader saw "
                    f"{s['reads_wrong']} wrong and {s['reads_failed']} failed of {s['reads_ok'] + s['reads_failed']} reads")
        except Exception as e:
            run.record(op="layout_error", **common, error=f"{type(e).__name__}: {str(e)[:300]}")
            run.log(f"  compact {layout}: ERROR {type(e).__name__}: {str(e)[:300]}")
        finally:
            if not p.get("keep"):
                sc.delete_prefix(lake.vroot(sc, tmp) + "/")
            _drop_catalogs(cfg, tmp, layout)


@scenario("maint.commits", "Many small commits in a row under each layout: commit time and metadata growth")
def commits(run, p):
    cfg = run.cfg
    sc = s3mod.Scratch(cfg)
    n = int(p.get("commits", 200))
    every = max(1, n // 10)
    base_files = lake.variant_files(sc, "base")
    if not base_files:
        raise RuntimeError("lake/base is empty. Run a layout.stage step first.")
    seed = pq.read_table(io.BytesIO(sc.get(base_files[0]["key"])))
    rows_per = max(1, min(int(p.get("rows_per_commit", 3600)), seed.num_rows // n))
    for layout in p.get("layouts", lake.LAYOUTS):
        tmp = f"tmp-{run.run_id}-commits-{layout}"
        root = lake.vroot(sc, tmp)
        common = dict(layout=layout, commits=n)
        try:
            sc.delete_prefix(root + "/")
            lake.claim(sc, root)
            sc.put(f"{root}/_variant.json", json.dumps(dict(variant=tmp, chunk_minutes=1, by_packet=True)))
            first = seed.slice(0, rows_per)
            f0 = dict(key=f"{root}/telemetry/date={base_files[0]['date']}/pkt={base_files[0]['pkt']}/part-00000.parquet",
                      pkt=base_files[0]["pkt"], date=base_files[0]["date"], **ds.file_stats(first))
            body = ds.parquet_bytes(first)
            sc.put(f0["key"], body)
            f0["bytes"] = len(body)
            _write_days(sc, root, [f0])
            lake.build_layout(run, tmp, layout)
            files = [f0]
            con = cat = tbl = None
            if layout == "ducklake":
                con = duck.connect(cfg, extensions=("httpfs", "ducklake"))
                lake.attach_ducklake(con, cfg, sc, tmp)
            elif layout == "iceberg":
                tbl = lake.iceberg_catalog(cfg, sc, tmp).load_table("lake.telemetry")
            lat = []
            for i in range(1, n + 1):
                part = seed.slice(i * rows_per, rows_per)
                f = dict(key=f"{root}/telemetry/date={f0['date']}/pkt={f0['pkt']}/part-{i:05d}.parquet", pkt=f0["pkt"],
                         date=f0["date"], **ds.file_stats(part))
                body = ds.parquet_bytes(part)
                f["bytes"] = len(body)
                url = f"s3://{sc.bucket}/{f['key']}"
                t0 = time.perf_counter()
                sc.put(f["key"], body)
                files.append(f)
                if layout == "index":                   # the commit is rewriting the whole index
                    tbl_i = pa.table(dict(
                        path=[f"s3://{sc.bucket}/{x['key']}" for x in files],
                        date=pa.array([x["date"] for x in files]).cast(pa.date32()),
                        pkt=pa.array([x["pkt"] for x in files], pa.int32()), rows=[x["rows"] for x in files],
                        bytes=[x["bytes"] for x in files],
                        min_channel=pa.array([x["min_channel"] for x in files], pa.int32()),
                        max_channel=pa.array([x["max_channel"] for x in files], pa.int32()),
                        min_scet_ms=[x["min_scet_ms"] for x in files], max_scet_ms=[x["max_scet_ms"] for x in files]))
                    buf = io.BytesIO()
                    pq.write_table(tbl_i, buf, compression="zstd")
                    sc.put(f"{root}/_index.parquet", buf.getvalue())
                elif layout == "ducklake":
                    con.execute(f"CALL ducklake_add_data_files('lake', 'telemetry', '{url}')")
                elif layout == "iceberg":
                    tbl.add_files([url], check_duplicate_files=False)
                lat.append(time.perf_counter() - t0)
                if i % every == 0 or i == n:
                    window = lat[-every:]
                    run.record(op="commit_window", **common, commit_index=i, **percentiles(window))
            if layout == "iceberg":
                sc.put(f"{root}/_iceberg/latest.json", json.dumps(dict(metadata_location=tbl.metadata_location)))
            st = _storage(sc, root)
            meta_bytes = st["bytes"] - st["data_bytes"]
            import os
            if con is not None:
                meta_bytes = lake.ducklake_bytes(con, cfg, tmp)
                con.execute("DETACH lake")
                con.close()
            r = lake.Reader(cfg, tmp, layout, profile=p["_profile"])
            o = r.open()
            q = queries.Query("count", "count", "count(*)")
            rows, m = r.run(q)
            r.close()
            run.record(op="commits_summary", **common, total_s=sum(lat), first_ms=lat[0] * 1000, last_ms=lat[-1] * 1000,
                       metadata_bytes=meta_bytes, objects=st["objects"], count_rows=rows[0][0] if rows else None,
                       expected_rows=rows_per * (n + 1), open_s=o["open_s"], **{f"count_{k}": v for k, v in m.items()})
            run.log(f"  commits {layout}: {n} commits, first {lat[0] * 1000:.0f} ms, last {lat[-1] * 1000:.0f} ms, "
                    f"metadata {meta_bytes:,} bytes")
        except Exception as e:
            run.record(op="layout_error", **common, error=f"{type(e).__name__}: {str(e)[:300]}")
            run.log(f"  commits {layout}: ERROR {type(e).__name__}: {str(e)[:300]}")
        finally:
            if not p.get("keep"):
                sc.delete_prefix(root + "/")
            _drop_catalogs(cfg, tmp, layout)
