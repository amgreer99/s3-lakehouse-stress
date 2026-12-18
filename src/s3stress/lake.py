"""The shared lake area in the scratch bucket: staged copies of the dataset, re-chunked variants, and the four
layouts built over each variant.

    <scratch prefix>/lake/<variant>/_variant.json            how the variant is cut (minutes per file, by packet or not)
    <scratch prefix>/lake/<variant>/_days/date=D.json        every data file of the day with its statistics
    <scratch prefix>/lake/<variant>/dictionary.parquet
    <scratch prefix>/lake/<variant>/telemetry/date=D/pkt=N/part-XXXX.parquet
    <scratch prefix>/lake/<variant>/_index.parquet           layout "index": the sidecar file list with statistics
    <scratch prefix>/lake/<variant>/_ducklake.db             layout "ducklake": a published copy of the catalog file
    <scratch prefix>/lake/<variant>/_iceberg/...             layout "iceberg": metadata; _iceberg/latest.json points at it

The four layouts are four ways of finding the SAME data files. Nothing is rewritten per layout, so any difference
between them is the cost of metadata and planning, not of the data.

  hive      no catalog. Readers list the bucket; the client must add date/pkt predicates to prune.
  index     no catalog. Readers fetch one small Parquet file listing every data file with min/max statistics.
  ducklake  a SQL catalog (a DuckDB file here) holding the file list and statistics.
  iceberg   metadata files in the bucket (manifest list + manifests), found through a pointer.

This area is shared by every run and every client, so a laptop can query what the VM built.
"""
import concurrent.futures as cf
import io
import json
import multiprocessing as mp
import os
import time

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from . import dataset as ds
from . import duck
from . import s3 as s3mod

CTX = mp.get_context("spawn")
LAYOUTS = ("hive", "index", "ducklake", "iceberg")
COLUMNS = "channel_id, packet, scet, ert, dn, eu"


def vroot(sc, variant):
    return sc.key("lake", variant)


def read_json(sc, key, default=None):
    try:
        return json.loads(sc.get(key))
    except sc.cl.exceptions.NoSuchKey:
        return default


def variant_meta(sc, variant):
    m = read_json(sc, f"{vroot(sc, variant)}/_variant.json")
    if m is None:
        raise RuntimeError(f"variant {variant!r} does not exist in the scratch bucket yet. Run its layout.stage or "
                           f"layout.variant step first (from any client; the lake area is shared).")
    return m


def variant_days(sc, variant):
    keys = sorted(k for k in sc.list(f"{vroot(sc, variant)}/_days/") if k.endswith(".json"))
    with cf.ThreadPoolExecutor(16) as ex:
        return list(ex.map(lambda k: json.loads(sc.get(k)), keys))


def variant_files(sc, variant):
    return [dict(f, date=d["date"]) for d in variant_days(sc, variant) for f in d["files"]]


def data_glob(sc, variant, meta=None):
    meta = meta or variant_meta(sc, variant)
    depth = "*/*/*.parquet" if meta["by_packet"] else "*/*.parquet"
    return f"s3://{sc.bucket}/{vroot(sc, variant)}/telemetry/{depth}"


# ---------------------------------------------------------------- staging and variants

