"""raw.warp: the same raw S3 questions asked by an independent open-source tool, MinIO's warp (Go, AGPL).

Why: the built-in load generator is Python and one machine. warp drives far more parallel requests per core, and a
second tool that agrees with the first is worth more than either alone. Install: https://github.com/minio/warp
(a release binary, or `go install github.com/minio/warp@latest`), then set [tools] warp = "/path/to/warp".

Safety. warp's default is to DELETE EVERYTHING in its bucket before and after a run. This wrapper never lets that
happen: it always passes --noclear and a --prefix under the scratch prefix (checked by the same guard as every
other write), passes through only an allowlist of extra flags, and removes only that prefix afterwards. Verified on
the local stand-in: objects elsewhere in the bucket were untouched. Credentials go to warp in its environment,
never on the command line or into the log.

This loads the storage as hard as raw.ramp does: the quiet-window rule applies, and `concurrent` is capped by
[limits] max_concurrency.
"""
import json
import os
import subprocess
import urllib.parse

from .. import s3 as s3mod
from . import scenario

OPS = ("get", "put", "mixed", "stat", "list", "delete")
# extra_args is an allowlist: only these warp flags may be passed through, and nothing else. A blocklist cannot be
# trusted here, because the flag parser accepts -flag, --flag, -flag=value and --flag=value alike, and one missed
# spelling of --bucket or --noprefix would point warp's clearing at shared data. True = the flag takes a value.
ALLOWED_EXTRA = {"get-distrib": True, "put-distrib": True, "stat-distrib": True, "delete-distrib": True,
                 "autoterm": False, "autoterm.dur": True, "autoterm.pct": True, "obj.randsize": False,
                 "range": False, "analyze.dur": True, "analyze.skip": True}


def check_extra_args(extra):
    """Validate extra_args against the allowlist. Returns the arguments normalised to --name[=value] form."""
    out, want_value = [], None
    for raw in extra:
        arg = str(raw)
        if want_value:                                # the value of the previous flag
            if arg.startswith("-") and not arg.lstrip("-").replace(".", "").isdigit():
                raise s3mod.GuardError(f"extra_args: --{want_value} needs a value, got {arg!r}")
            out[-1] += "=" + arg
            want_value = None
            continue
        if not arg.startswith("-"):
            raise s3mod.GuardError(f"extra_args: {arg!r} is not a flag; positional arguments are not allowed")
        name, eq, value = arg.lstrip("-").partition("=")
        if name not in ALLOWED_EXTRA:
            raise s3mod.GuardError(f"extra_args: {arg!r} is not allowed. The wrapper owns the bucket, prefix, hosts, "
                                   f"credentials and clearing; allowed flags are {sorted(ALLOWED_EXTRA)}")
        takes = ALLOWED_EXTRA[name]
        if eq and not takes:
            raise s3mod.GuardError(f"extra_args: --{name} takes no value")
        out.append(f"--{name}" + (f"={value}" if eq else ""))
        if takes and not eq:
            want_value = name
    if want_value:
        raise s3mod.GuardError(f"extra_args: --{want_value} needs a value")
    return out


def _read_result(path):
    import pyarrow as pa
    return json.loads(pa.input_stream(path, compression="zstd").read())


def _rows(result):
    """One row per operation type from warp's own analysis."""
    out = []
    for op, r in sorted((result.get("by_op_type") or {}).items()):
        tp = r.get("throughput") or {}
        ms = max(1, int(tp.get("measure_duration_millis") or 0))
        row = dict(op=f"warp_{op.lower()}", concurrency=r.get("concurrency"), n_ok=r.get("total_requests"),
                   n_errors=r.get("total_errors"), bytes=tp.get("bytes"), duration_s=ms / 1000.0,
                   ops_per_s=(tp.get("ops") or 0) * 1000.0 / ms, mib_per_s=(tp.get("bytes") or 0) / 2**20 * 1000.0 / ms)
        total = (row["n_ok"] or 0) + (row["n_errors"] or 0)
        row["error_rate"] = (row["n_errors"] or 0) / total if total else 0.0
        rbc = r.get("requests_by_client") or {}
        reqs = [e.get("single_sized_requests") for v in (rbc.values() if isinstance(rbc, dict) else [])
                for e in (v if isinstance(v, list) else [v]) if isinstance(e, dict)]
        reqs = [x for x in reqs if x]
        if reqs:                                   # one client here; with several, take the worst tail
            x = max(reqs, key=lambda x: x.get("dur_99_millis") or 0)
            row.update(p50_ms=x.get("dur_median_millis"), p90_ms=x.get("dur_90_millis"), p99_ms=x.get("dur_99_millis"),
                       max_ms=x.get("slowest_millis"), mean_ms=x.get("dur_avg_millis"), object_size=x.get("obj_size"))
            fb = x.get("first_byte") or {}
            if fb:
                row.update(ttfb_p50_ms=fb.get("median_millis"), ttfb_p99_ms=fb.get("p99_millis"))
        out.append(row)
    return out


