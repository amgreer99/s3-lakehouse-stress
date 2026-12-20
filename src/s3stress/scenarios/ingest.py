"""Layer 3c: ingest policies. Data arrives in small flushes; what should happen to the small files?

  maint.ingest   Replays some hours of one day as a stream of flushes under each layout and policy, and tracks,
                 as the stream goes on: commit time, query time, live file count, metadata size and bytes written.

Policies, written "<layout>:<policy>" in the plan:

  none      every flush becomes small files that are never touched again (the small-file problem, growing)
  compact   every `compact_every` flushes, the files since the last compaction are rewritten as one file per packet
  inline    DuckLake only: flushed rows are inserted into the catalog database, not written as files, and every
            `compact_every` flushes the inlined rows are flushed to Parquet files in one go
  scheme:compact  no catalog and no listing: flush files and compacted files have predictable names, a one-line
            marker object says how far compaction has got, and readers compute exact keys from that. The marker PUT
            is the commit; replaced files are deleted one cycle later, so a reader that started before the swap still
            finds them. `scheme:none` is the same without compaction (and without the marker).
  inline_part  DuckLake only, not in the default set: as inline, with the table partitioned by packet, so the
            flush writes one file per packet and never mixes packets in a file. (Files registered with
            ducklake_add_data_files cannot join a partitioned table under this key layout, so "compact" cannot be
            partitioned the same way; its merged files mix packets.)

So "compact" pays twice (write small, rewrite big) and "inline" pays once but loads the catalog database.

Every policy that maintains also cleans up after itself (replaced files deleted, DuckLake snapshots expired and old
files cleaned, Iceberg snapshots expired and orphans deleted), so none is flattered by skipping it. The summary
separates live data (what the table's current state names) from left-over objects, counts bytes written to objects
and, for DuckLake, bytes the catalog was made to write (Postgres WAL), and reports amplification both ways.
Judge inlining with a Postgres catalog ([catalog] ducklake_postgres): with the local-file catalog the inlined rows
never cross a network, which flatters it.

Everything happens in private copies under lake/tmp-<run id>-ingest-..., deleted afterwards.
"""
import concurrent.futures as cf
import io
import json
import time
import urllib.parse

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from .. import dataset as ds
from .. import duck, lake, queries
from .. import s3 as s3mod
from ..resources import PhaseMeter
from ..results import percentiles
from . import scenario
from .maintenance import _drop_catalogs, _merge_group

DEFAULT_POLICIES = ["hive:none", "hive:compact", "scheme:compact", "index:compact", "ducklake:none", "ducklake:compact",
                    "ducklake:inline", "iceberg:none", "iceberg:compact"]
INGEST_LAYOUTS = lake.LAYOUTS + ("scheme",)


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


def _pg_wal(con, cfg):
    """Bytes of write-ahead log the Postgres server has produced so far, or None without a Postgres catalog.
    The difference across a policy is what the catalog database was made to write (the whole server's, so keep
    other work off that database during a run)."""
    if not cfg.ducklake_postgres:
        return None
    try:
        lake._pg_admin(con, cfg)
        return int(con.execute("SELECT * FROM postgres_query('pgadmin', $$ SELECT (pg_current_wal_lsn() - '0/0')::BIGINT $$)")
                   .fetchall()[0][0])
    except Exception:
        return None


def _ducklake_live(con, cfg, name):
    """(files, bytes) the DuckLake table's current snapshot is made of, from the catalog's own file table."""
    prefix = f'__ducklake_metadata_lake."{lake.ducklake_schema(name)}"' if cfg.ducklake_postgres else "__ducklake_metadata_lake"
    n, b = con.execute(f"SELECT count(*), coalesce(sum(file_size_bytes), 0) FROM {prefix}.ducklake_data_file "
                       f"WHERE end_snapshot IS NULL").fetchall()[0]
    return int(n), int(b)


def _is_data(root, k):
    return k.startswith(root + "/telemetry/") or "/_ducklake_data/" in k or "/_iceberg/lake/telemetry/data/" in k


def _data_objects(sc, root):
    return {k: s for k, s in sc.list(root + "/", with_size=True) if _is_data(root, k)}


