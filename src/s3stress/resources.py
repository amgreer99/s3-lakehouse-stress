"""What the client machine spent: CPU, memory, disk and network, sampled while a step or a measurement runs.

Two things are told apart on purpose:

  this tool   the s3stress process and every process it started (load workers, query workers). CPU seconds and
              resident memory of that tree are what a query or a writer cost in compute.
  the host    everything on the machine. A busy neighbour shows up here and not in the tree.

A Postgres server on the same machine (the DuckLake catalog) is neither a child of this tool nor "the host" in any
useful sense, so its processes are found by name and reported separately as pg_*. A Postgres on another machine is
invisible from here; its size is still recorded with the catalog.

Sampling is a thread that wakes every `interval` seconds. Peaks between two samples are missed; CPU seconds, bytes
and I/O counters are cumulative, so their totals are exact whatever the interval.

Host CPU is always computed here from differences of psutil.cpu_times(), never from psutil.cpu_percent(None):
that call measures "since the previous call", which is shared between callers on older psutil versions and tied to
the calling thread on newer ones, so two users of it can silently shorten each other's window.

Network counters leave the loopback interface out, so traffic to a Postgres on the same machine is not mistaken for
traffic to the storage. Loopback bytes are reported separately.

Phases: a scenario can name what it is doing (`with phase("commit"):`). Samples carry the phase that was current,
and a PhaseMeter totals wall time, CPU seconds, Postgres CPU seconds and network bytes per phase from counter
differences, which stays exact for phases far shorter than the sampling interval.
"""
import contextlib
import os
import threading
import time

import psutil

PG_NAMES = ("postgres", "postmaster")


_PHASE = [""]                     # what the running scenario says it is doing; read by every Sampler


def current_phase():
    return _PHASE[0]


def host_cpu():
    """(busy seconds, total seconds) of every core since boot. Idle and iowait are not busy."""
    t = psutil.cpu_times()
    idle = t.idle + getattr(t, "iowait", 0.0)
    total = sum(t) - getattr(t, "guest", 0.0) - getattr(t, "guest_nice", 0.0)     # guest time is already in user
    return total - idle, total


def host_cpu_pct(a, b):
    """Percent of all cores busy between two host_cpu() readings."""
    dt = b[1] - a[1]
    return 100.0 * (b[0] - a[0]) / dt if dt > 0 else 0.0


def net_bytes():
    """(received, sent, loopback received + sent). The first two leave loopback interfaces out."""
    rx = tx = lo = 0
    for name, c in psutil.net_io_counters(pernic=True).items():
        if name == "lo" or name.lower().startswith(("lo0", "loopback")):
            lo += c.bytes_recv + c.bytes_sent
        else:
            rx += c.bytes_recv
            tx += c.bytes_sent
    return rx, tx, lo


def _tree(proc):
    try:
        return [proc] + proc.children(recursive=True)
    except psutil.Error:
        return [proc]


def _cpu_rss(procs):
    cpu = rss = 0.0
    for p in procs:
        try:
            t = p.cpu_times()
            cpu += t.user + t.system
            rss += p.memory_info().rss
        except psutil.Error:
            pass                  # a worker that exited between listing and reading
    return cpu, int(rss)


def _pg_procs():
    out = []
    for p in psutil.process_iter(["name"]):
        if (p.info.get("name") or "").startswith(PG_NAMES):
            out.append(p)
    return out


def dir_bytes(path):
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


