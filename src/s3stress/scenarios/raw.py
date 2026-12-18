"""Layer 1: raw S3 behaviour with no query engine in the way.

Each scenario answers one question:
  raw.net      What is the fastest this client can move bytes to and from the bucket (the link ceiling)?
  raw.sizes    How do throughput and latency depend on object size and parallelism?
  raw.range    How fast are ranged reads, which is what a Parquet reader actually does?
  raw.list     How does listing time grow with the number of keys, and what does deleting them cost?
  raw.ramp     At what parallelism does throughput stop growing or errors start?
  raw.soak     How steady are latency and throughput over a long run?
"""
import concurrent.futures as cf
import time

from .. import s3 as s3mod
from ..load import fmt, run_load, should_stop
from . import scenario

KIB, MIB = 1 << 10, 1 << 20


def _sweep(run, p, sizes, concurrencies, duration_s, tag):
    sc = s3mod.Scratch(run.cfg)
    base = sc.key("runs", run.run_id, tag)
    for size in sizes:
        stop = False
        for conc in concurrencies:
            if stop:
                break
            prefix = f"{base}/s{size}-c{conc}"
            put, written = run_load(run.cfg, dict(op="put", size=size, prefix=prefix), conc, duration_s)
            run.record(**put)
            run.log("  " + fmt(put))
            if written:
                get, _ = run_load(run.cfg, dict(op="get", size=size, keys=written), conc, duration_s)
                run.record(**get)
                run.log("  " + fmt(get))
                stop = should_stop(run.cfg, get)
            t0 = time.perf_counter()
            n = sc.delete_keys(written)
            dt = time.perf_counter() - t0
            run.record(op="delete_batch", object_size=size, concurrency=8, n_ok=n, duration_s=dt,
                       ops_per_s=n / dt if dt else 0.0)
            if should_stop(run.cfg, put) or stop:
                run.log(f"  stopping the sweep for size {size}: error rate passed the configured limit")
                run.record(op="stop", object_size=size, concurrency=conc, note="error rate limit reached")
                stop = True


@scenario("raw.net", "Link ceiling: large objects at rising parallelism until throughput stops growing")
def net(run, p):
    _sweep(run, p, [int(p.get("object_mib", 64)) * MIB], p.get("concurrency", [1, 2, 4, 8, 16, 32]),
           p.get("duration_s", 15), "net")


@scenario("raw.sizes", "PUT and GET throughput and latency across object sizes and parallelism")
def sizes(run, p):
    _sweep(run, p, [int(k * KIB) for k in p.get("sizes_kib", [1, 64, 1024, 8192, 65536])],
           p.get("concurrency", [1, 8, 32, 128]), p.get("duration_s", 15), "sizes")


@scenario("raw.range", "Ranged GETs inside a large object (what a Parquet reader does)")
def ranged(run, p):
    sc = s3mod.Scratch(run.cfg)
    size = int(p.get("object_mib", 256)) * MIB
    key = sc.key("runs", run.run_id, "range", "big.bin")
    import io
    import numpy as np
    from boto3.s3.transfer import TransferConfig
    t0 = time.perf_counter()
    sc.cl.upload_fileobj(io.BytesIO(np.random.default_rng(0).bytes(size)), sc.bucket, key,
                         Config=TransferConfig(multipart_chunksize=16 * MIB, max_concurrency=8))
    dt = time.perf_counter() - t0
    run.record(op="multipart_put", object_size=size, concurrency=8, duration_s=dt, mib_per_s=size / MIB / dt, n_ok=1)
    try:
        for rl in p.get("range_kib", [64, 1024, 8192]):
            for conc in p.get("concurrency", [1, 8, 32]):
                s, _ = run_load(run.cfg, dict(op="range", keys=[key], object_size=size, range_len=int(rl * KIB)),
                                conc, p.get("duration_s", 15))
                run.record(**s)
                run.log("  " + fmt(s))
                if should_stop(run.cfg, s):
                    break
    finally:
        sc.delete_keys([key])


def _populate(sc, keys, workers=64):
    def one(k):
        sc.cl.put_object(Bucket=sc.bucket, Key=sc.check(k), Body=b"x")
    with cf.ThreadPoolExecutor(workers) as ex:
        list(ex.map(one, keys))