def stage(run, days):
    """Server-side copy of the first `days` days of the source dataset into lake/base. Skips days already there."""
    cfg = run.cfg
    sc = s3mod.Scratch(cfg)
    src = s3mod.source_reader(cfg)
    man = ds.read_manifest(src, cfg)
    if not man:
        raise RuntimeError("no dataset in the source bucket. Run `s3stress generate` first.")
    src_days = ds.read_days(src, cfg)[:days]
    if len(src_days) < days:
        run.log(f"  the source dataset has only {len(src_days)} days; staging those")
    root = vroot(sc, "base")
    have = {d["date"] for d in variant_days(sc, "base")}
    sc.put(f"{root}/_variant.json", json.dumps(dict(variant="base", chunk_minutes=1440, by_packet=True, dataset=man["name"])))
    sc.copy_from_source(f"{ds.root(cfg)}/dictionary.parquet", f"{root}/dictionary.parquet")
    n = nbytes = 0
    t0 = time.perf_counter()
    for d in src_days:
        if d["date"] in have:
            continue
        files = []

        def one(f, date=d["date"]):
            key = f"{root}/telemetry/date={date}/pkt={f['pkt']}/part-0000.parquet"
            sc.copy_from_source(f["key"], key)
            return dict(f, key=key)
        with cf.ThreadPoolExecutor(32) as ex:
            files = list(ex.map(one, d["files"]))
        sc.put(f"{root}/_days/date={d['date']}.json", json.dumps(dict(date=d["date"], files=files)))
        n += len(files)
        nbytes += sum(f["bytes"] for f in files)
    dt = time.perf_counter() - t0
    run.record(op="stage_copy", variant="base", n_files=n, bytes=nbytes, duration_s=dt,
               mib_per_s=nbytes / 2**20 / dt if dt and n else 0.0, ops_per_s=n / dt if dt and n else 0.0,
               days=len(src_days), skipped_days=len(have))
    run.log(f"  staged {n:,} files ({nbytes / 1e9:.2f} GB) in {dt:.1f} s; {len(have)} day(s) were already there")


