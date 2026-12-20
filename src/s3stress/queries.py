"""The query set for the layout comparison. Each query is a shape a telemetry user actually asks for.

A query names its channels and its time window separately from its SQL, because the layouts prune differently:
catalogs prune from statistics they hold, while a catalog-less client must turn the same facts into path predicates.
"""
import dataclasses
import hashlib
import io

import pyarrow.parquet as pq


@dataclasses.dataclass
class Query:
    id: str
    title: str
    select: str
    tail: str = ""
    channels: list = None        # None = every channel
    packets: set = None          # packets those channels live in
    t0_ms: int = None            # None = the whole dataset
    t1_ms: int = None

    @property
    def where(self):
        w = []
        if self.channels:
            w.append(f"channel_id IN ({', '.join(str(c) for c in self.channels)})" if len(self.channels) > 1
                     else f"channel_id = {self.channels[0]}")
        if self.t0_ms is not None:
            w.append(f"scet >= epoch_ms({self.t0_ms})::TIMESTAMPTZ AND scet < epoch_ms({self.t1_ms})::TIMESTAMPTZ")
        return w

    def sql(self, src, where):
        return f"SELECT {self.select} FROM {src} t" + (f" WHERE {' AND '.join(where)}" if where else "") + f" {self.tail}"


def build(sc, variant_root, days, wanted=None, rollup_days=30):
    """The queries for a variant with `days` day manifests (as returned by lake.variant_days)."""
    d = pq.read_table(io.BytesIO(sc.get(f"{variant_root}/dictionary.parquet")), columns=["channel_id", "name", "packet"])
    d = d.to_pylist()
    by_name = {r["name"]: r for r in d}
    pkts = sorted({r["packet"] for r in d})
    first = {p: min(r["channel_id"] for r in d if r["packet"] == p) for p in pkts}
    start = min(f["min_scet_ms"] for f in days[0]["files"]) // 86_400_000 * 86_400_000
    n = span_days(days)
    end = start + n * 86_400_000
    hour = 3_600_000
    mid = start + (n * 24 // 2) * hour
    one = by_name.get("PWR_BUS_V", d[0])
    five_p = [pkts[0], pkts[1], pkts[len(pkts) // 3], pkts[2 * len(pkts) // 3], pkts[-1]]
    five = [first[p] for p in five_p]
    wide_p = pkts[min(8, len(pkts) - 1)]
    wide = sorted(r["channel_id"] for r in d if r["packet"] == wide_p)
    roll_end = min(end, start + rollup_days * 86_400_000)
    week_end = min(end, start + 7 * 86_400_000)
    asof = mid + 30 * 60_000
    qs = [
        Query("q1_point_1h", "One channel, one hour (a plot)", "epoch_ms(scet) AS ms, dn, eu", "ORDER BY ms",
              [one["channel_id"]], {one["packet"]}, mid, mid + hour),
        Query("q2_multi_1h", "Five channels in five packets, one hour", "channel_id, epoch_ms(scet) AS ms, dn",
              "ORDER BY channel_id, ms", five, set(five_p), mid, mid + hour),
        Query("q3_rollup", f"One channel, hourly min/max/mean over {(roll_end - start) // 86_400_000} days",
              "epoch_ms(date_trunc('hour', scet)) AS h, count(*) AS n, min(eu), max(eu), avg(eu)", "GROUP BY h ORDER BY h",
              [one["channel_id"]], {one["packet"]}, start, roll_end),
        Query("q4_asof", "Latest value of every channel at an instant (a display snapshot)",
              "channel_id, epoch_ms(max(scet)) AS ms, arg_max(dn, scet) AS dn", "GROUP BY channel_id ORDER BY channel_id",
              None, None, asof - 300_000, asof),
        Query("q5_day_scan", "Every channel for one day (scan throughput)",
              "channel_id, count(*) AS n, min(dn), max(dn)", "GROUP BY channel_id ORDER BY channel_id",
              None, None, mid // 86_400_000 * 86_400_000, mid // 86_400_000 * 86_400_000 + 86_400_000),
        Query("q6_packet_week", f"One packet's {len(wide)} channels over {(week_end - start) // 86_400_000} days",
              "channel_id, count(*) AS n, sum(dn)", "GROUP BY channel_id ORDER BY channel_id",
              wide, {wide_p}, start, week_end),
        Query("q7_count_all", "Row count of the whole table", "count(*) AS n"),
    ]
    if wanted:
        unknown = set(wanted) - {q.id for q in qs}
        if unknown:
            raise ValueError(f"unknown queries {sorted(unknown)}; have {[q.id for q in qs]}")
        qs = [q for q in qs if q.id in wanted]
    return qs


def span_days(days):
    """Whole days of data a variant holds (a manifest can cover several days when files span more than one)."""
    lo = min(f["min_scet_ms"] for d in days for f in d["files"]) // 86_400_000
    hi = max(f["max_scet_ms"] for d in days for f in d["files"]) // 86_400_000
    return int(hi - lo + 1)


def digest(rows):
    """Order-sensitive fingerprint of a result, with floats rounded so summation order cannot change it."""
    h = hashlib.sha256()
    for r in rows:
        h.update(repr(tuple(float(f"{v:.9g}") if isinstance(v, float) else v for v in r)).encode())
    return h.hexdigest()[:16]
