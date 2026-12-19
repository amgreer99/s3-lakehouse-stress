"""Layer 3c: ingest policies. Data arrives in small flushes; what should happen to the small files?

  maint.ingest   Replays some hours of one day as a stream of flushes under each layout and policy, and tracks,
                 as the stream goes on: commit time, query time, live file count, metadata size and bytes written.

Policies, written "<layout>:<policy>" in the plan:

  none      every flush becomes small files that are never touched again (the small-file problem, growing)
  compact   every `compact_every` flushes, the files since the last compaction are rewritten as one file per packet
  inline    DuckLake only: flushed rows are inserted into the catalog database, not written as files, and every
            `compact_every` flushes the inlined rows are flushed to Parquet files in one go
  inline_part  DuckLake only, not in the default set: as inline, with the table partitioned by packet, so the
            flush writes one file per packet and never mixes packets in a file. (Files registered with
            ducklake_add_data_files cannot join a partitioned table under this key layout, so "compact" cannot be
            partitioned the same way; its merged files mix packets.)

So "compact" pays twice (write small, rewrite big) and "inline" pays once but loads the catalog database.
Judge inlining with a Postgres catalog ([catalog] ducklake_postgres): with the local-file catalog the inlined rows
never cross a network, which flatters it.

Everything happens in private copies under lake/tmp-<run id>-ingest-..., deleted afterwards.
"""
import concurrent.futures as cf
import io
import json
import time

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from .. import dataset as ds
from .. import duck, lake, queries
from .. import s3 as s3mod
from ..results import percentiles
from . import scenario
from .maintenance import _drop_catalogs, _merge_group

DEFAULT_POLICIES = ["hive:none", "hive:compact", "index:compact", "ducklake:none", "ducklake:compact",
                    "ducklake:inline", "iceberg:none", "iceberg:compact"]


def _load_stream(sc, files, hours, flush_min):
    """{packet: [table for flush 0, table for flush 1, ...]}: each packet's rows cut into flush-sized pieces."""
    n_flush = hours * 60 // flush_min
    out = {}
    for f in files:
        tbl = pq.read_table(io.BytesIO(sc.get(f["key"])))
        ms = tbl.column("scet").cast(pa.timestamp("ms", tz="UTC")).cast(pa.int64()).to_numpy()
        day0 = int(ms.min()) // 86_400_000 * 86_400_000
        keep = ms < day0 + hours * 3_600_000
        tbl, ms = tbl.filter(pa.array(keep)), ms[keep]
        chunk = (ms - day0) // (flush_min * 60_000)
        order = np.argsort(chunk, kind="stable")
        tbl, chunk = tbl.take(pa.array(order)), chunk[order]
        bounds = np.searchsorted(chunk, np.arange(n_flush + 1))
        out[f["pkt"]] = [tbl.slice(int(bounds[i]), int(bounds[i + 1] - bounds[i])) for i in range(n_flush)]
    return out, day0, n_flush


def _data_objects(sc, root):
    return {k: s for k, s in sc.list(root + "/", with_size=True)
            if k.startswith(root + "/telemetry/") or "/_ducklake_data/" in k or "/_iceberg/lake/telemetry/data/" in k}