@scenario("raw.warp", "Raw S3 load from MinIO warp, confined to the scratch prefix (an independent cross-check)")
def warp(run, p):
    cfg = run.cfg
    binary = str(cfg.tools.get("warp", "")).strip()
    if not binary or not os.path.exists(binary):
        raise RuntimeError("warp is not configured. Install it (https://github.com/minio/warp) and set [tools] warp = "
                           "\"/path/to/warp\" in config.toml, or delete this step.")
    sc = s3mod.Scratch(cfg)
    op = p.get("op", "mixed")
    if op not in OPS:
        raise ValueError(f"op must be one of {OPS}")
    extra = check_extra_args(p.get("extra_args", []))
    prefix = sc.check(sc.key("warp", f"{run.run_id}-{run.ctx.get('step', 'warp')}")) + "/"
    key, sec, tok = s3mod.credentials(cfg, cfg.scratch.profile)
    env = dict(os.environ, WARP_ACCESS_KEY=key, WARP_SECRET_KEY=sec)
    if tok:
        env["WARP_SESSION_TOKEN"] = tok
    if cfg.ca_bundle:
        env["SSL_CERT_FILE"] = cfg.ca_bundle
    if cfg.endpoint_url:
        u = urllib.parse.urlparse(cfg.endpoint_url)
        host, tls = u.netloc, u.scheme == "https"
    else:
        host, tls = f"s3.{cfg.region}.amazonaws.com", True
    out_dir = os.path.join(run.dir, "warp")
    os.makedirs(out_dir, exist_ok=True)
    levels = p.get("concurrent", [16])
    levels = levels if isinstance(levels, list) else [levels]
    from .. import lake
    lake.claim(sc, prefix.rstrip("/"))            # so `cleanup` can tell whose prefix this is if the run is killed
    try:
        for conc in levels:
            conc = int(min(int(conc), cfg.limits["max_concurrency"]))
            bench = os.path.join(out_dir, f"{run.ctx.get('step', 'warp')}-{op}-{conc}")
            cmd = [binary, op, "--host", host, "--bucket", sc.bucket, "--prefix", prefix.rstrip("/"), "--noclear",
                   "--region", cfg.region, "--lookup", "path" if cfg.addressing_style == "path" else "host",
                   "--concurrent", str(conc), "--duration", str(p.get("duration", "1m")),
                   "--obj.size", str(p.get("obj_size", "1MiB")), "--benchdata", bench, "--no-color"]
            if op in ("get", "mixed", "stat", "list", "delete"):
                cmd += ["--objects", str(int(p.get("objects", 2500)))]
            if tls:
                cmd.append("--tls")
            if not cfg.verify_tls:
                cmd.append("--insecure")
            cmd += extra
            run.log(f"  warp {op} at {conc} parallel: {' '.join(cmd[1:])}")
            res = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=int(p.get("timeout_s", 7200)))
            with open(bench + ".log", "w") as f:
                f.write(res.stdout[-200_000:] + "\n--- stderr ---\n" + res.stderr[-50_000:])
            path = bench + ".json.zst"
            if res.returncode != 0 or not os.path.exists(path):
                run.record(op="warp_error", warp_op=op, concurrency=conc,
                           error=f"warp exited {res.returncode}: {(res.stderr or res.stdout)[-300:]}")
                run.log(f"  warp {op} at {conc}: FAILED (exit {res.returncode}); see {bench}.log")
                continue
            for row in _rows(_read_result(path)):
                row["concurrency"] = conc
                run.record(tool="warp", warp_op=op, **row)
                run.log(f"  warp {row['op'][5:]:<6} conc={conc:>4} {row['ops_per_s']:>9.1f} ops/s {row['mib_per_s']:>9.1f} MiB/s "
                        f"p50={row.get('p50_ms') or 0:.1f} p99={row.get('p99_ms') or 0:.1f} ms errors={row['n_errors']}")
    finally:
        n = sc.delete_prefix(prefix)
        run.log(f"  warp: removed {n:,} objects under {prefix}")