class Sampler:
    """Samples the machine in a background thread. Use as a context manager; read `.summary()` afterwards.

    on_sample(dict) is called with every sample (the runner writes them as `resource_sample` rows).
    """

    def __init__(self, interval=1.0, on_sample=None, work_dir=None, track_pg=True, children_only=False):
        self.interval = max(0.05, float(interval))
        self.on_sample = on_sample
        self.work_dir = work_dir
        self.track_pg = track_pg
        self.children_only = children_only    # leave this process out: count only the workers it started
        self.me = psutil.Process()
        self.ncpu = psutil.cpu_count(logical=True) or 1
        self._stop = threading.Event()
        self._thread = None
        self.samples = 0
        self.peak = dict(rss=0, host_mem=0, host_cpu=0.0, tree_cpu=0.0, pg_rss=0, procs=0, work=0)

    # -- counters
    def _tree_cpu(self):
        """CPU seconds and RSS of this process and its descendants.

        A child that has exited no longer has counters of its own, and whatever it used after the last sample would
        be lost with it. The kernel keeps that time: once a child is waited for, its CPU (and its own waited-for
        descendants') moves into the parent's children_user/children_system. So the total is: each live process's
        own time, plus the reaped-children time of each live process. A process is in exactly one of the two at any
        moment, so nothing is counted twice and nothing is dropped between samples.
        """
        procs = _tree(self.me)
        cpu, rss, n = 0.0, 0, 0
        for i, p in enumerate(procs):
            try:
                t = p.cpu_times()
                cpu += getattr(t, "children_user", 0.0) + getattr(t, "children_system", 0.0)
                if i == 0 and self.children_only:
                    continue                  # this process's own time and memory are left out; its children's are not
                cpu += t.user + t.system
                rss += p.memory_info().rss
                n += 1
            except psutil.Error:
                pass
        return cpu, int(rss), n

    def _counters(self):
        cpu, rss, n = self._tree_cpu()
        rx, tx, lo = net_bytes()
        try:
            disk = psutil.disk_io_counters()
        except Exception:
            disk = None
        pg_cpu, pg_rss = _cpu_rss(_pg_procs()) if self.track_pg else (0.0, 0)
        return dict(t=time.perf_counter(), cpu=cpu, rss=rss, procs=n, net_in=rx, net_out=tx, net_lo=lo, host=host_cpu(),
                    disk_r=disk.read_bytes if disk else 0, disk_w=disk.write_bytes if disk else 0,
                    pg_cpu=pg_cpu, pg_rss=pg_rss, host_mem=psutil.virtual_memory().used)

    # -- lifecycle
    def __enter__(self):
        self.start = self._prev = self._counters()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join()
        self._sample()                # a last sample, so a step shorter than the interval still has one
        self.end = self._prev
        return False

    def _loop(self):
        while not self._stop.wait(self.interval):
            try:
                self._sample()
            except Exception:
                pass                  # sampling must never fail a measurement

    def _sample(self):
        c = self._counters()
        dt = max(1e-9, c["t"] - self._prev["t"])
        host_cpu = round(host_cpu_pct(self._prev["host"], c["host"]), 1)
        s = dict(elapsed_s=round(c["t"] - self.start["t"], 3), phase=current_phase() or None,
                 host_cpu_pct=host_cpu,
                 tool_cores=round((c["cpu"] - self._prev["cpu"]) / dt, 3),
                 tool_rss_bytes=c["rss"], tool_procs=c["procs"], host_mem_used_bytes=c["host_mem"],
                 net_in_mib_s=round((c["net_in"] - self._prev["net_in"]) / dt / 2**20, 3),
                 net_out_mib_s=round((c["net_out"] - self._prev["net_out"]) / dt / 2**20, 3),
                 disk_read_mib_s=round((c["disk_r"] - self._prev["disk_r"]) / dt / 2**20, 3),
                 disk_write_mib_s=round((c["disk_w"] - self._prev["disk_w"]) / dt / 2**20, 3))
        if self.track_pg:
            s["pg_cores"] = round((c["pg_cpu"] - self._prev["pg_cpu"]) / dt, 3)
            s["pg_rss_bytes"] = c["pg_rss"]
        if self.work_dir and self.samples % 10 == 0:      # walking a directory is not free; do it now and then
            self.peak["work"] = max(self.peak["work"], dir_bytes(self.work_dir))
        self._prev = c
        self.samples += 1
        pk = self.peak
        pk["rss"] = max(pk["rss"], c["rss"])
        pk["host_mem"] = max(pk["host_mem"], c["host_mem"])
        pk["host_cpu"] = max(pk["host_cpu"], host_cpu)
        pk["tree_cpu"] = max(pk["tree_cpu"], s["tool_cores"])
        pk["pg_rss"] = max(pk["pg_rss"], c["pg_rss"])
        pk["procs"] = max(pk["procs"], c["procs"])
        if self.on_sample:
            self.on_sample(s)

    def summary(self):
        a, b, pk = self.start, self.end, self.peak
        dur = max(1e-9, b["t"] - a["t"])
        cpu = b["cpu"] - a["cpu"]
        out = dict(duration_s=dur, cpu_s=cpu, cores_used=cpu / dur, cores_used_peak=pk["tree_cpu"],
                   host_cpus=self.ncpu, host_cpu_avg_pct=host_cpu_pct(a["host"], b["host"]),
                   host_cpu_peak_pct=pk["host_cpu"], rss_peak_bytes=pk["rss"], host_mem_peak_bytes=pk["host_mem"],
                   procs_peak=pk["procs"],
                   net_in_bytes=b["net_in"] - a["net_in"], net_out_bytes=b["net_out"] - a["net_out"],
                   net_loopback_bytes=b["net_lo"] - a["net_lo"],
                   disk_read_bytes=b["disk_r"] - a["disk_r"], disk_write_bytes=b["disk_w"] - a["disk_w"],
                   resource_samples=self.samples)
        if self.track_pg:
            out.update(pg_cpu_s=b["pg_cpu"] - a["pg_cpu"], pg_rss_peak_bytes=pk["pg_rss"])
        if self.work_dir:
            out["work_dir_peak_bytes"] = max(pk["work"], dir_bytes(self.work_dir))
        return out


