"""The shared lake area in the scratch bucket: staged copies of the dataset, re-chunked variants, and the four
layouts built over each variant.

    <scratch prefix>/lake/<variant>/_variant.json            how the variant is cut (minutes per file, by packet or not)
    <scratch prefix>/lake/<variant>/_days/date=D.json        every data file of the day with its statistics
    <scratch prefix>/lake/<variant>/dictionary.parquet
    <scratch prefix>/lake/<variant>/telemetry/date=D/<group key>=<id>/part-XXXX.parquet
                                    D is the first day the file covers; the group key is pkt (one packet),
                                    pg (a group of packets), ch (one channel), or absent (every channel together)
    <scratch prefix>/lake/<variant>/_index.parquet           layout "index": the sidecar file list with statistics
    <scratch prefix>/lake/<variant>/_ducklake.db             layout "ducklake": a published copy of the catalog file
    <scratch prefix>/lake/<variant>/_iceberg/...             layout "iceberg": metadata; _iceberg/latest.json points at it

The four layouts are four ways of finding the SAME data files. Nothing is rewritten per layout, so any difference
between them is the cost of metadata and planning, not of the data.

  hive      no catalog. Readers list the bucket; the client must add date/pkt predicates to prune.
  scheme    no catalog, no index, no listing. The naming rule is fixed and known to readers and writers, so a
            reader computes the exact object keys for a query (see scheme_keys). Nothing is built for it.
  index     no catalog. Readers fetch one small Parquet file listing every data file with min/max statistics.
  ducklake  a SQL catalog (a DuckDB file here) holding the file list and statistics.
  iceberg   metadata files in the bucket (manifest list + manifests), found through a pointer.

This area is shared by every run and every client, so a laptop can query what the VM built.
"""
import calendar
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
# "scheme" needs nothing built: writers and readers share the naming rule, so a reader computes exact object keys.
READ_LAYOUTS = LAYOUTS + ("scheme",)
COLUMNS = "channel_id, packet, scet, ert, dn, eu"


OWNER = [None]                    # run id of the run in progress (set by the runner); stamped on private copies


def claim(sc, name):
    """Mark a private variant (lake/tmp-...) or a warp prefix with the run that owns it. `cleanup` reads this to
    scope by run exactly: run ids may contain hyphens, so the name alone cannot say where the run id ends."""
    sc.put(f"{name}/_owner.json", json.dumps(dict(run_id=OWNER[0], created=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))))


def vroot(sc, variant):
    return sc.key("lake", variant)


def read_json(sc, key, default=None):
    try:
        return json.loads(sc.get(key))
    except sc.cl.exceptions.NoSuchKey:
        return default


GROUP_KEYS = {"packet": "pkt", "channel": "ch", "all": None}     # "packets:N" uses "pg"


def group_key(group):
    return "pg" if group.startswith("packets:") else GROUP_KEYS[group]


def variant_meta(sc, variant):
    m = read_json(sc, f"{vroot(sc, variant)}/_variant.json")
    if m is None:
        raise RuntimeError(f"variant {variant!r} does not exist in the scratch bucket yet. Run its layout.stage or "
                           f"layout.variant step first (from any client; the lake area is shared).")
    m.setdefault("group", "packet" if m.get("by_packet", True) else "all")
    m.setdefault("period_days", 1)
    m.setdefault("chunk_minutes", 1440)
    m["group_key"] = group_key(m["group"])
    return m


def variant_days(sc, variant):
    keys = sorted(k for k in sc.list(f"{vroot(sc, variant)}/_days/") if k.endswith(".json"))
    with cf.ThreadPoolExecutor(16) as ex:
        return list(ex.map(lambda k: json.loads(sc.get(k)), keys))


def variant_files(sc, variant):
    return [dict(f, date=d["date"]) for d in variant_days(sc, variant) for f in d["files"]]