def _one(run, p, layout, policy, stream, day0, n_flush, date, profile):
    cfg = run.cfg
    sc = s3mod.Scratch(cfg)
    flush_min = int(p.get("flush_minutes", 1))
    compact_every = int(p.get("compact_every", 60))
    probe_every = int(p.get("probe_every", 30))
    tmp = f"tmp-{run.run_id}-ingest-{layout}-{policy}"
    root = lake.vroot(sc, tmp)
    common = dict(layout=layout, policy=policy, flush_minutes=flush_min, compact_every=compact_every,
                  packets=len(stream), catalog=lake.ducklake_kind(cfg) if layout == "ducklake" else None)
    packets = sorted(stream)
    probe_pkt = packets[0]
    probe_ch = int(stream[probe_pkt][0].column("channel_id")[0].as_py())
    rows_per_flush = sum(stream[k][0].num_rows for k in packets)
    sc.delete_prefix(root + "/")
    sc.put(f"{root}/_variant.json", json.dumps(dict(variant=tmp, chunk_minutes=flush_min, group="packet", period_days=1)))
    sc.cl.copy({"Bucket": sc.bucket, "Key": f"{lake.vroot(sc, 'base')}/dictionary.parquet"}, sc.bucket,
               sc.check(f"{root}/dictionary.parquet"))
    meta = lake.variant_meta(sc, tmp)
    schema_tbl = stream[probe_pkt][0]

    con = tbl = reader = None
    inline = policy in ("inline", "inline_part")
    if layout == "ducklake":
        con = duck.connect(cfg, profile=profile, extensions=("httpfs", "ducklake"))
        lake.ducklake_drop(cfg, tmp, con)
        lake.attach_ducklake(con, cfg, sc, tmp, inline_rows=max(100_000, rows_per_flush * 4) if inline else 0)
        con.register("schema_tbl", schema_tbl)
        con.execute(f"CREATE TABLE lake.telemetry AS SELECT {lake.COLUMNS} FROM schema_tbl LIMIT 0")
        if policy == "inline_part":
            con.execute("ALTER TABLE lake.telemetry SET PARTITIONED BY (packet)")
    else:
        if layout == "iceberg":
            from pyiceberg.transforms import DayTransform, IdentityTransform
            _drop_catalogs(cfg, tmp, layout)
            cat = lake.iceberg_catalog(cfg, sc, tmp)
            cat.create_namespace("lake")
            tbl = cat.create_table("lake.telemetry", schema=schema_tbl.schema)
            with tbl.update_spec() as u:
                u.add_field("scet", DayTransform(), "day")
                u.add_field("packet", IdentityTransform(), "pkt")
            sc.put(f"{root}/_iceberg/latest.json", json.dumps(dict(metadata_location=tbl.metadata_location)))
        elif layout == "index":
            sc.put(f"{root}/_index.parquet", lake.index_bytes(sc, []))
        reader = lake.Reader(cfg, tmp, layout, profile=profile)
        reader.open()
        con = duck.connect(cfg, profile=profile)                 # for rewrites

    files, pending = [], []          # live data files this harness wrote; those written since the last compaction
    seen = {}                        # every data object ever observed: key -> size (for bytes written in total)
    commit_lat, maint_s, ch_rows = [], 0.0, 0

    def observe():
        cur = _data_objects(sc, root)
        seen.update(cur)
        return cur

    def metadata_bytes():
        if layout == "ducklake":
            return lake.ducklake_bytes(con, cfg, tmp)
        if layout == "index":
            return sc.cl.head_object(Bucket=sc.bucket, Key=f"{root}/_index.parquet")["ContentLength"]
        if layout == "iceberg":
            return sum(s for k, s in sc.list(f"{root}/_iceberg/", with_size=True) if "/data/" not in k)
        return 0

    def probe(i):
        now = day0 + (i + 1) * flush_min * 60_000
        qs = [queries.Query("recent_10min", "One channel, the last 10 minutes", "count(*), max(epoch_ms(scet))", "",
                            [probe_ch], {probe_pkt}, max(day0, now - 600_000), now),
              queries.Query("asof_all", "Latest value of every channel", "channel_id, epoch_ms(max(scet)), arg_max(dn, scet)",
                            "GROUP BY channel_id ORDER BY channel_id", None, None, max(day0, now - 300_000), now),
              queries.Query("history", "One channel, everything ingested so far", "count(*)", "",
                            [probe_ch], {probe_pkt}, day0, now)]
        for q in qs:
            try:
                if layout == "ducklake":
                    rows, m = duck.timed(con, q.sql("lake.telemetry", q.where))
                else:
                    if layout == "iceberg":
                        reader.src = f"iceberg_scan('{tbl.metadata_location}')"
                    rows, m = reader.run(q)
                extra = {}
                if q.id == "history":
                    got = rows[0][0] if rows else 0
                    extra = dict(expected_rows=ch_rows, correct=bool(got == ch_rows))
                run.record(op="ingest_probe", flush=i + 1, probe=q.id, **common, result_rows=len(rows), **extra, **m)
            except Exception as e:
                run.record(op="ingest_probe", flush=i + 1, probe=q.id, **common,
                           error=" ".join(f"{type(e).__name__}: {e}".split())[:300])
        cur = observe()
        run.record(op="ingest_state", flush=i + 1, **common, data_files=len(cur), data_bytes=sum(cur.values()),
                   metadata_bytes=metadata_bytes(), bytes_written=sum(seen.values()), rows_ingested=(i + 1) * rows_per_flush,
                   commit_p50_ms=percentiles(commit_lat[-probe_every:])["p50_ms"])

    def put_piece(args):
        pkt, i = args
        part = stream[pkt][i]
        body = ds.parquet_bytes(part)
        key = f"{root}/telemetry/date={date}/pkt={pkt}/part-{i:05d}.parquet"
        sc.put(key, body)
        return dict(key=key, pkt=pkt, gid=pkt, date=date, bytes=len(body), **ds.file_stats(part))

    def maintain(i):
        nonlocal files, pending
        if inline:
            con.execute("CALL ducklake_flush_inlined_data('lake')")
            return "ducklake_flush_inlined_data"
        if not pending:
            return None
        if layout in ("hive", "index"):
            by_dir = {}
            for f in pending:
                by_dir.setdefault(f["key"].rsplit("/", 1)[0], []).append(f)
            new = []
            for d, fs in sorted(by_dir.items()):
                merged = _merge_group(con, sc, d, fs)
                final = f"{d}/compacted-{i + 1:05d}.parquet"       # one file per packet per compaction window
                sc.cl.copy({"Bucket": sc.bucket, "Key": merged["key"]}, sc.bucket, sc.check(final))
                sc.delete_keys([merged["key"]])
                new.append(dict(merged, key=final))
            old = {f["key"] for f in pending}
            files = [f for f in files if f["key"] not in old] + new
            if layout == "index":                                   # the index swap is the commit; then delete
                sc.put(f"{root}/_index.parquet", lake.index_bytes(sc, files))
            observe()
            sc.delete_keys(list(old))
            pending = []
            return "rewrite per packet with DuckDB"
        if layout == "ducklake":
            con.execute("CALL ducklake_merge_adjacent_files('lake', 'telemetry')")
            observe()
            con.execute("CALL ducklake_expire_snapshots('lake', older_than => now())")
            con.execute("CALL ducklake_cleanup_old_files('lake', cleanup_all => true)")
            pending = []
            return "ducklake_merge_adjacent_files, expire snapshots, clean up"
        if layout == "iceberg":
            from pyiceberg.expressions import And, EqualTo, GreaterThanOrEqual, LessThan
            iso = lambda ms: time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(ms / 1000))    # noqa: E731
            lo, hi = min(f["min_scet_ms"] for f in pending), max(f["max_scet_ms"] for f in pending) + 1
            for pkt in sorted({f["pkt"] for f in pending}):
                flt = And(EqualTo("packet", pkt), GreaterThanOrEqual("scet", iso(lo)), LessThan("scet", iso(hi + 999)))
                part = tbl.scan(row_filter=flt).to_arrow().sort_by([("channel_id", "ascending"), ("scet", "ascending")])
                tbl.overwrite(part, overwrite_filter=flt)
            sc.put(f"{root}/_iceberg/latest.json", json.dumps(dict(metadata_location=tbl.metadata_location)))
            pending = []
            return "PyIceberg overwrite per packet (old data files are not deleted)"

    t_all = time.perf_counter()
    try:
        with cf.ThreadPoolExecutor(min(32, len(packets))) as ex:
            for i in range(n_flush):
                t0 = time.perf_counter()
                if inline:
                    flush_tbl = pa.concat_tables([stream[k][i] for k in packets])
                    con.register("flush_tbl", flush_tbl)
                    con.execute(f"INSERT INTO lake.telemetry SELECT {lake.COLUMNS} FROM flush_tbl")
                    con.unregister("flush_tbl")
                else:
                    new = list(ex.map(put_piece, [(k, i) for k in packets]))
                    urls = [f"s3://{sc.bucket}/{f['key']}" for f in new]
                    files += new
                    pending += new
                    if layout == "index":
                        sc.put(f"{root}/_index.parquet", lake.index_bytes(sc, files))
                    elif layout == "ducklake":
                        con.execute("CALL ducklake_add_data_files('lake', 'telemetry', [" + ", ".join(f"'{u}'" for u in urls) + "])")
                    elif layout == "iceberg":
                        tbl.add_files(urls, check_duplicate_files=False)
                commit_lat.append(time.perf_counter() - t0)
                ch_rows += int((stream[probe_pkt][i].column("channel_id").to_numpy() == probe_ch).sum())
                if policy in ("compact", "inline", "inline_part") and (i + 1) % compact_every == 0:
                    observe()
                    t0 = time.perf_counter()
                    how = maintain(i)
                    dt = time.perf_counter() - t0
                    maint_s += dt
                    observe()
                    run.record(op="ingest_maint", flush=i + 1, **common, duration_s=dt, note=how)
                if (i + 1) % probe_every == 0 or i + 1 == n_flush:
                    probe(i)
        cur = observe()
        written, final = sum(seen.values()), sum(cur.values())
        run.record(op="ingest_summary", **common, flushes=n_flush, rows=n_flush * rows_per_flush,
                   total_s=time.perf_counter() - t_all, commit_total_s=sum(commit_lat), maint_total_s=maint_s,
                   bytes_written=written, final_data_bytes=final, final_data_files=len(cur),
                   write_amplification=(written / final) if final else None, metadata_bytes=metadata_bytes(),
                   **{f"commit_{k}": v for k, v in percentiles(commit_lat).items()})
        run.log(f"  ingest {layout}:{policy}: {n_flush} flushes, commit p50 {percentiles(commit_lat)['p50_ms']:.0f} ms, "
                f"{len(cur):,} data files at the end, wrote {written / 1e6:,.1f} MB for {final / 1e6:,.1f} MB kept")
    finally:
        for c in (reader, con):
            try:
                if c is not None:
                    c.close()
            except Exception:
                pass
        if not p.get("keep"):
            sc.delete_prefix(root + "/")
        _drop_catalogs(cfg, tmp, layout)