def _inline_state(con, cfg, name, vacuum=False):
    """What Postgres holds for a DuckLake's inlined rows (limitation 20): rows in the inlined tables, Postgres's own
    live and dead tuple counters, when autovacuum last ran, and the tables' size. With vacuum=True a manual VACUUM
    (plain, not FULL) runs on each inlined table and the size is read again. None without a Postgres catalog.
    The tuple counters are Postgres's statistics: they lag the truth by about a second and are estimates."""
    if not cfg.ducklake_postgres:
        return None
    lake._pg_admin(con, cfg)
    schema = lake.ducklake_schema(name)
    pgq = lambda sql: con.execute(f"SELECT * FROM postgres_query('pgadmin', $pg$ {sql} $pg$)").fetchall()    # noqa: E731
    stats = ("SELECT relname::text, coalesce(n_live_tup, 0)::BIGINT, coalesce(n_dead_tup, 0)::BIGINT, last_autovacuum::text, "
             "coalesce(autovacuum_count, 0)::BIGINT, pg_relation_size(relid)::BIGINT, pg_total_relation_size(relid)::BIGINT "
             # one table per table and schema version; not ducklake_inlined_data_tables, which is their registry
             f"FROM pg_stat_user_tables WHERE schemaname = '{schema}' AND relname ~ '^ducklake_inlined_data_[0-9]+_[0-9]+$'")
    rows = pgq(stats)
    out = dict(inlined_tables=len(rows), inlined_rows=0, inlined_rows_current=0,
               n_live_tup=sum(r[1] for r in rows), n_dead_tup=sum(r[2] for r in rows),
               last_autovacuum=max((r[3] for r in rows if r[3]), default=None), autovacuum_count=sum(r[4] for r in rows),
               inlined_relation_bytes=sum(r[5] for r in rows), inlined_total_bytes=sum(r[6] for r in rows),
               catalog_bytes=lake.ducklake_bytes(con, cfg, name))
    for r in rows:
        try:           # "current" = rows no flush or delete has ended yet (DuckLake's own bookkeeping column)
            n, cur = pgq(f'SELECT count(*)::BIGINT, (count(*) FILTER (WHERE _ducklake_end_snapshot IS NULL))::BIGINT '
                         f'FROM "{schema}"."{r[0]}"')[0]
        except Exception:                          # a DuckLake version that names the column differently
            n, cur = pgq(f'SELECT count(*)::BIGINT FROM "{schema}"."{r[0]}"')[0][0], None
        out["inlined_rows"] += int(n)
        out["inlined_rows_current"] = None if cur is None or out["inlined_rows_current"] is None else out["inlined_rows_current"] + int(cur)
    if vacuum:
        t0 = time.perf_counter()
        for r in rows:
            con.execute(f"""CALL postgres_execute('pgadmin', 'VACUUM "{schema}"."{r[0]}"', use_transaction=false)""")
        after = pgq(stats)
        out.update(vacuum_s=time.perf_counter() - t0, inlined_relation_bytes_after_vacuum=sum(r[5] for r in after),
                   inlined_total_bytes_after_vacuum=sum(r[6] for r in after),
                   catalog_bytes_after_vacuum=lake.ducklake_bytes(con, cfg, name))
    return out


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
    lake.claim(sc, root)
    sc.put(f"{root}/_variant.json", json.dumps(dict(variant=tmp, chunk_minutes=flush_min, group="packet", period_days=1)))
    sc.cl.copy({"Bucket": sc.bucket, "Key": f"{lake.vroot(sc, 'base')}/dictionary.parquet"}, sc.bucket,
               sc.check(f"{root}/dictionary.parquet"))
    meta = lake.variant_meta(sc, tmp)
    schema_tbl = stream[probe_pkt][0]

    con = tbl = reader = None
    inline = policy in ("inline", "inline_part")
    # DuckLake's limit is per insert and inclusive: an insert of up to this many rows is inlined whole, one row more
    # and the whole insert goes to a Parquet file instead. 4x a flush keeps every flush inlined.
    inline_limit = max(100_000, rows_per_flush * 4)
    if layout == "ducklake":
        con = duck.connect(cfg, profile=profile, extensions=("httpfs", "ducklake"))
        lake.ducklake_drop(cfg, tmp, con)
        lake.attach_ducklake(con, cfg, sc, tmp, inline_rows=inline_limit if inline else 0)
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
        if layout != "scheme":            # the scheme reader computes keys itself (scheme_run); it needs no Reader
            reader = lake.Reader(cfg, tmp, layout, profile=profile)
            reader.open()
        con = duck.connect(cfg, profile=profile)                 # for rewrites

    files, pending = [], []          # live data files this harness wrote; those written since the last compaction
    grace = []                       # scheme: replaced files kept for one more cycle so a reader mid-query still finds them
    seen = {}                        # every data object ever observed: key -> size (for bytes written in total)
    seen_meta = {}                   # Iceberg: every metadata object ever observed (they are written once, never changed)
    commit_lat, maint_s, ch_rows = [], 0.0, 0
    meter = PhaseMeter()
    vacuum_probe = bool(p.get("vacuum_probe"))
    state = dict(compacted=0, meta_peak=0, meta_written=0, stats_s=0.0, wal0=_pg_wal(con, cfg) if layout == "ducklake" else None)
    flush_ms = flush_min * 60_000

    def observe():
        everything = dict(sc.list(root + "/", with_size=True))
        cur = {k: s for k, s in everything.items() if _is_data(root, k)}
        seen.update(cur)
        if layout == "iceberg":
            seen_meta.update({k: s for k, s in everything.items()
                              if "/_iceberg/" in k and k not in cur and not k.endswith("/latest.json")})
        return cur

    def meta_put(key, body):
        """PUT a metadata object the layout needs (index, marker, Iceberg pointer) and charge its bytes to the layout."""
        sc.put(key, body)
        state["meta_written"] += len(body.encode() if isinstance(body, str) else body)

    def inline_state(stage, i, vacuum=False):
        """Limitation 20: what Postgres holds for the inlined rows at this point. Its time is kept out of the
        maintenance duration."""
        if not (inline and cfg.ducklake_postgres):
            return
        t0 = time.perf_counter()
        try:
            run.record(op="inline_state", flush=i + 1, stage=stage, vacuumed=vacuum, **common,
                       **_inline_state(con, cfg, tmp, vacuum=vacuum))
        except Exception as e:
            run.record(op="inline_state", flush=i + 1, stage=stage, **common,
                       error=" ".join(f"{type(e).__name__}: {e}".split())[:300])
        state["stats_s"] += time.perf_counter() - t0

    def live():
        """(files, bytes) a reader of the current table state has to consider. Anything else on the bucket is left over."""
        if layout == "ducklake":
            return _ducklake_live(con, cfg, tmp)
        if layout == "iceberg":
            t = tbl.inspect.files()
            return t.num_rows, int(sum(t.column("file_size_in_bytes").to_pylist()))
        return len(files), sum(f["bytes"] for f in files)

    def metadata_bytes():
        if layout == "ducklake":
            n = lake.ducklake_bytes(con, cfg, tmp)
        elif layout == "index":
            n = sc.cl.head_object(Bucket=sc.bucket, Key=f"{root}/_index.parquet")["ContentLength"]
        elif layout == "iceberg":
            n = sum(s for k, s in sc.list(f"{root}/_iceberg/", with_size=True) if "/data/" not in k)
        elif layout == "scheme" and state["compacted"]:
            n = sc.cl.head_object(Bucket=sc.bucket, Key=f"{root}/_compacted.json")["ContentLength"]
        else:
            n = 0
        state["meta_peak"] = max(state["meta_peak"], n)
        return n

    def scheme_run(q):
        """Exact keys from the naming rule. With compaction, one GET of the marker says where the compacted files end."""
        t0 = time.perf_counter()
        done = 0
        if policy == "compact":
            try:
                done = int(json.loads(sc.get(f"{root}/_compacted.json"))["flushes"])
            except sc.cl.exceptions.NoSuchKey:
                done = 0
        marker_s = time.perf_counter() - t0
        lo = max(0, (q.t0_ms - day0) // flush_ms)
        hi = (q.t1_ms - 1 - day0) // flush_ms
        keys = []
        for pkt in sorted(q.packets) if q.packets else packets:
            folder = f"{root}/telemetry/date={date}/pkt={pkt}"
            keys += [f"{folder}/compacted-{e:05d}.parquet" for e in range(compact_every, done + 1, compact_every)
                     if e > lo and e - compact_every <= hi]
            keys += [f"{folder}/part-{i:05d}.parquet" for i in range(int(max(lo, done)), int(hi) + 1)]
        rows, m = duck.timed(con, q.sql("read_parquet([" + ", ".join(f"'s3://{sc.bucket}/{k}'" for k in keys) + "])", q.where))
        m["wall_s"] += marker_s
        m["http_requests"] = m.get("http_requests", 0) + (1 if policy == "compact" else 0)
        m["files_selected"], m["marker_s"] = len(keys), marker_s
        return rows, m

    def probe(i):
        now = day0 + (i + 1) * flush_ms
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
                elif layout == "scheme":
                    rows, m = scheme_run(q)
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
        n_live, b_live = live()
        run.record(op="ingest_state", flush=i + 1, **common, data_files=n_live, data_bytes=b_live, objects=len(cur),
                   leftover_files=len(cur) - n_live, leftover_bytes=sum(cur.values()) - b_live,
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
        """Compact (or flush inlined rows), then clean up. Every policy that maintains also removes what it replaced:
        files are deleted, DuckLake snapshots expired and old files cleaned, Iceberg snapshots expired and orphaned
        data files deleted. A policy is never flattered by skipping the clean-up another one pays for."""
        nonlocal files, pending, grace
        if layout == "ducklake":
            if inline:
                inline_state("before flush", i)
                lake.ducklake_maintain(con, cfg, sc, tmp, "flush")
                how = "ducklake_flush_inlined_data"
                inline_state("after flush", i, vacuum=vacuum_probe)
            else:
                if not pending:
                    return None
                lake.ducklake_maintain(con, cfg, sc, tmp, "merge")
                how = "ducklake_merge_adjacent_files"
            observe()
            metadata_bytes()
            lake.ducklake_maintain(con, cfg, sc, tmp, "expire")
            lake.ducklake_maintain(con, cfg, sc, tmp, "cleanup")
            inline_state("after expire and cleanup", i, vacuum=vacuum_probe)
            pending = []
            return how + ", expire snapshots, clean up old files"
        if not pending:
            return None
        if layout in ("hive", "index", "scheme"):
            by_dir = {}
            for f in pending:
                by_dir.setdefault(f["key"].rsplit("/", 1)[0], []).append(f)
            # One file per packet per compaction window, written straight to its final, predictable name.
            new = [_merge_group(con, sc, d, fs, name=f"compacted-{i + 1:05d}.parquet") for d, fs in sorted(by_dir.items())]
            old = {f["key"] for f in pending}
            files = [f for f in files if f["key"] not in old] + new
            observe()
            if layout == "index":                                   # the index swap is the commit; then delete
                meta_put(f"{root}/_index.parquet", lake.index_bytes(sc, files))
            if layout == "scheme":                                  # the marker is the commit; delete one cycle later
                meta_put(f"{root}/_compacted.json", json.dumps(dict(flushes=i + 1)))
                state["compacted"] = i + 1
                sc.delete_keys(grace)
                grace = list(old)
                pending = []
                return "rewrite per packet with DuckDB; marker PUT commits; replaced files deleted one cycle later"
            sc.delete_keys(list(old))
            pending = []
            return "rewrite per packet with DuckDB; replaced files deleted at once"
        if layout == "iceberg":
            from pyiceberg.expressions import And, EqualTo, GreaterThanOrEqual, LessThan
            iso = lambda ms: time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(ms / 1000))    # noqa: E731
            lo, hi = min(f["min_scet_ms"] for f in pending), max(f["max_scet_ms"] for f in pending) + 1
            for pkt in sorted({f["pkt"] for f in pending}):
                flt = And(EqualTo("packet", pkt), GreaterThanOrEqual("scet", iso(lo)), LessThan("scet", iso(hi + 999)))
                part = tbl.scan(row_filter=flt).to_arrow().sort_by([("channel_id", "ascending"), ("scet", "ascending")])
                tbl.overwrite(part, overwrite_filter=flt)
            observe()
            note = "PyIceberg overwrite per packet"
            try:
                import datetime as dt_
                tbl.maintenance.expire_snapshots().older_than(dt_.datetime.now()).commit()
                note += ", expire snapshots"
            except Exception as e:
                note += f" (expire snapshots failed: {type(e).__name__})"
            meta_put(f"{root}/_iceberg/latest.json", json.dumps(dict(metadata_location=tbl.metadata_location)))
            # PyIceberg has no orphan-file removal, so the harness deletes data objects the table no longer names.
            keep = {urllib.parse.urlparse(p_).path.lstrip("/") for p_ in tbl.inspect.files().column("file_path").to_pylist()}
            orphans = [k for k in _data_objects(sc, root) if k not in keep]
            sc.delete_keys(orphans)
            pending = []
            return note + f", {len(orphans)} orphaned data files deleted by the harness"

    t_all = time.perf_counter()
    try:
        with cf.ThreadPoolExecutor(min(32, len(packets))) as ex:
            for i in range(n_flush):
                t0 = time.perf_counter()
                with meter("commit"):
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
                            meta_put(f"{root}/_index.parquet", lake.index_bytes(sc, files))
                        elif layout == "ducklake":
                            con.execute("CALL ducklake_add_data_files('lake', 'telemetry', [" + ", ".join(f"'{u}'" for u in urls) + "])")
                        elif layout == "iceberg":
                            tbl.add_files(urls, check_duplicate_files=False)
                commit_lat.append(time.perf_counter() - t0)
                ch_rows += int((stream[probe_pkt][i].column("channel_id").to_numpy() == probe_ch).sum())
                if policy != "none" and (i + 1) % compact_every == 0:
                    observe()
                    t0, s0 = time.perf_counter(), state["stats_s"]
                    with meter("maintenance"):
                        how = maintain(i)
                    dt = time.perf_counter() - t0 - (state["stats_s"] - s0)
                    maint_s += dt
                    observe()
                    run.record(op="ingest_maint", flush=i + 1, **common, duration_s=dt, note=how)
                if (i + 1) % probe_every == 0 or i + 1 == n_flush:
                    with meter("probe"):
                        probe(i)
        cur = observe()
        n_live, b_live = live()
        written, on_bucket = sum(seen.values()), sum(cur.values())
        wal = _pg_wal(con, cfg) if layout == "ducklake" else None
        cat_written = (wal - state["wal0"]) if wal is not None and state["wal0"] is not None else \
            (state["meta_peak"] if layout == "ducklake" else None)
        # What each layout had to write besides data files. Every layout is charged for its own metadata.
        if layout == "ducklake":
            meta_written = cat_written
            meta_how = ("Postgres WAL bytes: the whole server's, and they include full-page images after each checkpoint"
                        if wal is not None else "peak size of the local catalog file (a lower bound)")
        elif layout == "iceberg":
            meta_written = sum(seen_meta.values()) + state["meta_written"]
            meta_how = "every metadata, manifest and pointer object PUT (the local SQLite catalog is not counted)"
        elif layout == "index":
            meta_written, meta_how = state["meta_written"], "every rewrite of _index.parquet"
        elif layout == "scheme":
            meta_written, meta_how = state["meta_written"], "every PUT of the compaction marker"
        else:
            meta_written, meta_how = 0, "none: the layout keeps no metadata"
        run.record(op="ingest_summary", **common, flushes=n_flush, rows=n_flush * rows_per_flush,
                   total_s=time.perf_counter() - t_all, commit_total_s=sum(commit_lat), maint_total_s=maint_s,
                   bytes_written=written, final_data_bytes=b_live, final_data_files=n_live,
                   leftover_files=len(cur) - n_live, leftover_bytes=on_bucket - b_live,
                   write_amplification=(written / b_live) if b_live else None,
                   catalog_bytes_written=cat_written,
                   catalog_bytes_written_how=None if layout != "ducklake" else
                   ("postgres WAL bytes (whole server)" if wal is not None else "peak size of the catalog file"),
                   metadata_bytes_written=meta_written, metadata_bytes_written_how=meta_how,
                   write_amplification_total=((written + (meta_written or 0)) / b_live) if b_live else None,
                   metadata_bytes=metadata_bytes(), metadata_peak_bytes=state["meta_peak"],
                   rows_per_flush=rows_per_flush, inline_row_limit=inline_limit if inline else None,
                   **{f"commit_{k}": v for k, v in percentiles(commit_lat).items()})
        for row in meter.rows():
            run.record(op="phase_resources", **common, **row)
        # After everything else is recorded, so the VACUUM cannot change any number above.
        inline_state("end of policy", n_flush - 1, vacuum=True)
        run.log(f"  ingest {layout}:{policy}: {n_flush} flushes, commit p50 {percentiles(commit_lat)['p50_ms']:.0f} ms, "
                f"{n_live:,} live data files ({len(cur) - n_live:,} left over), wrote {written / 1e6:,.1f} MB for "
                f"{b_live / 1e6:,.1f} MB live")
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
        if policy.startswith("inline") and not run.cfg.ducklake_postgres and not p.get("allow_local_catalog"):
            # With a local catalog file inlined rows never cross a network, so the result would flatter inlining.
            why = ("needs [catalog] ducklake_postgres: with the local catalog file inlined rows never cross a network. "
                   "Set it, or add allow_local_catalog = true to the step to run anyway (the report labels it).")
            run.record(op="skipped", layout=layout, policy=policy, note=why)
            run.log(f"  WARNING skipping {pol}: {why}")
            continue
        if layout not in INGEST_LAYOUTS or policy not in ("none", "compact", "inline", "inline_part") \
                or (policy.startswith("inline") and layout != "ducklake"):
            raise ValueError(f"bad policy {pol!r}: use <layout>:<none|compact>, ducklake:inline or ducklake:inline_part")
        try:
            _one(run, p, layout, policy, stream, day0, n_flush, days[0]["date"], p["_profile"])
        except Exception as e:
            run.record(op="layout_error", layout=layout, policy=policy, error=" ".join(f"{type(e).__name__}: {e}".split())[:300])
            run.log(f"  ingest {pol}: ERROR {type(e).__name__}: {str(e)[:300]}")
