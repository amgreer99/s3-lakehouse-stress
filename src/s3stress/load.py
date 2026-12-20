"""The load generator: N parallel S3 requests from this client for a fixed time, with per-request latencies.

Work is spread over processes (one per core at most) and threads inside each, so the Python interpreter is not the
limit until the machine's cores are. Client CPU is recorded with every step: a step at over ~85 % CPU measured the
client, not the storage, and the report flags it.

Workers send no retries, so every failed request is counted as an error instead of being hidden.
"""
import math
import multiprocessing as mp
import os
import random
import threading
import time

import numpy as np
import psutil

from . import s3 as s3mod
from .resources import host_cpu, host_cpu_pct, net_bytes
from .results import percentiles

CTX = mp.get_context("spawn")       # the same start method on Linux and macOS
CHUNK = 1 << 20


def _payload(size, seed):
    return np.random.default_rng(seed).bytes(size)      # incompressible, so the storage cannot cheat by compressing


def _do(cl, bucket, spec, op, body, rnd, wid, tid, i):
    """One request. Returns (bytes moved, time to first byte or None, key written or None)."""
    if op == "put":
        key = f"{spec['prefix']}/w{wid:03d}-t{tid:03d}-{i:08d}"
        cl.put_object(Bucket=bucket, Key=key, Body=body)
        return len(body), None, key
    if op == "get":
        t0 = time.perf_counter()
        r = cl.get_object(Bucket=bucket, Key=rnd.choice(spec["keys"]))
        ttfb = time.perf_counter() - t0
        n = 0
        for chunk in r["Body"].iter_chunks(CHUNK):
            n += len(chunk)
        return n, ttfb, None
    if op == "range":
        length = spec["range_len"]
        off = rnd.randrange(0, max(1, spec["object_size"] - length))
        t0 = time.perf_counter()
        r = cl.get_object(Bucket=bucket, Key=rnd.choice(spec["keys"]), Range=f"bytes={off}-{off + length - 1}")
        ttfb = time.perf_counter() - t0
        n = 0
        for chunk in r["Body"].iter_chunks(CHUNK):
            n += len(chunk)
        return n, ttfb, None
    if op == "head":
        cl.head_object(Bucket=bucket, Key=rnd.choice(spec["keys"]))
        return 0, None, None
    if op == "list":
        r = cl.list_objects_v2(Bucket=bucket, Prefix=spec["list_prefix"], MaxKeys=1000)
        return r.get("KeyCount", 0), None, None
    raise ValueError(op)