@scenario("maint.ingest", "Stream small flushes under each layout and policy: never compact, compact on a schedule, or inline")
def ingest(run, p):
    sc = s3mod.Scratch(run.cfg)
    days = lake.variant_days(sc, "base")
    if not days:
        raise RuntimeError("lake/base is empty. Run a layout.stage step first.")
    hours, flush_min = int(p.get("hours", 6)), int(p.get("flush_minutes", 1))
    if not 1 <= hours <= 24 or (hours * 60) % flush_min:
        raise ValueError("hours must be 1 to 24 and a whole number of flushes")
    files = sorted(days[0]["files"], key=lambda f: f["pkt"])[:int(p.get("packets", 20))]
    stream, day0, n_flush = _load_stream(sc, files, hours, flush_min)
    run.log(f"  stream: {len(stream)} packets, {n_flush} flushes of {flush_min} min, "
            f"{sum(t[0].num_rows for t in stream.values()):,} rows a flush")
    for pol in p.get("policies", DEFAULT_POLICIES):
        layout, _, policy = pol.partition(":")
        if layout not in lake.LAYOUTS or policy not in ("none", "compact", "inline", "inline_part") \
                or (policy.startswith("inline") and layout != "ducklake"):
            raise ValueError(f"bad policy {pol!r}: use <layout>:<none|compact>, ducklake:inline or ducklake:inline_part")
        try:
            _one(run, p, layout, policy, stream, day0, n_flush, days[0]["date"], p["_profile"])
        except Exception as e:
            run.record(op="layout_error", layout=layout, policy=policy, error=" ".join(f"{type(e).__name__}: {e}".split())[:300])
            run.log(f"  ingest {pol}: ERROR {type(e).__name__}: {str(e)[:300]}")
