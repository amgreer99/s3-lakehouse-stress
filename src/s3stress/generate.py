"""Step 1 of 2: populate the source bucket with synthetic telemetry. This is the only code that writes there.

It is separate from testing on purpose. Run it once; every test run afterwards only reads this dataset.
Days are independent, so the work spreads over cores, and a day already finished is skipped on restart.
"""
import json
import multiprocessing as mp
import time

from . import dataset as ds
from . import s3 as s3mod

CTX = mp.get_context("spawn")
_G = {}


def _init(cfg, scale):
    from lakehouse_testbed.model import Spacecraft
    _G["cfg"], _G["sc"], _G["cl"] = cfg, Spacecraft(scale), s3mod.source_writer(cfg, pool=4)


def _one(task):
    from lakehouse_testbed import generate as g
    date, t0, pkt = task
    cfg, sc, cl = _G["cfg"], _G["sc"], _G["cl"]
    tbl = g.rows(sc, t0, t0 + 86_400_000, packets=[pkt])
    body = ds.parquet_bytes(tbl)
    key = ds.file_key(cfg, date, pkt)
    cl.put_object(Bucket=cfg.source.bucket, Key=key, Body=body)
    return dict(date=date, pkt=pkt, key=key, bytes=len(body), **ds.file_stats(tbl))


def generate(cfg, days=None, workers=None, log=print):
    import psutil
    from lakehouse_testbed import __version__ as tb_version
    from lakehouse_testbed import generate as g
    from lakehouse_testbed.model import Spacecraft
    from lakehouse_testbed.scale import MODEL_VERSION
    scale = ds.scale_for(cfg, days)
    sc = Spacecraft(scale)
    cl = s3mod.source_writer(cfg)
    bucket, root = cfg.source.bucket, ds.root(cfg)
    all_dates = ds.dates(scale)
    old = ds.read_manifest(cl, cfg)
    if old and {k: v for k, v in old["scale"].items() if k != "duration_s"} != \
            {k: v for k, v in scale.to_dict().items() if k != "duration_s"}:
        raise SystemExit(f"a dataset named {cfg.dataset_name!r} with different settings already exists at "
                         f"s3://{bucket}/{root}. Choose another [dataset] name, or delete that prefix yourself.")
    done = {d["date"] for d in ds.read_days(cl, cfg)}
    todo = [d for d in all_dates if d not in done]
    log(f"dataset {cfg.dataset_name}: {len(sc.channels):,} channels in {len(sc.packets)} packets, "
        f"{sc.points_per_second:,.1f} points/s, {len(all_dates)} days; {len(done & set(all_dates))} already done, {len(todo)} to write")
    log(f"writing to s3://{bucket}/{root}/  (synthetic data only)")
    cl.put_object(Bucket=bucket, Key=f"{root}/dictionary.parquet", Body=ds.parquet_bytes(
        g.dictionary(sc), use_dictionary=True, column_encoding=None, row_group_size=None))
    packets = sorted(sc.packets)
    workers = workers or psutil.cpu_count(logical=True) or 1
    t_start, rows, nbytes = time.time(), 0, 0
    if todo:
        with CTX.Pool(workers, initializer=_init, initargs=(cfg, scale)) as pool:
            for date in todo:                           # one day at a time, so a finished day is always complete
                t0 = int(sc.scale.start_ms + all_dates.index(date) * 86_400_000)
                td = time.time()
                files = sorted(pool.imap_unordered(_one, [(date, t0, p) for p in packets], chunksize=2),
                               key=lambda f: f["pkt"])
                cl.put_object(Bucket=bucket, Key=ds.day_key(cfg, date), Body=json.dumps(dict(date=date, files=files)))
                rows += sum(f["rows"] for f in files)
                nbytes += sum(f["bytes"] for f in files)
                log(f"  {date}: {len(files)} files, {sum(f['rows'] for f in files):,} rows, "
                    f"{sum(f['bytes'] for f in files) / 1e6:,.1f} MB in {time.time() - td:.1f} s")
    days_meta = ds.read_days(cl, cfg)
    tot_rows = sum(f["rows"] for d in days_meta for f in d["files"])
    tot_bytes = sum(f["bytes"] for d in days_meta for f in d["files"])
    manifest = dict(
        synthetic=True, name=cfg.dataset_name, model_version=MODEL_VERSION, generator_version=tb_version,
        scale={**scale.to_dict(), "duration_s": len(days_meta) * 86_400},
        channels=len(sc.channels), packets=len(packets), points_per_second=sc.points_per_second,
        days=len(days_meta), first_date=days_meta[0]["date"] if days_meta else None,
        last_date=days_meta[-1]["date"] if days_meta else None,
        files=sum(len(d["files"]) for d in days_meta), rows=tot_rows, bytes=tot_bytes,
        bytes_per_row=round(tot_bytes / tot_rows, 3) if tot_rows else None,
        layout="telemetry/date=YYYY-MM-DD/pkt=N/part-0.parquet", sort="channel_id, scet", row_group_rows=ds.ROW_GROUP,
    )
    cl.put_object(Bucket=bucket, Key=f"{root}/manifest.json", Body=json.dumps(manifest, indent=2))
    el = time.time() - t_start
    log(f"done: {manifest['days']} days, {manifest['files']:,} files, {tot_rows:,} rows, {tot_bytes / 1e9:,.2f} GB "
        f"({manifest['bytes_per_row']} bytes a row)" + (f"; this pass wrote {rows:,} rows in {el:,.0f} s "
                                                       f"({rows / el / 1e6:,.1f} M rows/s)" if rows else ""))
    return manifest