@contextlib.contextmanager
def phase(name):
    """Name what the scenario is doing for the samples taken meanwhile."""
    old = _PHASE[0]
    _PHASE[0] = name
    try:
        yield
    finally:
        _PHASE[0] = old


class PhaseMeter:
    """Totals per phase from counter differences: exact however short a phase is.

        meter = PhaseMeter()
        with meter("commit"): ...
        for row in meter.rows(): run.record(op="phase_resources", **row)

    cpu_s is this process (DuckDB and PyIceberg run in it). pg_cpu_s is Postgres on this machine; its process
    list is refreshed every few seconds, not per phase, because finding processes costs more than a commit does.
    """

    def __init__(self, track_pg=True):
        self.tot = {}
        self.track_pg = track_pg
        self._pg, self._pg_at = [], 0.0

    def _pg_cpu(self):
        if not self.track_pg:
            return 0.0
        now = time.monotonic()
        if now - self._pg_at > 5.0:
            self._pg, self._pg_at = _pg_procs(), now
        return _cpu_rss(self._pg)[0]

    @contextlib.contextmanager
    def __call__(self, name):
        rx0, tx0, lo0 = net_bytes()
        c0, p0, t0 = process_cpu_s(), self._pg_cpu(), time.perf_counter()
        with phase(name):
            try:
                yield
            finally:
                rx1, tx1, lo1 = net_bytes()
                d = self.tot.setdefault(name, dict(n=0, wall_s=0.0, cpu_s=0.0, pg_cpu_s=0.0, net_in_bytes=0,
                                                   net_out_bytes=0, net_loopback_bytes=0))
                d["n"] += 1
                d["wall_s"] += time.perf_counter() - t0
                d["cpu_s"] += process_cpu_s() - c0
                d["pg_cpu_s"] += max(0.0, self._pg_cpu() - p0)
                d["net_in_bytes"] += rx1 - rx0
                d["net_out_bytes"] += tx1 - tx0
                d["net_loopback_bytes"] += lo1 - lo0

    def rows(self):
        return [dict(phase=k, **v) for k, v in self.tot.items()]


def process_cpu_s():
    """CPU seconds (user + system) this process has used so far. DuckDB runs in-process, so a query's cost is a delta."""
    t = psutil.Process().cpu_times()
    return t.user + t.system


def rss_bytes():
    return psutil.Process().memory_info().rss


def parse_bytes(text):
    """'32GB' -> bytes. Returns 0 for an empty or unreadable value."""
    import re
    m = re.fullmatch(r"\s*([\d.]+)\s*([KMGT]?)i?B?\s*", str(text or ""), re.I)
    if not m:
        return 0
    return int(float(m.group(1)) * 1024 ** " KMGT".index(m.group(2).upper() or " "))
