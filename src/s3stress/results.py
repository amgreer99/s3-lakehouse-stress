"""Results: append-only JSON lines per run, collected into one Parquet file for the report.

Every record carries the run id, the step, the scenario and the client profile, so a number can always be traced
to what produced it. Records are flushed as they are written; a crash loses at most the step in progress.
"""
import datetime as dt
import json
import os
import platform
import socket
import threading

import psutil

from . import __version__


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")


class Run:
    def __init__(self, cfg, run_id):
        self.cfg = cfg
        self.run_id = run_id
        self.dir = os.path.join(cfg.results_dir, run_id)
        os.makedirs(self.dir, exist_ok=True)
        self.records_path = os.path.join(self.dir, "records.jsonl")
        self.state_path = os.path.join(self.dir, "state.json")
        self.log_path = os.path.join(self.dir, "run.log")
        self.state = self._load_state()
        self.ctx = {}
        self._lock = threading.Lock()     # the resource sampler writes rows from its own thread

    def _load_state(self):
        if os.path.exists(self.state_path):
            with open(self.state_path) as f:
                return json.load(f)
        return dict(run_id=self.run_id, created=now(), steps={}, host=host_info())

    def save_state(self):
        tmp = self.state_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.state, f, indent=2)
        os.replace(tmp, self.state_path)

    def log(self, msg):
        line = f"{now()} {msg}"
        print(line, flush=True)
        with open(self.log_path, "a") as f:
            f.write(line + "\n")

    def record(self, **fields):
        """Write one measurement row. Context set by the runner (step, scenario, profile) is added to every row."""
        rec = dict(run_id=self.run_id, ts=now(), **self.ctx)
        rec.update(fields)
        with self._lock, open(self.records_path, "a") as f:
            f.write(json.dumps(rec, default=str) + "\n")
        return rec

    def step_status(self, step):
        return self.state["steps"].get(step, {}).get("status")

    def set_step(self, step, **fields):
        self.state["steps"].setdefault(step, {}).update(fields)
        self.save_state()

    def drop_step_records(self, step):
        """Remove rows of a step that is being re-run, so a resumed step never leaves half a set behind."""
        if not os.path.exists(self.records_path):
            return
        keep = []
        with open(self.records_path) as f:
            for line in f:
                try:
                    if json.loads(line).get("step") != step:
                        keep.append(line)
                except ValueError:
                    pass
        tmp = self.records_path + ".tmp"
        with open(tmp, "w") as f:
            f.writelines(keep)
        os.replace(tmp, self.records_path)


def host_info():
    vm = psutil.virtual_memory()
    return dict(host=socket.gethostname(), platform=platform.platform(), python=platform.python_version(),
                cpus=psutil.cpu_count(logical=True), ram_gb=round(vm.total / 2**30, 1), s3stress=__version__)


def collect(run_dir):
    """records.jsonl -> records.parquet (union of all columns). Returns the Parquet path, or None if no records."""
    import duckdb
    src = os.path.join(run_dir, "records.jsonl")
    if not os.path.exists(src) or os.path.getsize(src) == 0:
        return None
    dst = os.path.join(run_dir, "records.parquet")
    con = duckdb.connect()
    con.execute(f"""COPY (SELECT * FROM read_json('{src}', format='newline_delimited', union_by_name=true,
                    sample_size=-1, maximum_object_size=67108864)) TO '{dst}' (FORMAT parquet, COMPRESSION zstd)""")
    return dst


def percentiles(lat_s):
    """Latency summary in milliseconds from a list or array of seconds."""
    import numpy as np
    if len(lat_s) == 0:
        return dict(p50_ms=None, p90_ms=None, p99_ms=None, p999_ms=None, max_ms=None, mean_ms=None)
    a = np.asarray(lat_s, dtype=float) * 1000.0
    p = np.percentile(a, [50, 90, 99, 99.9])
    return dict(p50_ms=float(p[0]), p90_ms=float(p[1]), p99_ms=float(p[2]), p999_ms=float(p[3]),
                max_ms=float(a.max()), mean_ms=float(a.mean()))
