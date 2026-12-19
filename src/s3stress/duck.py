"""DuckDB connections wired to the configured S3 endpoint, with request counting."""
import glob
import importlib.util
import json
import os
import time
import urllib.parse

import duckdb

from . import s3 as s3mod
from .resources import process_cpu_s, rss_bytes

EXTENSIONS = ("httpfs", "ducklake", "avro", "iceberg")


def load_extension(con, name):
    """Load an extension: one already installed, else the duckdb-extension-<name> wheel, else the extension server."""
    if con.execute("SELECT count(*) FROM duckdb_extensions() WHERE extension_name = ? AND installed", [name]).fetchall()[0][0]:
        con.execute(f"LOAD {name}")
        return
    spec = importlib.util.find_spec(f"duckdb_extension_{name}")
    if spec and spec.submodule_search_locations:
        files = glob.glob(os.path.join(spec.submodule_search_locations[0], "extensions", "*", f"{name}.duckdb_extension"))
        if files:
            con.execute(f"INSTALL '{files[0]}'")
            con.execute(f"LOAD {name}")
            return
    con.execute(f"INSTALL {name}")
    con.execute(f"LOAD {name}")


def _secret(con, cfg, name, bucket, profile):
    key, sec, tok = s3mod.credentials(cfg, profile)
    opts = [f"TYPE s3", f"KEY_ID '{key}'", f"SECRET '{sec}'", f"REGION '{cfg.region}'", f"SCOPE 's3://{bucket}'"]
    if tok:
        opts.append(f"SESSION_TOKEN '{tok}'")
    if cfg.endpoint_url:
        u = urllib.parse.urlparse(cfg.endpoint_url)
        opts += [f"ENDPOINT '{u.netloc}'", f"USE_SSL {'true' if u.scheme == 'https' else 'false'}"]
    opts.append(f"URL_STYLE '{'path' if cfg.addressing_style == 'path' else 'vhost'}'")
    con.execute(f"CREATE OR REPLACE SECRET {name} ({', '.join(opts)})")


def connect(cfg, profile=None, extensions=("httpfs",), cold=True, database=":memory:"):
    """A DuckDB connection that can read the source bucket and read/write the scratch bucket.

    cold=True turns DuckDB's file and metadata caches off, so every query pays its real S3 requests.
    """
    con = duckdb.connect(database)
    for e in extensions:
        load_extension(con, e)
    if cfg.ca_bundle:
        con.execute(f"SET ca_cert_file = '{cfg.ca_bundle}'")
    if not cfg.verify_tls:
        con.execute("SET enable_server_cert_verification = false")
    _secret(con, cfg, "s3stress_source", cfg.source.bucket, cfg.source.profile)
    _secret(con, cfg, "s3stress_scratch", cfg.scratch.bucket, cfg.scratch.profile)
    os.makedirs(cfg.work_dir, exist_ok=True)
    con.execute(f"SET temp_directory = '{os.path.join(cfg.work_dir, 'duckdb_tmp')}'")
    if profile is not None:
        if profile.threads:
            con.execute(f"SET threads = {int(profile.threads)}")
        if profile.memory_limit:
            con.execute(f"SET memory_limit = '{profile.memory_limit}'")
    if cold:
        set_cold(con)
    con.execute("SET TimeZone = 'UTC'")
    con.execute("CALL enable_logging('HTTP')")
    return con


def set_cold(con):
    for stmt in ("SET enable_external_file_cache = false", "SET enable_http_metadata_cache = false",
                 "SET parquet_metadata_cache = false", "SET enable_object_cache = false"):
        try:
            con.execute(stmt)
        except duckdb.Error:
            pass                  # setting names move between DuckDB versions; a missing one is not an error


def http_reset(con):
    con.execute("CALL truncate_duckdb_logs()")