def data_glob(sc, variant, meta=None):
    meta = meta or variant_meta(sc, variant)
    depth = "*/*/*.parquet" if meta["group_key"] else "*/*.parquet"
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
    sc.put(f"{root}/_variant.json", json.dumps(dict(variant="base", chunk_minutes=1440, group="packet", period_days=1, dataset=man["name"])))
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
            return dict(f, key=key, gid=f["pkt"])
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
    """Cut one day-and-packet file into pieces by time chunk and, for per-channel variants, by channel."""
    cfg, variant, chunk_min, by_channel, f = task
    sc = s3mod.Scratch(cfg, pool=16)
    tbl = pq.read_table(io.BytesIO(sc.get(f["key"])))
    ms = tbl.column("scet").cast(pa.timestamp("ms", tz="UTC")).cast(pa.int64()).to_numpy()
    day0 = (int(ms.min()) // 86_400_000) * 86_400_000
    chunk = (ms - day0) // (chunk_min * 60_000)
    cid = tbl.column("channel_id").to_numpy().astype(np.int64) if by_channel else np.zeros(len(ms), np.int64)
    part_id = cid * 100_000 + chunk
    order = np.argsort(part_id, kind="stable")            # stable: rows stay in (channel_id, scet) order per piece
    tbl = tbl.take(pa.array(order))
    part_id = part_id[order]
    ids, starts = np.unique(part_id, return_index=True)
    ends = list(starts[1:]) + [len(part_id)]
    root = vroot(sc, variant)

    def put(i):
        part = tbl.slice(int(starts[i]), int(ends[i] - starts[i]))
        body = ds.parquet_bytes(part)
        ch, ck = int(ids[i]) // 100_000, int(ids[i]) % 100_000
        gid = ch if by_channel else f["pkt"]
        key = f"{root}/telemetry/date={f['date']}/{'ch' if by_channel else 'pkt'}={gid}/part-{ck:04d}.parquet"
        sc.put(key, body)
        return dict(key=key, pkt=f["pkt"], gid=gid, bytes=len(body), **ds.file_stats(part))
    with cf.ThreadPoolExecutor(8) as ex:
        out = list(ex.map(put, range(len(ids))))
    return f["date"], out


def _merge(con, sc, inputs, target, partition_by_channel=False):
    """Merge whole files into one sorted file (or one per channel) with DuckDB, which sorts out of core.
    Returns the new files with statistics."""
    srcs = ", ".join(f"'s3://{sc.bucket}/{f['key']}'" for f in inputs)
    opts = f"FORMAT parquet, COMPRESSION zstd, PARQUET_VERSION v2, ROW_GROUP_SIZE {ds.ROW_GROUP}"
    base = dict(pkt=inputs[0]["pkt"] if len({f["pkt"] for f in inputs}) == 1 else None,
                min_scet_ms=min(f["min_scet_ms"] for f in inputs), max_scet_ms=max(f["max_scet_ms"] for f in inputs))
    if not partition_by_channel:
        key = sc.check(f"{target}/part-0000.parquet")
        con.execute(f"COPY (SELECT {COLUMNS} FROM read_parquet([{srcs}]) ORDER BY channel_id, scet) "
                    f"TO 's3://{sc.bucket}/{key}' ({opts})")
        return [dict(base, key=key, bytes=sc.cl.head_object(Bucket=sc.bucket, Key=key)["ContentLength"],
                     rows=sum(f["rows"] for f in inputs), min_channel=min(f["min_channel"] for f in inputs),
                     max_channel=max(f["max_channel"] for f in inputs))]
    sc.check(target + "/x")
    con.execute(f"COPY (SELECT {COLUMNS}, channel_id AS ch FROM read_parquet([{srcs}]) ORDER BY channel_id, scet) "
                f"TO 's3://{sc.bucket}/{target}' ({opts}, PARTITION_BY (ch), OVERWRITE_OR_IGNORE, FILENAME_PATTERN 'part-{inputs[0]['pkt']:04d}-{{i}}')")
    counts = dict(con.execute(f"SELECT channel_id, count(*) FROM read_parquet([{srcs}]) GROUP BY 1").fetchall())
    out = []
    for ch, rows in sorted(counts.items()):
        for key, size in sc.list(f"{target}/ch={ch}/", with_size=True):
            if f"/part-{inputs[0]['pkt']:04d}-" in key:
                out.append(dict(base, key=key, gid=ch, bytes=size, rows=rows, min_channel=ch, max_channel=ch))
    return out


def make_variant(run, variant, days, chunk_minutes=1440, group="packet", period_days=1, workers=None, profile=None):
    """Re-cut the first `days` days of lake/base under a partitioning strategy.

    group         which channels share a file: "packet" (one packet), "packets:N" (N packets together),
                  "all" (every channel), "channel" (one channel per file)
    period_days   how many days one file spans (1, 7, 30, ...)
    chunk_minutes with period_days = 1, cut the day into files this long (the small-file sweep)

    The time this takes is the cost of repartitioning to that strategy.
    """
    cfg = run.cfg
    sc = s3mod.Scratch(cfg)
    gkey = group_key(group)                 # raises KeyError on an unknown group
    if chunk_minutes < 1440 and (period_days != 1 or group not in ("packet", "channel")):
        raise ValueError("chunk_minutes below a day needs period_days = 1 and group = 'packet' or 'channel'")
    base_days = variant_days(sc, "base")[:days]
    if not base_days:
        raise RuntimeError("lake/base is empty. Run a layout.stage step first.")
    packets = sorted({f["pkt"] for f in base_days[0]["files"]})
    n_per = int(group.split(":")[1]) if group.startswith("packets:") else None
    groups = {str(p): i // n_per for i, p in enumerate(packets)} if n_per else None
    root = vroot(sc, variant)
    have = {d["date"] for d in variant_days(sc, variant)}
    sc.put(f"{root}/_variant.json", json.dumps(dict(variant=variant, chunk_minutes=chunk_minutes, group=group,
                                                    period_days=period_days, groups=groups)))
    sc.cl.copy({"Bucket": sc.bucket, "Key": f"{vroot(sc, 'base')}/dictionary.parquet"}, sc.bucket,
               sc.check(f"{root}/dictionary.parquet"))
    periods = [base_days[i:i + period_days] for i in range(0, len(base_days), period_days)]
    todo = [p for p in periods if p[0]["date"] not in have]
    t0 = time.perf_counter()
    n = nbytes = rows = 0
    split = period_days == 1 and group in ("packet", "channel")
    pool = con = None
    if split:
        import psutil
        pool = CTX.Pool(workers or psutil.cpu_count() or 1)
    else:
        con = duck.connect(cfg, profile=profile)
    try:
        for period in todo:
            date = period[0]["date"]
            inputs = [dict(f, date=d["date"]) for d in period for f in d["files"]]
            files = []
            if split:
                for _, out in pool.imap_unordered(_split_one, [(cfg, variant, chunk_minutes, group == "channel", f)
                                                               for f in inputs]):
                    files += out
            elif group == "all":
                files = [dict(f, gid=None) for f in _merge(con, sc, inputs, f"{root}/telemetry/date={date}")]
            elif group == "packet":
                for p in packets:
                    files += [dict(f, gid=p) for f in _merge(con, sc, [f for f in inputs if f["pkt"] == p],
                                                             f"{root}/telemetry/date={date}/pkt={p}")]
            elif n_per:
                for g in sorted(set(groups.values())):
                    files += [dict(f, gid=g) for f in _merge(con, sc, [f for f in inputs if groups[str(f["pkt"])] == g],
                                                             f"{root}/telemetry/date={date}/pg={g}")]
            else:                               # one file per channel spanning several days
                for p in packets:
                    files += _merge(con, sc, [f for f in inputs if f["pkt"] == p], f"{root}/telemetry/date={date}",
                                    partition_by_channel=True)
            files.sort(key=lambda f: f["key"])
            sc.put(f"{root}/_days/date={date}.json", json.dumps(dict(date=date, files=files)))
            n += len(files)
            nbytes += sum(f["bytes"] for f in files)
            rows += sum(f["rows"] for f in files)
            run.log(f"  {variant} {date}: {len(files):,} files")
    finally:
        if pool is not None:
            pool.close()
            pool.join()
        if con is not None:
            con.close()
    dt = time.perf_counter() - t0
    run.record(op="rewrite_variant", variant=variant, chunk_minutes=chunk_minutes, group=group, period_days=period_days,
               n_files=n, bytes=nbytes, rows=rows, duration_s=dt, days=sum(len(p) for p in todo), skipped_periods=len(have),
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


def iceberg_new_table(cat, sc, meta, sample_key):
    """Create lake.telemetry in an Iceberg catalog with the partition spec that fits the variant's cut."""
    from pyiceberg.transforms import DayTransform, IdentityTransform
    schema = pq.read_schema(io.BytesIO(sc.get(sample_key)))
    tbl = cat.create_table("lake.telemetry", schema=schema)
    # Partition fields are only valid where every file holds a single value of them. Other strategies get an
    # unpartitioned table and prune from the per-file column bounds Iceberg keeps in its manifests.
    if meta["period_days"] == 1:
        with tbl.update_spec() as u:
            u.add_field("scet", DayTransform(), "day")
            if meta["group"] == "packet":
                u.add_field("packet", IdentityTransform(), "pkt")
    return tbl


def ducklake_path(cfg, variant):
    os.makedirs(os.path.join(cfg.work_dir, "catalogs"), exist_ok=True)
    return os.path.join(cfg.work_dir, "catalogs", f"{variant}.ducklake")


def ducklake_schema(variant):
    """Postgres schema holding one variant's DuckLake catalog."""
    import hashlib
    import re
    # A name tag, not security. SHA-256 is used because MD5 is refused outright on a FIPS-mode host (RHEL 9).
    return "s3s_" + hashlib.sha256(variant.encode()).hexdigest()[:8] + "_" + re.sub(r"[^a-z0-9]+", "_", variant.lower())[:40]


def ducklake_kind(cfg):
    return "postgres" if cfg.ducklake_postgres else "file"


def _pg_admin(con, cfg):
    duck.load_extension(con, "postgres")
    if not con.execute("SELECT count(*) FROM duckdb_databases() WHERE database_name = 'pgadmin'").fetchall()[0][0]:
        con.execute(f"ATTACH 'postgres:{cfg.ducklake_postgres}' AS pgadmin")


def ducklake_drop(cfg, variant, con=None):
    """Remove a variant's DuckLake catalog (the local file, or its Postgres schema)."""
    if cfg.ducklake_postgres:
        own = con is None
        con = con or duck.duckdb.connect()
        _pg_admin(con, cfg)
        con.execute(f"""CALL postgres_execute('pgadmin', 'DROP SCHEMA IF EXISTS "{ducklake_schema(variant)}" CASCADE')""")
        if own:
            con.close()
    else:
        path = ducklake_path(cfg, variant)
        for p in (path, path + ".wal"):
            if os.path.exists(p):
                os.remove(p)


def ducklake_bytes(con, cfg, variant):
    """Size of the catalog: the DuckDB file, or the Postgres schema's tables and indexes (inlined rows live here)."""
    if cfg.ducklake_postgres:
        _pg_admin(con, cfg)
        return int(con.execute(f"""SELECT * FROM postgres_query('pgadmin', $$
            SELECT coalesce(sum(pg_total_relation_size(c.oid)), 0)::BIGINT FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = '{ducklake_schema(variant)}' AND c.relkind = 'r' $$)""").fetchall()[0][0])
    # No CHECKPOINT here: on a DuckLake it runs maintenance (merging, expiry), which would change what is measured.
    path = ducklake_path(cfg, variant)
    return sum(os.path.getsize(p) for p in (path, path + ".wal") if os.path.exists(p))


def attach_ducklake(con, cfg, sc, variant, read_only=False, inline_rows=0):
    opts = f"DATA_PATH 's3://{sc.bucket}/{vroot(sc, variant)}/_ducklake_data/'"
    if cfg.ducklake_postgres:
        duck.load_extension(con, "postgres")
        target = f"ducklake:postgres:{cfg.ducklake_postgres}"
        opts += f", METADATA_SCHEMA '{ducklake_schema(variant)}'"
    else:
        target = f"ducklake:{ducklake_path(cfg, variant)}"
    if read_only:
        opts += ", READ_ONLY"
    con.execute(f"ATTACH '{target}' AS lake ({opts})")
    if not read_only and cfg.ducklake_postgres and variant.startswith("tmp-"):
        # Say whose private catalog this is, in the schema itself, so cleanup can match a run exactly.
        _pg_admin(con, cfg)
        tag = json.dumps(dict(variant=variant, run_id=OWNER[0])).replace("'", "''")
        con.execute(f"""CALL postgres_execute('pgadmin', $c$ COMMENT ON SCHEMA "{ducklake_schema(variant)}" IS '{tag}' $c$)""")
    if not read_only:
        # Inlining is off unless a scenario asks for it. DuckLake's own writes (compaction, flushes) use the same
        # Parquet settings as the dataset, so a size change after maintenance is not just a codec change.
        for opt, val in (("data_inlining_row_limit", str(int(inline_rows))), ("parquet_compression", "'zstd'"),
                         ("parquet_version", "2"), ("parquet_row_group_size", str(ds.ROW_GROUP))):
            try:
                con.execute(f"CALL lake.set_option('{opt}', {val})")
            except Exception:
                pass              # option names move between DuckLake versions; a missing one is not fatal


DUCKLAKE_MAINTENANCE = {
    "merge": "CALL ducklake_merge_adjacent_files('lake', 'telemetry')",
    "expire": "CALL ducklake_expire_snapshots('lake', older_than => now())",
    "cleanup": "CALL ducklake_cleanup_old_files('lake', cleanup_all => true)",
    "flush": "CALL ducklake_flush_inlined_data('lake')",
}


def ducklake_foreign_files(con, cfg, sc, variant):
    """How many files this catalog names that live outside the variant's own prefix, with one example path."""
    meta = f'__ducklake_metadata_lake."{ducklake_schema(variant)}"' if cfg.ducklake_postgres else "__ducklake_metadata_lake"
    own = f"s3://{sc.bucket}/{vroot(sc, variant)}/"
    n, example = con.execute(f"""SELECT count(*), min(path) FROM {meta}.ducklake_data_file
                                 WHERE NOT path_is_relative AND NOT starts_with(path, ?)""", [own]).fetchall()[0]
    return int(n), example


def ducklake_maintain(con, cfg, sc, variant, what):
    """Run one DuckLake maintenance call, only where it cannot destroy data another layout reads.

    DuckLake treats files registered with ducklake_add_data_files as its own: after a merge, expiring snapshots and
    cleaning up DELETES the original files, wherever they live (measured: 6 of 6 registered files outside the data
    path were removed). The shared variants' files are also read by the Hive, index, scheme and Iceberg layouts.

    Two checks, both must pass:
      the variant is a scenario's private copy (its name starts with tmp-), and
      every file the catalog names lives under that private copy's own prefix. A private catalog that registered
      shared files (layout.growth builds such catalogs to measure their size) is refused like a shared one.
    """
    if not variant.startswith("tmp-"):
        raise s3mod.GuardError(f"refusing DuckLake {what} on shared variant {variant!r}: it can delete data files the "
                               f"other layouts read. Maintenance runs only on a scenario's private tmp- copy.")
    n, example = ducklake_foreign_files(con, cfg, sc, variant)
    if n:
        raise s3mod.GuardError(f"refusing DuckLake {what} on {variant!r}: its catalog names {n:,} file(s) outside its "
                               f"own prefix (for example {example}). Maintenance could delete them for every layout.")
    con.execute(DUCKLAKE_MAINTENANCE[what])


def index_bytes(sc, files):
    """The sidecar index: one row per data file with the statistics a reader needs to skip it."""
    tbl = pa.table(dict(
        path=[f"s3://{sc.bucket}/{f['key']}" for f in files],
        date=pa.array([f["date"] for f in files], pa.string()).cast(pa.date32()),
        gid=pa.array([f.get("gid", f.get("pkt")) for f in files], pa.int32()),
        rows=pa.array([f["rows"] for f in files], pa.int64()), bytes=pa.array([f["bytes"] for f in files], pa.int64()),
        min_channel=pa.array([f["min_channel"] for f in files], pa.int32()),
        max_channel=pa.array([f["max_channel"] for f in files], pa.int32()),
        min_scet_ms=pa.array([f["min_scet_ms"] for f in files], pa.int64()),
        max_scet_ms=pa.array([f["max_scet_ms"] for f in files], pa.int64())))
    buf = io.BytesIO()
    pq.write_table(tbl.sort_by([("date", "ascending"), ("gid", "ascending"), ("min_scet_ms", "ascending")]), buf,
                   compression="zstd", row_group_size=50_000)
    return buf.getvalue()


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
        body = index_bytes(sc, files)
        sc.put(f"{root}/_index.parquet", body)
        rec["metadata_bytes"] = len(body)
    elif layout == "ducklake":
        con = duck.connect(cfg, extensions=("httpfs", "ducklake"))
        ducklake_drop(cfg, variant, con)
        attach_ducklake(con, cfg, sc, variant)
        con.execute(f"CREATE TABLE lake.telemetry AS SELECT {COLUMNS} FROM read_parquet('{urls[0]}') LIMIT 0")
        for i in range(0, len(urls), batch):          # one commit per batch of files
            paths = ", ".join(f"'{u}'" for u in urls[i:i + batch])
            con.execute(f"CALL ducklake_add_data_files('lake', 'telemetry', [{paths}])")
        rec["metadata_bytes"] = ducklake_bytes(con, cfg, variant)
        rec["catalog"] = ducklake_kind(cfg)
        con.execute("DETACH lake")
        con.close()
        if not cfg.ducklake_postgres:                 # publish the file so another client can fetch a copy
            sc.cl.upload_file(ducklake_path(cfg, variant), sc.bucket, sc.check(f"{root}/_ducklake.db"))
    elif layout == "iceberg":
        from pyiceberg.exceptions import NamespaceAlreadyExistsError, NoSuchTableError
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
        tbl = iceberg_new_table(cat, sc, meta, files[0]["key"])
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

def scheme_keys(root, meta, dates, ids, pkt_of, q):
    """Exact object keys for query q under a variant's naming rule, with no LIST and no lookup.

    What the reader is assumed to know, all of it fixed when the lake is designed:
      the naming rule (this function), the variant's cut (meta: who shares a file, days per file, minutes per file),
      the dates that hold data (`dates`: the first day of every file period), the ids that exist (`ids`: packets,
      packet groups or channels) and, for per-channel files that span several days, each channel's packet (`pkt_of`).
    Returns None when the query has no time range to compute from.
    """
    if q.t0_ms is None:
        return None
    back = (meta["period_days"] - 1) * 86_400
    d0 = time.strftime("%Y-%m-%d", time.gmtime(q.t0_ms / 1000 - back))
    d1 = time.strftime("%Y-%m-%d", time.gmtime((q.t1_ms - 1) / 1000))
    key, chunk = meta["group_key"], int(meta["chunk_minutes"])
    if key == "pkt" and q.packets:
        want = sorted(q.packets)
    elif key == "ch" and q.channels:
        want = sorted(q.channels)
    elif key == "pg" and q.packets:
        want = sorted({meta["groups"][str(p)] for p in q.packets})
    else:
        want = [None] if key is None else list(ids)
    out = []
    for d in dates:
        if not d0 <= d <= d1:
            continue
        if chunk < 1440:                                    # several files a day, numbered by time of day
            day0 = calendar.timegm(time.strptime(d, "%Y-%m-%d")) * 1000
            lo = max(0, (q.t0_ms - day0) // (chunk * 60_000))
            hi = min(1440 // chunk - 1, (q.t1_ms - 1 - day0) // (chunk * 60_000))
            names = [f"part-{ck:04d}.parquet" for ck in range(int(lo), int(hi) + 1)]
        else:
            names = None
        for i in want:
            folder = f"{root}/telemetry/date={d}" + ("" if key is None else f"/{key}={i}")
            if names is not None:
                out += [f"{folder}/{n}" for n in names]
            elif key == "ch" and meta["period_days"] > 1:    # written one packet at a time, so the packet is in the name
                out.append(f"{folder}/part-{pkt_of[i]:04d}-0.parquet")
            else:
                out.append(f"{folder}/part-0000.parquet")
    return out


def hive_predicate(meta, q):
    """Path predicates for a query under a variant's partitioning. A file's date is the first day it covers."""
    parts = []
    if q.t0_ms is not None:
        back = (meta["period_days"] - 1) * 86_400
        d0 = time.strftime("%Y-%m-%d", time.gmtime(q.t0_ms / 1000 - back))
        d1 = time.strftime("%Y-%m-%d", time.gmtime((q.t1_ms - 1) / 1000))
        parts.append(f"date BETWEEN DATE '{d0}' AND DATE '{d1}'")
    key = meta["group_key"]
    if key == "pkt" and q.packets:
        parts.append(f"pkt IN ({', '.join(str(p) for p in sorted(q.packets))})")
    elif key == "ch" and q.channels:
        parts.append(f"ch IN ({', '.join(str(c) for c in sorted(q.channels))})")
    elif key == "pg" and q.packets:
        parts.append(f"pg IN ({', '.join(str(g) for g in sorted({meta['groups'][str(p)] for p in q.packets}))})")
    return parts


class Reader:
    """One client's view of one layout over one variant. `open()` is timed separately from the queries."""

    def __init__(self, cfg, variant, layout, profile=None, cold=True):
        self.cfg, self.variant, self.layout, self.profile, self.cold = cfg, variant, layout, profile, cold
        self.sc = s3mod.Scratch(cfg)
        self.meta = variant_meta(self.sc, variant)
        self.root = vroot(self.sc, variant)
        self.con = None
        self.src = None
        self._dates = None
        self._scheme = None

    def open(self):
        """Connect and do whatever a fresh client must do before its first query. Returns seconds and requests."""
        t0 = time.perf_counter()
        ext = {"hive": ("httpfs",), "index": ("httpfs",), "scheme": ("httpfs",), "ducklake": ("httpfs", "ducklake"),
               "iceberg": ("httpfs", "avro", "iceberg")}[self.layout]
        self.con = duck.connect(self.cfg, profile=self.profile, extensions=ext, cold=self.cold)
        duck.http_reset(self.con)
        extra = {}
        if self.layout == "scheme":
            # The fixed facts a scheme reader is built with: the dates that hold data, the ids that exist and each
            # channel's packet. A deployed client would have them as configuration (the channel dictionary and the
            # mission start date). Here they are read from the variant's manifests, inside the timed open, so the
            # cost of getting them is on the record and not hidden. Per-query numbers assume they are in hand.
            t1 = time.perf_counter()
            days = variant_days(self.sc, self.variant)
            fs = [f for d in days for f in d["files"]]
            self._scheme = (sorted(d["date"] for d in days), sorted({f["gid"] for f in fs if f.get("gid") is not None}),
                            {f["gid"]: f["pkt"] for f in fs if f.get("pkt") is not None})
            extra.update(scheme_setup_s=time.perf_counter() - t1, scheme_setup_requests=len(days) + 1,
                         scheme_setup_note="manifest GETs + 1 LIST, by boto3 (not in the DuckDB request counts)")
        if self.layout in ("hive", "index", "scheme"):
            self.src = f"read_parquet('{data_glob(self.sc, self.variant, self.meta)}', hive_partitioning = true)"
        elif self.layout == "ducklake":
            local = ducklake_path(self.cfg, self.variant)
            extra["catalog"] = ducklake_kind(self.cfg)
            if not self.cfg.ducklake_postgres and not os.path.exists(local):
                self.sc.cl.download_file(self.sc.bucket, f"{self.root}/_ducklake.db", local)   # built by another client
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
        return hive_predicate(self.meta, q)

    def direct_source(self, q):
        """Computed paths: the directories a query needs, worked out from the key scheme with no catalog and no
        walk of the tree. The client knows the scheme, the dates that exist and which packet or group a channel is
        in (the dictionary). File names inside a directory are not assumed, so each directory costs one small LIST.
        Returns None when the query gives nothing to compute from (no time range)."""
        if q.t0_ms is None:
            return None
        if self._dates is None:
            self._dates = sorted(d["date"] for d in variant_days(self.sc, self.variant))
        back = (self.meta["period_days"] - 1) * 86_400
        d0 = time.strftime("%Y-%m-%d", time.gmtime(q.t0_ms / 1000 - back))
        d1 = time.strftime("%Y-%m-%d", time.gmtime((q.t1_ms - 1) / 1000))
        dates = [d for d in self._dates if d0 <= d <= d1]
        key = self.meta["group_key"]
        ids = None
        if key == "pkt" and q.packets:
            ids = sorted(q.packets)
        elif key == "ch" and q.channels:
            ids = sorted(q.channels)
        elif key == "pg" and q.packets:
            ids = sorted({self.meta["groups"][str(p)] for p in q.packets})
        base = f"s3://{self.sc.bucket}/{self.root}/telemetry"
        if not dates:
            return None
        if key is None:
            globs = [f"{base}/date={d}/*.parquet" for d in dates]
        elif ids is None:
            globs = [f"{base}/date={d}/*/*.parquet" for d in dates]
        else:
            globs = [f"{base}/date={d}/{key}={i}/*.parquet" for d in dates for i in ids]
        return "read_parquet([" + ", ".join(f"'{g}'" for g in globs) + "], hive_partitioning = true)"

    def run(self, q, naive=False, direct=False):
        """Run query q. Returns (rows, measurements)."""
        where = list(q.where)
        if self.layout == "scheme":
            keys = scheme_keys(self.root, self.meta, *self._scheme, q)
            if keys is None:
                raise ValueError(f"{q.id} has no time range to compute keys from")
            if not keys:
                return [], dict(wall_s=0.0, files_selected=0)
            rows, m = duck.timed(self.con, q.sql("read_parquet([" + ", ".join(f"'s3://{self.sc.bucket}/{k}'" for k in keys)
                                                 + "])", where))
            m["files_selected"] = len(keys)
            return rows, m
        if direct:
            src = self.direct_source(q)
            if src is None:
                raise ValueError(f"{q.id} has no time range to compute paths from")
            return duck.timed(self.con, q.sql(src, where))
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
            for k in ("peak_buffer_bytes", "peak_temp_bytes", "rss_bytes"):      # peaks do not add up
                m[k] = max(m1.get(k, 0) or 0, m2.get(k, 0) or 0)
            m["cores_used"] = m["cpu_s"] / m["wall_s"] if m["wall_s"] > 0 else 0.0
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
