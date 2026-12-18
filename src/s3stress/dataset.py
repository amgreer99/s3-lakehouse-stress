"""The synthetic dataset: where it lives in the source bucket and how it is written.

Layout (the project's accepted telemetry layout: one file per day and packet, sorted by channel then time,
row groups of 122,880 rows, zstd, Parquet V2 pages, delta-encoded timestamps and raw values):

    <prefix>/datasets/<name>/manifest.json
    <prefix>/datasets/<name>/dictionary.parquet
    <prefix>/datasets/<name>/_days/date=YYYY-MM-DD.json          one per finished day: every file with its statistics
    <prefix>/datasets/<name>/telemetry/date=YYYY-MM-DD/pkt=N/part-0.parquet

`date` and `pkt` exist only in the key. Inside the file the columns are channel_id, packet, scet, ert, dn, eu.
Everything is synthetic.
"""
import datetime as dt
import io
import json

import pyarrow as pa
import pyarrow.parquet as pq

ROW_GROUP = 122_880
PARQUET_OPTS = dict(
    compression="zstd", data_page_version="2.0", row_group_size=ROW_GROUP, write_statistics=True,
    use_dictionary=["channel_id", "packet", "eu"],
    column_encoding={"scet": "DELTA_BINARY_PACKED", "ert": "DELTA_BINARY_PACKED", "dn": "DELTA_BINARY_PACKED"},
)


def scale_for(cfg, days=None):
    from lakehouse_testbed.scale import Scale
    d = cfg.dataset
    return Scale(start=d.get("start", "2026-01-01T00:00:00Z"), duration_s=int(days or d.get("days", 1)) * 86_400,
                 seed=int(d.get("seed", 0)), bulk_packets=int(d.get("bulk_packets", 166)),
                 rate_scale=int(d.get("rate_scale", 1)))


def root(cfg):
    return cfg.source.key("datasets", cfg.dataset_name)


def file_key(cfg, date, pkt):
    return f"{root(cfg)}/telemetry/date={date}/pkt={pkt}/part-0.parquet"


def day_key(cfg, date):
    return f"{root(cfg)}/_days/date={date}.json"


def parquet_bytes(table, **over):
    buf = io.BytesIO()
    pq.write_table(table, buf, **{**PARQUET_OPTS, **over})
    return buf.getvalue()


def file_stats(table):
    """Statistics the catalog-less index needs, taken from the table before it is written."""
    import pyarrow.compute as pc
    mm_c = pc.min_max(table.column("channel_id")).as_py()
    mm_t = pc.min_max(table.column("scet").cast(pa.timestamp("ms", tz="UTC")).cast(pa.int64())).as_py()
    return dict(rows=table.num_rows, min_channel=mm_c["min"], max_channel=mm_c["max"],
                min_scet_ms=mm_t["min"], max_scet_ms=mm_t["max"])


def dates(scale):
    d0 = scale.start_dt.date()
    return [(d0 + dt.timedelta(days=i)).isoformat() for i in range(scale.duration_s // 86_400)]


def read_manifest(cl, cfg):
    try:
        return json.loads(cl.get_object(Bucket=cfg.source.bucket, Key=f"{root(cfg)}/manifest.json")["Body"].read())
    except cl.exceptions.NoSuchKey:
        return None


def read_days(cl, cfg, want_dates=None):
    """[{date, files:[{key, pkt, rows, bytes, ...}]}] for finished days, in date order."""
    import concurrent.futures as cf
    from . import s3 as s3mod
    keys = sorted(k for k in s3mod.list_keys(cl, cfg.source.bucket, f"{root(cfg)}/_days/") if k.endswith(".json"))
    if want_dates is not None:
        want = set(want_dates)
        keys = [k for k in keys if k.rsplit("date=", 1)[1][:-5] in want]

    def get(k):
        return json.loads(cl.get_object(Bucket=cfg.source.bucket, Key=k)["Body"].read())
    with cf.ThreadPoolExecutor(16) as ex:
        return list(ex.map(get, keys))