def http_stats(con):
    """Requests DuckDB made since the last http_reset(): counts by kind, bytes received, summed request time.

    S3 has no LIST verb: a listing is a GET on the bucket with a query string, so it is told apart by the URL.
    """
    rows = con.execute("""
        SELECT request.type, request.url, coalesce(try_cast(response.headers['Content-Length'] AS BIGINT), 0),
               coalesce(request.duration_ms, 0), coalesce(request.request_body_length, 0), response.status
        FROM duckdb_logs_parsed('HTTP')""").fetchall()
    out = dict(http_get=0, http_head=0, http_list=0, http_put=0, http_post=0, http_delete=0, http_other=0,
               http_errors=0, http_bytes_in=0, http_bytes_out=0, http_ms=0)
    for typ, url, clen, ms, body, status in rows:
        path = urllib.parse.urlparse(url or "")
        is_list = typ == "GET" and (path.query or "?" in (url or "")) and ("list-type" in (url or "") or path.path.count("/") <= 2
                                                                         or "redacted" in (url or ""))
        k = "http_list" if is_list else {"GET": "http_get", "HEAD": "http_head", "PUT": "http_put", "POST": "http_post",
                                         "DELETE": "http_delete"}.get(typ, "http_other")
        out[k] += 1
        if typ in ("GET",) and not is_list:
            out["http_bytes_in"] += clen
        out["http_bytes_out"] += body
        out["http_ms"] += ms
        st = str(status or "")
        if st and not any(st.endswith(f"_{c}") or st.startswith(c) for c in ("200", "204", "206", "304")) and "OK" not in st \
                and "Partial" not in st and "NoContent" not in st:
            out["http_errors"] += 1
    out["http_requests"] = len(rows)
    return out


def timed(con, sql, fetch=True):
    """Run one statement. Returns (rows or None, measurements): wall time, planner time, request counts, and what
    it cost this process: CPU seconds (user + system, every DuckDB thread), cores kept busy, DuckDB's peak buffer
    memory and spill-to-disk size, and resident memory afterwards.

    cpu_s is a process-wide delta, so it is only this statement's cost when nothing else runs in the process
    (true in the query scenarios, where each reader has its own process or runs alone)."""
    prof = os.path.join(con.execute("SELECT current_setting('temp_directory')").fetchall()[0][0], f"prof_{os.getpid()}.json")
    os.makedirs(os.path.dirname(prof), exist_ok=True)
    if os.path.exists(prof):
        os.remove(prof)
    http_reset(con)
    con.execute("PRAGMA enable_profiling = 'json'")
    con.execute(f"PRAGMA profiling_output = '{prof}'")
    c0 = process_cpu_s()
    t0 = time.perf_counter()
    cur = con.execute(sql)
    rows = cur.fetchall() if fetch else None
    wall = time.perf_counter() - t0
    cpu = process_cpu_s() - c0
    con.execute("PRAGMA disable_profiling")
    m = dict(wall_s=wall, cpu_s=cpu, cores_used=cpu / wall if wall > 0 else 0.0, rss_bytes=rss_bytes())
    try:
        with open(prof) as f:
            p = json.load(f)
        m["planner_s"] = float(p.get("planner", {}).get("total_time", 0.0)) + float(p.get("optimizer", {}).get("total_time", 0.0)) \
            + float(p.get("physical_planner", {}).get("total_time", 0.0))
        q = p.get("query", {})
        m["rows_scanned"] = int(q.get("total_rows_scanned", 0))
        m["row_groups_scanned"] = int(q.get("total_row_groups_scanned", 0))
        m["operator_cpu_s"] = float(q.get("cpu_time", 0.0))
        sysm = p.get("system", {})
        m["peak_buffer_bytes"] = int(sysm.get("peak_buffer_memory", 0))
        m["peak_temp_bytes"] = int(sysm.get("peak_temp_dir_size", 0))
        m["blocked_thread_s"] = float(sysm.get("blocked_thread_time", 0.0))
    except (OSError, ValueError):
        pass
    m.update(http_stats(con))
    return rows, m