def _split_one(task):
    cfg, variant, chunk_min, f = task
    sc = s3mod.Scratch(cfg, pool=16)
    tbl = pq.read_table(io.BytesIO(sc.get(f["key"])))
    ms = tbl.column("scet").cast(pa.timestamp("ms", tz="UTC")).cast(pa.int64()).to_numpy()
    day0 = (int(ms.min()) // 86_400_000) * 86_400_000
    chunk = (ms - day0) // (chunk_min * 60_000)
    order = np.argsort(chunk, kind="stable")              # stable: rows stay in (channel_id, scet) order per chunk
    tbl = tbl.take(pa.array(order))
    chunk = chunk[order]
    ids, starts = np.unique(chunk, return_index=True)
    ends = list(starts[1:]) + [len(chunk)]
    root = vroot(sc, variant)
    out = []

    def put(i):
        part = tbl.slice(int(starts[i]), int(ends[i] - starts[i]))
        body = ds.parquet_bytes(part)
        key = f"{root}/telemetry/date={f['date']}/pkt={f['pkt']}/part-{int(ids[i]):04d}.parquet"
        sc.put(key, body)
        return dict(key=key, pkt=f["pkt"], bytes=len(body), **ds.file_stats(part))
    with cf.ThreadPoolExecutor(8) as ex:
        out = list(ex.map(put, range(len(ids))))
    return f["date"], out


def make_variant(run, variant, chunk_minutes, days, by_packet=True, workers=None, profile=None):
    """Re-cut the first `days` days of lake/base into files of `chunk_minutes` each (the small-file sweep), or with
    by_packet=False into one file per day holding every packet (the big-file end)."""
    cfg = run.cfg
    sc = s3mod.Scratch(cfg)
    base_days = variant_days(sc, "base")[:days]
    if not base_days:
        raise RuntimeError("lake/base is empty. Run a layout.stage step first.")
    root = vroot(sc, variant)
    have = {d["date"] for d in variant_days(sc, variant)}
    sc.put(f"{root}/_variant.json", json.dumps(dict(variant=variant, chunk_minutes=chunk_minutes, by_packet=by_packet)))
    sc.cl.copy({"Bucket": sc.bucket, "Key": f"{vroot(sc, 'base')}/dictionary.parquet"}, sc.bucket,
               sc.check(f"{root}/dictionary.parquet"))
    todo = [d for d in base_days if d["date"] not in have]
    t0 = time.perf_counter()
    n = nbytes = rows = 0
    if by_packet:
        import psutil
        with CTX.Pool(workers or psutil.cpu_count() or 1) as pool:
            for d in todo:
                files = []
                for _, out in pool.imap_unordered(_split_one, [(cfg, variant, chunk_minutes, dict(f, date=d["date"]))
                                                               for f in d["files"]]):
                    files += out
                files.sort(key=lambda f: f["key"])
                sc.put(f"{root}/_days/date={d['date']}.json", json.dumps(dict(date=d["date"], files=files)))
                n += len(files)
                nbytes += sum(f["bytes"] for f in files)
                rows += sum(f["rows"] for f in files)
                run.log(f"  {variant} {d['date']}: {len(files):,} files")
    else:
        con = duck.connect(cfg, profile=profile)
        for d in todo:
            key = f"{root}/telemetry/date={d['date']}/part-0000.parquet"
            srcs = ", ".join(f"'s3://{sc.bucket}/{f['key']}'" for f in d["files"])
            con.execute(f"""COPY (SELECT {COLUMNS} FROM read_parquet([{srcs}]) ORDER BY channel_id, scet)
                            TO 's3://{sc.bucket}/{sc.check(key)}'
                            (FORMAT parquet, COMPRESSION zstd, PARQUET_VERSION v2, ROW_GROUP_SIZE {ds.ROW_GROUP})""")
            size = sc.cl.head_object(Bucket=sc.bucket, Key=key)["ContentLength"]
            st = dict(rows=sum(f["rows"] for f in d["files"]), min_channel=min(f["min_channel"] for f in d["files"]),
                      max_channel=max(f["max_channel"] for f in d["files"]),
                      min_scet_ms=min(f["min_scet_ms"] for f in d["files"]),
                      max_scet_ms=max(f["max_scet_ms"] for f in d["files"]))
            sc.put(f"{root}/_days/date={d['date']}.json",
                   json.dumps(dict(date=d["date"], files=[dict(key=key, pkt=None, bytes=size, **st)])))
            n += 1
            nbytes += size
            rows += st["rows"]
            run.log(f"  {variant} {d['date']}: 1 file, {size / 1e6:.1f} MB")
    dt = time.perf_counter() - t0
    run.record(op="rewrite_variant", variant=variant, chunk_minutes=chunk_minutes, by_packet=by_packet, n_files=n,
               bytes=nbytes, rows=rows, duration_s=dt, days=len(todo), skipped_days=len(have),
               rows_per_s=rows / dt if dt and rows else 0.0, ops_per_s=n / dt if dt and n else 0.0)


# ---------------------------------------------------------------- building the layouts

def iceberg_catalog(cfg, sc, variant):
    from pyiceberg.catalog.sql import SqlCatalog
    key, sec, tok = s3mod.credentials(cfg, cfg.scratch.profile)
    os.makedirs(os.path.join(cfg.work_dir, "catalogs"), exist_ok=True)
    props = {"uri": f"sqlite:///{os.path.join(cfg.work_dir, 'catalogs', variant + '-iceberg.db')}",
             "warehouse": f"s3://{sc.bucket}/{vroot(sc, variant)}/_iceberg",
             "s3.access-key-id": key, "s3.secret-access-key": sec, "s3.region": cfg.region,
             "s3.path-style-access": "true" if cfg.addressing_style == "path" else "false"}
    if tok:
        props["s3.session-token"] = tok
    if cfg.endpoint_url:
        props["s3.endpoint"] = cfg.endpoint_url
    return SqlCatalog("s3stress", **props)


def ducklake_path(cfg, variant):
    os.makedirs(os.path.join(cfg.work_dir, "catalogs"), exist_ok=True)
    return os.path.join(cfg.work_dir, "catalogs", f"{variant}.ducklake")


def attach_ducklake(con, cfg, sc, variant, read_only=False, path=None):
    path = path or ducklake_path(cfg, variant)
    opts = f"DATA_PATH 's3://{sc.bucket}/{vroot(sc, variant)}/_ducklake_data/'"
    if read_only:
        opts += ", READ_ONLY"
    con.execute(f"ATTACH 'ducklake:{path}' AS lake ({opts})")
    if not read_only:
        # Never inline rows into the catalog, and make DuckLake's own writes (compaction) use the same Parquet
        # settings as the dataset, so a size change after maintenance is not just a codec change.
        for opt, val in (("data_inlining_row_limit", "0"), ("parquet_compression", "'zstd'"), ("parquet_version", "2"),
                         ("parquet_row_group_size", str(ds.ROW_GROUP))):
            try:
                con.execute(f"CALL lake.set_option('{opt}', {val})")
            except Exception:
                pass              # option names move between DuckLake versions; a missing one is not fatal


def build_layout(run, variant, layout, batch=2000):
    """Build one layout's metadata over the variant's files. Returns a record of what it cost."""
    cfg = run.cfg
    sc = s3mod.Scratch(cfg)
    root = vroot(sc, variant)
    meta = variant_meta(sc, variant)
    files = variant_files(sc, variant)
    urls = [f"s3://{sc.bucket}/{f['key']}" for f in files]
    t0 = time.perf_counter()
    rec = dict(op="build_layout", variant=variant, layout=layout, n_files=len(files),
               data_bytes=sum(f["bytes"] for f in files), rows=sum(f["rows"] for f in files))
    if layout == "hive":
        rec["metadata_bytes"] = 0
    elif layout == "index":
        tbl = pa.table(dict(
            path=urls, date=pa.array([f["date"] for f in files]).cast(pa.date32()),
            pkt=pa.array([f["pkt"] for f in files], pa.int32()), rows=[f["rows"] for f in files],
            bytes=[f["bytes"] for f in files], min_channel=pa.array([f["min_channel"] for f in files], pa.int32()),
            max_channel=pa.array([f["max_channel"] for f in files], pa.int32()),
            min_scet_ms=[f["min_scet_ms"] for f in files], max_scet_ms=[f["max_scet_ms"] for f in files]))
        buf = io.BytesIO()
        pq.write_table(tbl.sort_by([("date", "ascending"), ("pkt", "ascending"), ("min_scet_ms", "ascending")]), buf,
                       compression="zstd", row_group_size=50_000)
        sc.put(f"{root}/_index.parquet", buf.getvalue())
        rec["metadata_bytes"] = len(buf.getvalue())
    elif layout == "ducklake":
        path = ducklake_path(cfg, variant)
        for p in (path, path + ".wal"):
            if os.path.exists(p):
                os.remove(p)
        con = duck.connect(cfg, extensions=("httpfs", "ducklake"))
        attach_ducklake(con, cfg, sc, variant)
        con.execute(f"CREATE TABLE lake.telemetry AS SELECT {COLUMNS} FROM read_parquet('{urls[0]}') LIMIT 0")
        for i in range(0, len(urls), batch):          # one commit per batch of files
            paths = ", ".join(f"'{u}'" for u in urls[i:i + batch])
            con.execute(f"CALL ducklake_add_data_files('lake', 'telemetry', [{paths}])")
        con.execute("DETACH lake")
        con.close()
        sc.cl.upload_file(path, sc.bucket, sc.check(f"{root}/_ducklake.db"))
        rec["metadata_bytes"] = os.path.getsize(path)
    elif layout == "iceberg":
        from pyiceberg.exceptions import NamespaceAlreadyExistsError, NoSuchTableError
        from pyiceberg.transforms import DayTransform, IdentityTransform
        dbfile = os.path.join(cfg.work_dir, "catalogs", variant + "-iceberg.db")
        if os.path.exists(dbfile):
            os.remove(dbfile)
        sc.delete_prefix(f"{root}/_iceberg/")
        cat = iceberg_catalog(cfg, sc, variant)
        try:
            cat.create_namespace("lake")
        except NamespaceAlreadyExistsError:
            pass
        try:
            cat.drop_table("lake.telemetry")
        except NoSuchTableError:
            pass
        schema = pq.read_schema(io.BytesIO(sc.get(files[0]["key"])))
        tbl = cat.create_table("lake.telemetry", schema=schema)
        with tbl.update_spec() as u:
            u.add_field("scet", DayTransform(), "day")
            if meta["by_packet"]:
                u.add_field("packet", IdentityTransform(), "pkt")
        for i in range(0, len(urls), batch):          # one snapshot per batch of files
            tbl.add_files(urls[i:i + batch], check_duplicate_files=False)
        sc.put(f"{root}/_iceberg/latest.json", json.dumps(dict(metadata_location=tbl.metadata_location)))
        rec["metadata_bytes"] = sum(s for _, s in sc.list(f"{root}/_iceberg/", with_size=True))
    else:
        raise ValueError(f"unknown layout {layout!r}; have {LAYOUTS}")
    rec["duration_s"] = time.perf_counter() - t0
    run.record(**rec)
    run.log(f"  built {layout} over {variant}: {len(files):,} files, metadata {rec['metadata_bytes']:,} bytes, "
            f"{rec['duration_s']:.1f} s")
    return rec


# ---------------------------------------------------------------- reading the layouts

class Reader:
    """One client's view of one layout over one variant. `open()` is timed separately from the queries."""

    def __init__(self, cfg, variant, layout, profile=None, cold=True):
        self.cfg, self.variant, self.layout, self.profile, self.cold = cfg, variant, layout, profile, cold
        self.sc = s3mod.Scratch(cfg)
        self.meta = variant_meta(self.sc, variant)
        self.root = vroot(self.sc, variant)
        self.con = None
        self.src = None

    def open(self):
        """Connect and do whatever a fresh client must do before its first query. Returns seconds and requests."""
        t0 = time.perf_counter()
        ext = {"hive": ("httpfs",), "index": ("httpfs",), "ducklake": ("httpfs", "ducklake"),
               "iceberg": ("httpfs", "avro", "iceberg")}[self.layout]
        self.con = duck.connect(self.cfg, profile=self.profile, extensions=ext, cold=self.cold)
        duck.http_reset(self.con)
        extra = {}
        if self.layout in ("hive", "index"):
            self.src = f"read_parquet('{data_glob(self.sc, self.variant, self.meta)}', hive_partitioning = true)"
        elif self.layout == "ducklake":
            local = ducklake_path(self.cfg, self.variant)
            if not os.path.exists(local):                    # another client built it: fetch the published catalog
                self.sc.cl.download_file(self.sc.bucket, f"{self.root}/_ducklake.db", local)
                extra["catalog_fetched"] = True
            attach_ducklake(self.con, self.cfg, self.sc, self.variant, read_only=True)
            self.src = "lake.telemetry"
        elif self.layout == "iceberg":
            ptr = read_json(self.sc, f"{self.root}/_iceberg/latest.json")
            if not ptr:
                raise RuntimeError(f"iceberg layout for {self.variant} has not been built")
            self.src = f"iceberg_scan('{ptr['metadata_location']}')"
        m = dict(open_s=time.perf_counter() - t0, **extra)
        m.update({k: v for k, v in duck.http_stats(self.con).items()})
        return m

    def partition_predicate(self, q):
        """What a client of a catalog-less layout must add itself to prune by path."""
        parts = []
        if q.t0_ms is not None:
            d0 = time.strftime("%Y-%m-%d", time.gmtime(q.t0_ms / 1000))
            d1 = time.strftime("%Y-%m-%d", time.gmtime((q.t1_ms - 1) / 1000))
            parts.append(f"date BETWEEN DATE '{d0}' AND DATE '{d1}'")
        if q.packets and self.meta["by_packet"]:
            parts.append(f"pkt IN ({', '.join(str(p) for p in sorted(q.packets))})")
        return parts

    def run(self, q, naive=False):
        """Run query q. Returns (rows, measurements)."""
        where = list(q.where)
        if self.layout == "index":
            cond = ["true"]
            if q.t0_ms is not None:
                cond.append(f"max_scet_ms >= {q.t0_ms} AND min_scet_ms < {q.t1_ms}")
            if q.channels:
                cond.append("(" + " OR ".join(f"(min_channel <= {c} AND max_channel >= {c})" for c in q.channels) + ")")
            rows, m1 = duck.timed(self.con, f"SELECT path FROM read_parquet('s3://{self.sc.bucket}/{self.root}/_index.parquet') "
                                            f"WHERE {' AND '.join(cond)}")
            paths = [r[0] for r in rows]
            if not paths:
                return [], dict(m1, files_selected=0)
            src = "read_parquet([" + ", ".join(f"'{p}'" for p in paths) + "])"
            rows, m2 = duck.timed(self.con, q.sql(src, where))
            m = {k: (m1.get(k, 0) or 0) + (m2.get(k, 0) or 0) for k in set(m1) | set(m2)}
            m["files_selected"] = len(paths)
            m["index_s"] = m1["wall_s"]
            return rows, m
        if self.layout == "hive" and not naive:
            where += self.partition_predicate(q)
        return duck.timed(self.con, q.sql(self.src, where))

    def close(self):
        if self.con is not None:
            self.con.close()
            self.con = None