@scenario("raw.list", "Listing time against key count and key shape, and the cost of deleting them")
def listing(run, p):
    sc = s3mod.Scratch(run.cfg)
    base = sc.key("runs", run.run_id, "list")
    for n in p.get("key_counts", [1000, 10000, 100000]):
        for shape in p.get("shapes", ["flat", "nested"]):
            pre = f"{base}/{shape}-{n}"
            if shape == "flat":
                keys = [f"{pre}/k{i:09d}" for i in range(n)]
            else:   # date=/pkt=/file, 172 packets a day like the telemetry layout
                keys = [f"{pre}/date={i // 172 // 10:05d}/pkt={i // 10 % 172}/f{i % 10}.parquet" for i in range(n)]
            t0 = time.perf_counter()
            _populate(sc, keys)
            dt = time.perf_counter() - t0
            run.record(op="populate", shape=shape, n_keys=n, concurrency=64, duration_s=dt, ops_per_s=n / dt)
            for rep in range(int(p.get("repeats", 3))):
                t0 = time.perf_counter()
                pages = found = 0
                for page in sc.cl.get_paginator("list_objects_v2").paginate(Bucket=sc.bucket, Prefix=pre + "/"):
                    pages += 1
                    found += page.get("KeyCount", 0)
                dt = time.perf_counter() - t0
                run.record(op="list_all", shape=shape, n_keys=n, repeat=rep, pages=pages, found=found, duration_s=dt,
                           keys_per_s=found / dt if dt else 0.0, ms_per_page=dt * 1000 / max(pages, 1))
            t0 = time.perf_counter()
            r = sc.cl.list_objects_v2(Bucket=sc.bucket, Prefix=pre + "/", Delimiter="/")
            run.record(op="list_delimiter", shape=shape, n_keys=n, duration_s=time.perf_counter() - t0,
                       found=len(r.get("CommonPrefixes", [])) + r.get("KeyCount", 0))
            t0 = time.perf_counter()
            deleted = sc.delete_keys(keys)
            dt = time.perf_counter() - t0
            run.record(op="delete_batch", shape=shape, n_keys=n, concurrency=8, n_ok=deleted, duration_s=dt,
                       ops_per_s=deleted / dt if dt else 0.0)
            run.log(f"  list {shape} n={n:,}: populated, listed and deleted")


@scenario("raw.ramp", "Mixed reads and writes at doubling parallelism until errors or a plateau")
def ramp(run, p):
    sc = s3mod.Scratch(run.cfg)
    size = int(p.get("object_kib", 1024)) * KIB
    prefix = sc.key("runs", run.run_id, "ramp")
    seed, keys = run_load(run.cfg, dict(op="put", size=size, prefix=prefix + "/seed"), 8, p.get("seed_s", 5))
    conc, flat, best = int(p.get("start", 1)), 0, 0.0
    try:
        while conc <= min(int(p.get("max", 256)), run.cfg.limits["max_concurrency"]):
            s, w = run_load(run.cfg, dict(op="mixed", size=size, prefix=f"{prefix}/c{conc}", keys=keys,
                                          get_fraction=p.get("get_fraction", 0.7)), conc, p.get("duration_s", 20))
            run.record(**s)
            run.log("  " + fmt(s))
            sc.delete_keys(w)
            if should_stop(run.cfg, s):
                run.record(op="stop", concurrency=conc, note="error rate limit reached")
                run.log("  ramp stopped: error rate passed the configured limit")
                break
            flat = flat + 1 if s["mib_per_s"] < best * (1 + run.cfg.limits["plateau_gain"]) else 0
            best = max(best, s["mib_per_s"])
            if flat >= 2:
                run.record(op="stop", concurrency=conc, note="throughput plateau")
                run.log("  ramp stopped: throughput stopped growing")
                break
            conc *= 2
    finally:
        sc.delete_keys(keys)


@scenario("raw.soak", "Steady mixed load for a long time, recorded in intervals, to see variance and tail latency")
def soak(run, p):
    sc = s3mod.Scratch(run.cfg)
    size = int(p.get("object_kib", 1024)) * KIB
    prefix = sc.key("runs", run.run_id, "soak")
    _, keys = run_load(run.cfg, dict(op="put", size=size, prefix=prefix + "/seed"), 8, p.get("seed_s", 5))
    interval, total = int(p.get("interval_s", 60)), int(p.get("duration_s", 3600))
    try:
        for i in range(max(1, total // interval)):
            s, w = run_load(run.cfg, dict(op="mixed", size=size, prefix=f"{prefix}/i{i}", keys=keys,
                                          get_fraction=p.get("get_fraction", 0.7)), int(p.get("concurrency", 16)), interval)
            run.record(interval=i, **s)
            run.log(f"  [{i + 1}/{max(1, total // interval)}] " + fmt(s))
            sc.delete_keys(w)
            if should_stop(run.cfg, s):
                run.record(op="stop", interval=i, note="error rate limit reached")
                break
    finally:
        sc.delete_keys(keys)