def _worker(args):
    cfg, spec, wid, threads, t_start, t_end = args
    sc = s3mod.Scratch(cfg, pool=threads + 2, retries=1)          # max_attempts=1: no retries
    if "prefix" in spec:
        sc.check(spec["prefix"] + "/x")
    body = _payload(spec["size"], wid) if spec["op"] in ("put", "mixed") else None
    lock = threading.Lock()
    out = dict(lat=[], ttfb=[], bytes=0, errors={}, written=[], ops={})

    def loop(tid):
        rnd = random.Random(wid * 1000 + tid)
        lat, ttfb, nbytes, errors, written, ops = [], [], 0, {}, [], {}
        while time.time() < t_start:
            time.sleep(0.005)
        i = 0
        while time.time() < t_end:
            op = spec["op"]
            if op == "mixed":
                op = "get" if (spec["keys"] and rnd.random() < spec.get("get_fraction", 0.7)) else "put"
            t0 = time.perf_counter()
            try:
                n, fb, key = _do(sc.cl, sc.bucket, spec, op, body, rnd, wid, tid, i)
                lat.append(time.perf_counter() - t0)
                nbytes += n
                ops[op] = ops.get(op, 0) + 1
                if fb is not None:
                    ttfb.append(fb)
                if key is not None:
                    written.append(key)
            except Exception as e:                                     # counted, never retried
                code = getattr(e, "response", {}).get("Error", {}).get("Code") or type(e).__name__
                errors[code] = errors.get(code, 0) + 1
            i += 1
        with lock:
            out["lat"] += lat
            out["ttfb"] += ttfb
            out["bytes"] += nbytes
            out["written"] += written
            for k, v in errors.items():
                out["errors"][k] = out["errors"].get(k, 0) + v
            for k, v in ops.items():
                out["ops"][k] = out["ops"].get(k, 0) + v

    ts = [threading.Thread(target=loop, args=(t,)) for t in range(threads)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    out["lat"] = np.asarray(out["lat"], dtype=np.float32)
    out["ttfb"] = np.asarray(out["ttfb"], dtype=np.float32)
    return out


def run_load(cfg, spec, concurrency, duration_s, max_procs=None):
    """Run `spec` at `concurrency` parallel requests for `duration_s`. Returns (summary dict, keys written).

    spec keys: op (put | get | range | head | list | mixed), size, prefix (for puts), keys (for reads),
    range_len and object_size (for range), list_prefix (for list), get_fraction (for mixed).
    """
    concurrency = int(min(concurrency, cfg.limits["max_concurrency"]))
    cores = len(psutil.Process().cpu_affinity()) if hasattr(psutil.Process(), "cpu_affinity") else (os.cpu_count() or 1)
    procs = max(1, min(concurrency, max_procs or cores))
    per = [concurrency // procs + (1 if i < concurrency % procs else 0) for i in range(procs)]
    t_start = time.time() + 1.5 + 0.2 * procs                     # let every process build its client first
    t_end = t_start + duration_s
    with CTX.Pool(procs) as pool:
        job = pool.map_async(_worker, [(cfg, spec, w, per[w], t_start, t_end) for w in range(procs)])
        # Read the machine's counters at the load's own start and end, not around worker start-up and tear-down,
        # so client CPU is not diluted by the idle seconds either side.
        time.sleep(max(0.0, t_start - time.time()))
        cpu0, net0 = host_cpu(), net_bytes()
        time.sleep(max(0.0, t_end - time.time()))
        cpu, net1 = host_cpu_pct(cpu0, host_cpu()), net_bytes()
        parts = job.get()
    lat = np.concatenate([p["lat"] for p in parts]) if parts else np.array([])
    ttfb = np.concatenate([p["ttfb"] for p in parts]) if parts else np.array([])
    errors = {}
    ops = {}
    for p in parts:
        for k, v in p["errors"].items():
            errors[k] = errors.get(k, 0) + v
        for k, v in p["ops"].items():
            ops[k] = ops.get(k, 0) + v
    n_ok, n_err = int(len(lat)), int(sum(errors.values()))
    nbytes = int(sum(p["bytes"] for p in parts))
    throttled = sum(v for k, v in errors.items() if k in ("SlowDown", "503", "ServiceUnavailable", "RequestLimitExceeded"))
    s = dict(op=spec["op"], concurrency=concurrency, procs=procs, duration_s=float(duration_s),
             object_size=spec.get("size") or spec.get("range_len") or 0,
             n_ok=n_ok, n_errors=n_err, n_throttled=int(throttled),
             error_rate=(n_err / (n_ok + n_err)) if (n_ok + n_err) else 0.0,
             errors=errors or None, ops=ops or None,
             ops_per_s=n_ok / duration_s, mib_per_s=nbytes / 2**20 / duration_s, bytes=nbytes,
             client_cpu_pct=float(cpu), client_limited=bool(cpu >= 85.0),
             nic_mib_per_s=((net1[1] - net0[1]) + (net1[0] - net0[0])) / 2**20 / max(duration_s, 1e-9),
             **percentiles(lat))
    if len(ttfb):
        s["ttfb_p50_ms"] = float(np.percentile(ttfb, 50) * 1000)
        s["ttfb_p99_ms"] = float(np.percentile(ttfb, 99) * 1000)
    written = [k for p in parts for k in p["written"]]
    return s, written


def should_stop(cfg, summary):
    return summary["error_rate"] > cfg.limits["stop_error_rate"]


def fmt(s):
    return (f"{s['op']:<6} size={s['object_size']:>10,} conc={s['concurrency']:>4} "
            f"{s['ops_per_s']:>9.1f} ops/s {s['mib_per_s']:>9.1f} MiB/s "
            f"p50={s['p50_ms'] or 0:.1f} p99={s['p99_ms'] or 0:.1f} ms err={s['error_rate']:.3%} cpu={s['client_cpu_pct']:.0f}%")
