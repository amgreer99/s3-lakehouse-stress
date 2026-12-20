"""Turns one or more runs into report.html (charts and tables) and report.md (tables only).

Give several run ids (for example the VM's and a laptop's) to see them side by side: every chart is drawn once per
run under its client label, and a comparison table lines the clients up query by query.
"""
import html
import json
import math
import os

import duckdb

from . import s3 as s3mod

# Colour follows the layout, never its rank. Validated categorical slots, in fixed order.
COLORS = {"hive": "#257de0", "index": "#f47230", "ducklake": "#00b894", "iceberg": "#f2a600", "hive_naive": "#ee7fac", "hive_direct": "#008a17", "scheme": "#6a4ce2",
          "put": "#257de0", "get": "#f47230", "mixed": "#00b894", "range": "#f2a600", "flat": "#257de0", "nested": "#f47230"}
POLICY_COLORS = {"hive:none": "#257de0", "hive:compact": "#f47230", "index:compact": "#00b894", "ducklake:none": "#f2a600",
                 "ducklake:compact": "#ee7fac", "ducklake:inline": "#008a17", "iceberg:none": "#6a4ce2",
                 "iceberg:compact": "#ec4647"}
POLICY_EXTRA = {"scheme:compact": "#191919", "scheme:none": "#c2c2c2", "ducklake:inline_part": "#8a8a8a"}      # outside the default set; neutral, so the eight hues stay fixed
COLORS.update(POLICY_COLORS)
COLORS.update(POLICY_EXTRA)
ORDER = list(POLICY_COLORS) + list(POLICY_EXTRA) + ["hive", "index", "ducklake", "iceberg", "scheme", "hive_naive", "hive_direct", "put", "get", "mixed", "range", "flat", "nested"]
INK, INK2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
LAYOUT_NAMES = {"hive": "Hive (no catalog)", "index": "Hive + index file", "ducklake": "DuckLake", "iceberg": "Iceberg",
                "hive_naive": "Hive, no path predicates", "hive_direct": "Hive, computed paths",
                "scheme": "Fixed scheme (exact keys)"}


GROUP_NAMES = {"packet": "one packet", "all": "every channel", "channel": "one channel"}


def _span(period_days, chunk_minutes):
    if period_days and period_days > 1:
        return f"{period_days} days"
    if chunk_minutes and chunk_minutes < 1440:
        return f"{chunk_minutes} min"
    return "1 day"


def publish(cfg, run_id):
    sc = s3mod.Scratch(cfg)
    d = os.path.join(cfg.results_dir, run_id)
    n = 0
    for name in ("records.jsonl", "state.json", "run.log"):
        p = os.path.join(d, name)
        if os.path.exists(p):
            sc.cl.upload_file(p, sc.bucket, sc.key("results", run_id, name))
            n += 1
    return f"published {n} files to {sc.url('results', run_id)}"


def fetch(cfg, run_id):
    sc = s3mod.Scratch(cfg)
    d = os.path.join(cfg.results_dir, run_id)
    os.makedirs(d, exist_ok=True)
    keys = sc.list(sc.key("results", run_id) + "/")
    if not keys:
        return f"no published results for {run_id} under {sc.url('results')}"
    for k in keys:
        sc.cl.download_file(sc.bucket, k, os.path.join(d, os.path.basename(k)))
    return f"fetched {len(keys)} files into {d}"


# ------------------------------------------------------------------ small formatting helpers

def _n(v, digits=1):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return ""
    if isinstance(v, (int,)) or float(v).is_integer() and abs(v) >= 100:
        return f"{int(v):,}"
    if abs(v) >= 100:
        return f"{v:,.0f}"
    return f"{v:,.{digits}f}"


def _size(b):
    b = float(b or 0)
    for unit, f in (("GiB", 2**30), ("MiB", 2**20), ("KiB", 2**10)):
        if b >= f:
            return f"{b / f:g} {unit}"
    return f"{b:g} B"


def _bytes(b):
    if b is None:
        return ""
    b = float(b)
    for unit, f in (("TiB", 2**40), ("GiB", 2**30), ("MiB", 2**20), ("KiB", 2**10)):
        if abs(b) >= f:
            return f"{b / f:,.2f} {unit}"
    return f"{b:,.0f} B"


def _table(headers, rows):
    """(markdown, html) for one table."""
    md = "| " + " | ".join(headers) + " |\n|" + "|".join("---" for _ in headers) + "|\n"
    md += "".join("| " + " | ".join(str(c) for c in r) + " |\n" for r in rows)
    h = "<table><thead><tr>" + "".join(f"<th>{html.escape(str(c))}</th>" for c in headers) + "</tr></thead><tbody>"
    h += "".join("<tr>" + "".join(f"<td>{html.escape(str(c))}</td>" for c in r) + "</tr>" for r in rows) + "</tbody></table>"
    return md, h


def _ticks(lo, hi, log):
    if log:
        a, b = math.floor(math.log10(lo)), math.ceil(math.log10(hi))
        return [10.0 ** e for e in range(a, b + 1)]
    if hi <= lo:
        hi = lo + 1
    step = 10 ** math.floor(math.log10((hi - lo) / 4))
    for m in (1, 2, 5, 10):
        if (hi - lo) / (step * m) <= 6:
            step *= m
            break
    t0 = math.floor(lo / step) * step
    return [t0 + i * step for i in range(int((hi - t0) / step) + 2)]


def _tick_label(v):
    if v >= 1e6:
        return f"{v / 1e6:g}M"
    if v >= 1e3:
        return f"{v / 1e3:g}k"
    return f"{v:g}"


def line_chart(title, series, xlabel, ylabel, logx=False, logy=False, width=540, height=300):
    """Inline SVG line chart. series: {name: [(x, y), ...]}. One y axis; markers carry hover titles."""
    series = {k: sorted((x, y) for x, y in v if x is not None and y is not None and (not logx or x > 0) and (not logy or y > 0))
              for k, v in series.items()}
    series = {k: v for k, v in series.items() if v}
    if not series:
        return ""
    xs = [x for v in series.values() for x, _ in v]
    ys = [y for v in series.values() for _, y in v]
    xt = _ticks(min(xs), max(xs), logx)
    yt = _ticks(min(ys) if logy else 0, max(ys), logy)
    x0, x1, y0, y1 = (min(xt[0], min(xs)), max(xt[-1], max(xs)), yt[0], yt[-1])
    if x1 == x0:
        x1 = x0 + 1
    ml, mr, mt, mb = 58, 16, 34, 44
    pw, ph = width - ml - mr, height - mt - mb

    def sx(x):
        f = (math.log10(x) - math.log10(x0)) / (math.log10(x1) - math.log10(x0)) if logx else (x - x0) / (x1 - x0)
        return ml + f * pw

    def sy(y):
        f = (math.log10(y) - math.log10(y0)) / (math.log10(y1) - math.log10(y0)) if logy else (y - y0) / (y1 - y0)
        return mt + ph - f * ph
    o = [f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img" aria-label="{html.escape(title)}">',
         f'<text x="{ml}" y="16" font-size="13" font-weight="600" fill="{INK}">{html.escape(title)}</text>']
    for t in yt:
        if y0 <= t <= y1:
            o.append(f'<line x1="{ml}" x2="{ml + pw}" y1="{sy(t):.1f}" y2="{sy(t):.1f}" stroke="{GRID}" stroke-width="1"/>')
            o.append(f'<text x="{ml - 6}" y="{sy(t) + 4:.1f}" font-size="11" fill="{INK2}" text-anchor="end">{_tick_label(t)}</text>')
    for t in (xt if logx or len(set(xs)) > 8 else sorted(set(xs))):
        if x0 <= t <= x1:
            o.append(f'<text x="{sx(t):.1f}" y="{mt + ph + 16}" font-size="11" fill="{INK2}" text-anchor="middle">{_tick_label(t)}</text>')
    o.append(f'<line x1="{ml}" x2="{ml + pw}" y1="{mt + ph}" y2="{mt + ph}" stroke="{AXIS}" stroke-width="1"/>')
    o.append(f'<text x="{ml + pw / 2}" y="{height - 6}" font-size="11" fill="{INK2}" text-anchor="middle">{html.escape(xlabel)}</text>')
    o.append(f'<text x="12" y="{mt + ph / 2}" font-size="11" fill="{INK2}" text-anchor="middle" '
             f'transform="rotate(-90 12 {mt + ph / 2})">{html.escape(ylabel)}</text>')
    names = sorted(series, key=lambda k: ORDER.index(k) if k in ORDER else 99)
    for k in names:
        c = COLORS.get(k, "#8a8a8a")
        pts = series[k]
        o.append(f'<polyline fill="none" stroke="{c}" stroke-width="2" stroke-linejoin="round" points="'
                 + " ".join(f"{sx(x):.1f},{sy(y):.1f}" for x, y in pts) + '"/>')
        for x, y in pts:
            o.append(f'<circle cx="{sx(x):.1f}" cy="{sy(y):.1f}" r="4" fill="{c}" stroke="#ffffff" stroke-width="2">'
                     f'<title>{html.escape(LAYOUT_NAMES.get(k, k))}: {xlabel} {_n(x)}, {ylabel} {_n(y, 2)}</title></circle>')
    o.append("</svg>")
    legend = "".join(f'<span class="key"><i style="background:{COLORS.get(k, "#8a8a8a")}"></i>{html.escape(LAYOUT_NAMES.get(k, k))}</span>'
                     for k in names) if len(names) > 1 else ""
    return f'<figure>{"".join(o)}<figcaption>{legend}</figcaption></figure>'


CSS = """
body{font:14px/1.5 system-ui,-apple-system,Segoe UI,sans-serif;color:#191919;background:#f9f9f9;margin:0}
main{max-width:1180px;margin:0 auto;padding:24px}
h1{font-size:22px;margin:0 0 4px} h2{font-size:17px;margin:32px 0 6px;border-top:1px solid #e7e7e7;padding-top:20px}
h3{font-size:14px;margin:18px 0 6px} p.q{color:#666;margin:0 0 10px}
.tiles{display:flex;flex-wrap:wrap;gap:12px;margin:14px 0}
.tile{background:#fff;border:1px solid #e7e7e7;border-radius:8px;padding:12px 16px;min-width:170px}
.tile b{display:block;font-size:22px} .tile span{color:#666;font-size:12px}
.grid{display:flex;flex-wrap:wrap;gap:12px}
figure{background:#fff;border:1px solid #e7e7e7;border-radius:8px;margin:0;padding:10px;max-width:562px}
figcaption{font-size:12px;color:#666;padding:2px 0 0 58px}
.key{margin-right:14px;white-space:nowrap}.key i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:5px}
table{border-collapse:collapse;background:#fff;margin:8px 0 14px;font-size:13px}
th,td{border:1px solid #e7e7e7;padding:4px 9px;text-align:right} th{background:#f3f3f3;font-weight:600}
td:first-child,th:first-child{text-align:left}
.warn{background:#fff4dc;border:1px solid #fbb315;border-radius:8px;padding:10px 14px;margin:10px 0}
.ok{background:#e9f7ec;border:1px solid #0aac23;border-radius:8px;padding:10px 14px;margin:10px 0}
.note{color:#666;font-size:12px}
"""


def report(cfg, run_ids, out=None):
    con = duckdb.connect()
    paths = []
    states = {}
    for rid in run_ids:
        d = os.path.join(cfg.results_dir, rid)
        p = os.path.join(d, "records.jsonl")
        if not os.path.exists(p):
            raise SystemExit(f"no records for run {rid} in {d}. `s3stress fetch {rid}` downloads a published run.")
        paths.append(p)
        with open(os.path.join(d, "state.json")) as f:
            states[rid] = json.load(f)
    lst = ", ".join(f"'{p}'" for p in paths)
    con.execute(f"""CREATE TABLE r AS SELECT * FROM read_json([{lst}], format='newline_delimited', union_by_name=true,
                    sample_size=-1, maximum_object_size=67108864)""")
    have = {c[0] for c in con.execute("DESCRIBE r").fetchall()}

    def q(sql, need=()):
        if any(c not in have for c in need):
            return []
        return con.execute(sql).fetchall()

    md, hl = [], []

    def h2(t, question):
        md.append(f"\n## {t}\n\n{question}\n")
        hl.append(f"<h2>{html.escape(t)}</h2><p class='q'>{html.escape(question)}</p>")

    def h3(t):
        md.append(f"\n### {t}\n")
        hl.append(f"<h3>{html.escape(t)}</h3>")

    def table(headers, rows):
        if rows:
            m, h = _table(headers, rows)
            md.append(m)
            hl.append(h)

    def charts(items):
        items = [c for c in items if c]
        if items:
            hl.append('<div class="grid">' + "".join(items) + "</div>")

    def note(t, cls="note"):
        md.append(f"\n{t}\n")
        hl.append(f'<p class="{cls}">{html.escape(t)}</p>' if cls == "note" else f'<div class="{cls}">{html.escape(t)}</div>')

    title = "S3 stress and lakehouse layout report"
    md.append(f"# {title}\n")
    hl.append(f"<h1>{title}</h1>")
    note("All data is synthetic. Every number comes from the runs listed below; nothing is estimated.")
    table(["Run", "Client", "Host", "Cores", "RAM GiB", "Endpoint", "Steps done", "Steps failed"],
          [[rid, s.get("client"), s["host"]["host"], s["host"]["cpus"], s["host"]["ram_gb"], s.get("endpoint"),
            sum(1 for x in s["steps"].values() if x.get("status") == "done"),
            sum(1 for x in s["steps"].values() if x.get("status") == "failed")] for rid, s in states.items()])

    # ---- things the reader must know before trusting anything below
    problems = []
    for rid, s in states.items():
        for sid, x in s["steps"].items():
            if x.get("status") != "done":
                problems.append(f"Run {rid}, step {sid}: {x.get('status')} {x.get('error', '')}")
    for rid, n in q("SELECT run_id, count(*) FROM r WHERE client_limited GROUP BY 1", ["client_limited"]):
        problems.append(f"Run {rid}: {n} load step(s) ran with the client above 85 % CPU. Those measured this client, "
                        f"not the storage (marked * in the tables).")
    for rid, v, qq in q("SELECT run_id, variant, query FROM r WHERE op = 'agreement' AND NOT agree", ["agree"]):
        problems.append(f"Run {rid}: layouts returned DIFFERENT answers for {qq} on {v}. Ignore timings for that query.")
    for rid, n in q("SELECT run_id, count(*) FROM r WHERE error IS NOT NULL GROUP BY 1", ["error"]):
        problems.append(f"Run {rid}: {n} measurement(s) ended in an error (see the errors table at the end).")
    for rid, lay, pol in q("SELECT DISTINCT run_id, layout, policy FROM r WHERE op = 'skipped'", ["policy"]):
        problems.append(f"Run {rid}: ingest policy {lay}:{pol} was SKIPPED because no Postgres catalog is configured.")
    for rid, n in q("SELECT run_id, count(*) FROM r WHERE op = 'stop' GROUP BY 1"):
        problems.append(f"Run {rid}: {n} load sweep(s) stopped early (error limit or throughput plateau); see the notes.")
    if problems:
        note("Read first: " + " | ".join(problems), "warn")
    else:
        note("No failed steps, no client-limited load steps, and every layout returned identical answers.", "ok")

    for rid in run_ids:
        client = states[rid].get("client")
        W = f"run_id = '{rid}'"
        if len(run_ids) > 1:
            md.append(f"\n---\n\n# Client: {client} (run {rid})\n")
            hl.append(f"<h1 style='margin-top:36px'>Client: {html.escape(str(client))} <span class='note'>run {html.escape(rid)}</span></h1>")

        # ---- headline tiles
        tiles = []
        for op, label in (("get", "Peak download"), ("put", "Peak upload")):
            r_ = q(f"SELECT max(mib_per_s) FROM r WHERE {W} AND scenario = 'raw.net' AND op = '{op}'", ["mib_per_s"])
            if r_ and r_[0][0]:
                tiles.append((f"{_n(r_[0][0])} MiB/s", f"{label} (large objects)"))
        r_ = q(f"SELECT max(ops_per_s) FROM r WHERE {W} AND scenario IN ('raw.sizes') AND op = 'get'", ["ops_per_s"])
        if r_ and r_[0][0]:
            tiles.append((f"{_n(r_[0][0])}/s", "Peak GET rate"))
        r_ = q(f"SELECT max(keys_per_s) FROM r WHERE {W} AND op = 'list_all'", ["keys_per_s"])
        if r_ and r_[0][0]:
            tiles.append((f"{_n(r_[0][0])}/s", "Keys listed per second"))
        r_ = q(f"SELECT min(concurrency) FROM r WHERE {W} AND n_errors > 0", ["n_errors"])
        tiles.append((str(r_[0][0]) if r_ and r_[0][0] else "none", "Lowest parallelism with errors"))
        md.append("\n" + " · ".join(f"**{a}** {b}" for a, b in tiles) + "\n")
        hl.append('<div class="tiles">' + "".join(f'<div class="tile"><b>{html.escape(a)}</b><span>{html.escape(b)}</span></div>'
                                                  for a, b in tiles) + "</div>")

        # ---- raw S3
        rows = q(f"""SELECT scenario, op, object_size, concurrency, ops_per_s, mib_per_s, p50_ms, p99_ms, max_ms, error_rate,
                            client_cpu_pct, client_limited FROM r WHERE {W} AND scenario IN ('raw.net', 'raw.sizes', 'raw.range')
                     AND op IN ('put', 'get', 'range') ORDER BY scenario, object_size, op, concurrency""", ["mib_per_s"])
        if rows:
            h2("Raw S3: throughput and latency", "How fast can this client move data, and how does latency respond to parallelism?")
            net = [r_ for r_ in rows if r_[0] == "raw.net"]
            charts([
                line_chart("Link ceiling: throughput against parallel requests",
                           {op: [(r_[3], r_[5]) for r_ in net if r_[1] == op] for op in ("put", "get")},
                           "parallel requests", "MiB/s", logx=True),
                line_chart("Large-object latency (p99) against parallel requests",
                           {op: [(r_[3], r_[7]) for r_ in net if r_[1] == op] for op in ("put", "get")},
                           "parallel requests", "p99 ms", logx=True)])
            for scen, name in (("raw.net", "Link ceiling (large objects)"), ("raw.sizes", "Object size sweep"),
                               ("raw.range", "Ranged reads inside one large object")):
                rr = [r_ for r_ in rows if r_[0] == scen]
                if rr:
                    h3(name)
                    table(["Op", "Size", "Parallel", "Ops/s", "MiB/s", "p50 ms", "p99 ms", "Max ms", "Errors %", "Client CPU %"],
                          [[r_[1], _size(r_[2]), r_[3], _n(r_[4]), _n(r_[5]), _n(r_[6]), _n(r_[7]), _n(r_[8]),
                            _n((r_[9] or 0) * 100, 2), _n(r_[10], 0) + ("*" if r_[11] else "")] for r_ in rr])

        rows = q(f"""SELECT warp_op, op, concurrency, object_size, ops_per_s, mib_per_s, p50_ms, p99_ms, max_ms, ttfb_p50_ms, n_errors
                     FROM r WHERE {W} AND tool = 'warp' ORDER BY step, warp_op, concurrency, op""", ["tool", "warp_op"])
        if rows:
            h2("Raw S3 cross-check with warp", "Does an independent load tool see the same throughput and latency as the built-in one?")
            note("MinIO warp, confined to the scratch prefix. Compare with the built-in generator at the same object size "
                 "and parallelism above. Agreement means the numbers are the storage's. If warp is clearly faster at high "
                 "parallelism, the built-in generator was the limit there and warp's figure is the one to use.")
            table(["warp run", "Operation", "Parallel", "Object size", "Ops/s", "MiB/s", "p50 ms", "p99 ms", "Max ms", "First byte p50 ms", "Errors"],
                  [[a_, b_[5:], c_, _size(d_) if d_ else "", _n(e_), _n(f_), _n(g_), _n(h_), _n(i_), _n(j_), _n(k_, 0)]
                   for a_, b_, c_, d_, e_, f_, g_, h_, i_, j_, k_ in rows])

        rows = q(f"""SELECT shape, n_keys, median(duration_s), median(keys_per_s), median(ms_per_page) FROM r
                     WHERE {W} AND op = 'list_all' GROUP BY 1, 2 ORDER BY 1, 2""", ["keys_per_s"])
        if rows:
            h2("Raw S3: listing and deleting", "What does it cost to find out what is in the bucket as the key count grows?")
            charts([line_chart("Time to list every key", {s: [(r_[1], r_[2]) for r_ in rows if r_[0] == s] for s in ("flat", "nested")},
                               "keys under the prefix", "seconds", logx=True, logy=True)])
            dele = dict(((a, b), c) for a, b, c in q(f"SELECT shape, n_keys, max(ops_per_s) FROM r WHERE {W} AND op = 'delete_batch' "
                                                     f"AND scenario = 'raw.list' GROUP BY 1, 2", ["shape"]))
            pop = dict(((a, b), c) for a, b, c in q(f"SELECT shape, n_keys, max(ops_per_s) FROM r WHERE {W} AND op = 'populate' "
                                                    f"GROUP BY 1, 2", ["shape"]))
            table(["Key shape", "Keys", "List all, s", "Keys listed/s", "ms per page of 1,000", "Tiny PUTs/s (64 parallel)", "Batch deletes/s"],
                  [[r_[0], _n(r_[1]), _n(r_[2], 3), _n(r_[3]), _n(r_[4]), _n(pop.get((r_[0], r_[1]))), _n(dele.get((r_[0], r_[1])))]
                   for r_ in rows])

        rows = q(f"""SELECT concurrency, ops_per_s, mib_per_s, p50_ms, p99_ms, error_rate, n_throttled, client_cpu_pct, client_limited
                     FROM r WHERE {W} AND scenario = 'raw.ramp' AND op = 'mixed' ORDER BY 1""", ["mib_per_s"])
        if rows:
            h2("Raw S3: ramp to saturation", "At what parallelism does mixed read/write throughput stop growing, or errors begin?")
            charts([line_chart("Mixed load: throughput against parallel requests", {"mixed": [(r_[0], r_[2]) for r_ in rows]},
                               "parallel requests", "MiB/s", logx=True),
                    line_chart("Mixed load: p99 latency against parallel requests", {"mixed": [(r_[0], r_[4]) for r_ in rows]},
                               "parallel requests", "p99 ms", logx=True)])
            table(["Parallel", "Ops/s", "MiB/s", "p50 ms", "p99 ms", "Errors %", "Throttled", "Client CPU %"],
                  [[r_[0], _n(r_[1]), _n(r_[2]), _n(r_[3]), _n(r_[4]), _n((r_[5] or 0) * 100, 2), r_[6],
                    _n(r_[7], 0) + ("*" if r_[8] else "")] for r_ in rows])
            for c, n_ in q(f"SELECT concurrency, note FROM r WHERE {W} AND scenario = 'raw.ramp' AND op = 'stop'", ["note"]):
                note(f"The ramp stopped at {c} parallel requests: {n_}.")

        rows = q(f"""SELECT "interval", mib_per_s, p50_ms, p99_ms, max_ms, error_rate FROM r
                     WHERE {W} AND scenario = 'raw.soak' AND op = 'mixed' ORDER BY 1""", ["interval"])
        if rows:
            h2("Raw S3: soak", "Is performance steady over time, or does it drift and spike?")
            charts([line_chart("Throughput per interval", {"mixed": [(r_[0] + 1, r_[1]) for r_ in rows]}, "interval", "MiB/s"),
                    line_chart("p99 latency per interval", {"mixed": [(r_[0] + 1, r_[3]) for r_ in rows]}, "interval", "p99 ms")])
            v = [r_[1] for r_ in rows]
            mean = sum(v) / len(v)
            sd = (sum((x - mean) ** 2 for x in v) / len(v)) ** 0.5
            note(f"{len(rows)} intervals. Throughput mean {_n(mean)} MiB/s, lowest {_n(min(v))}, highest {_n(max(v))}, "
                 f"variation {_n(100 * sd / mean if mean else 0)} % of the mean. Worst single request {_n(max(r_[4] for r_ in rows))} ms.")

        # ---- layouts
        rows = q(f"""SELECT variant, layout, query, any_value(n_files), any_value(chunk_minutes), median(wall_s) * 1000,
                            median(planner_s) * 1000, median(http_requests), median(http_list), median(http_bytes_in) / 1e6,
                            any_value(profile), any_value(days), any_value("group"), any_value(period_days)
                     FROM r WHERE {W} AND op = 'query' AND mode = 'cold' AND error IS NULL AND phase IS NULL
                     GROUP BY variant, layout, query, step ORDER BY query, any_value(n_files), layout"""
                 if "phase" in have and "error" in have else
                 f"""SELECT variant, layout, query, any_value(n_files), any_value(chunk_minutes), median(wall_s) * 1000,
                            median(planner_s) * 1000, median(http_requests), median(http_list), median(http_bytes_in) / 1e6,
                            any_value(profile), any_value(days), any_value("group"), any_value(period_days)
                     FROM r WHERE {W} AND op = 'query' AND mode = 'cold'
                     GROUP BY variant, layout, query, step ORDER BY query, any_value(n_files), layout""", ["mode", "wall_s", "group", "period_days"])
        if rows:
            h2("Layouts: the same files found four ways",
               "With identical data files, what does each way of finding them cost, and how does that change as files get smaller and more numerous?")
            note("Cold runs (DuckDB caches off), median of the repeats. Hive queries include the date and packet path "
                 "predicates a careful client would add; 'Hive, no path predicates' shows what happens without them. 'Hive, computed paths' is a client that builds "
                 "the directory names itself from the channel or packet and the dates, and lists only those directories. "
                 "The DuckLake catalog here is a local DuckDB file, so its lookups do not cross the network.")
            titles = dict(q(f"SELECT DISTINCT query, title FROM r WHERE {W} AND op = 'query' AND title IS NOT NULL", ["title"]))
            profs = sorted({r_[10] for r_ in rows})
            for prof in profs:
                pr = [r_ for r_ in rows if r_[10] == prof]
                if len(profs) > 1:
                    h3(f"Client profile: {prof}")
                multi = len({r_[0] for r_ in pr}) > 1
                for qid in sorted({r_[2] for r_ in pr}):
                    qr = [r_ for r_ in pr if r_[2] == qid]
                    h3(f"{qid}: {titles.get(qid, '')}")
                    if multi:
                        # The small-file sweep: one packet per file, cut ever finer, over the same days of data.
                        by_days = {}
                        for r_ in qr:
                            if r_[12] == "packet" and (r_[13] or 1) == 1:
                                by_days.setdefault(r_[11], set()).add(r_[0])
                        for d_ in sorted(d for d in by_days if len(by_days[d]) > 1):
                            cr = [r_ for r_ in qr if r_[11] == d_ and r_[0] in by_days[d_]]
                            lays = sorted({r_[1] for r_ in cr})
                            charts([line_chart(f"Small-file sweep: wall time against number of files ({d_} days of data)",
                                               {l: [(r_[3], r_[5]) for r_ in cr if r_[1] == l] for l in lays},
                                               "data files in the table", "ms", logx=True, logy=True),
                                    line_chart(f"Small-file sweep: S3 requests against number of files ({d_} days of data)",
                                               {l: [(r_[3], max(r_[7] or 0, 0.5)) for r_ in cr if r_[1] == l] for l in lays},
                                               "data files in the table", "requests", logx=True, logy=True)])
                    table(["Variant", "Channels per file", "File spans", "Days of data", "Files", "Layout", "Wall ms", "Planning ms",
                           "Requests", "of which LIST", "MB read"],
                          [[r_[0], GROUP_NAMES.get(r_[12], r_[12]), _span(r_[13], r_[4]), r_[11], _n(r_[3]), LAYOUT_NAMES.get(r_[1], r_[1]),
                            _n(r_[5]), _n(r_[6]), _n(r_[7], 0), _n(r_[8], 0), _n(r_[9], 2)] for r_ in qr])
            setup = "median(scheme_setup_s) * 1000, median(scheme_setup_requests)" if "scheme_setup_s" in have else "NULL, NULL"
            op_rows = q(f"""SELECT variant, layout, median(open_s) * 1000, median(http_requests), {setup} FROM r
                            WHERE {W} AND op = 'open' AND mode = 'cold' GROUP BY 1, 2 ORDER BY 1, 2""", ["open_s"])
            if op_rows:
                h3("Cost of connecting, before the first query")
                if any(r_[1] == "scheme" for r_ in op_rows):
                    note("Fixed scheme, best case: its per-query numbers assume the reader already holds the layout's fixed "
                         "facts (which days exist and which packet each channel is in). Loading those facts is timed here, "
                         "once per connection, not in each query: 'Open ms' includes it, and 'of which setup' shows it "
                         "alone with the requests it made (they are made by boto3, so they are not in 'Requests'). A reader "
                         "that has the facts compiled in or cached pays none of it; one that fetches them per query pays "
                         "it every time.")
                table(["Variant", "Layout", "Open ms", "Requests", "of which setup ms", "Setup requests"],
                      [[a, LAYOUT_NAMES.get(b, b), _n(c), _n(d, 0), _n(e) if e is not None else "", _n(f, 0) if f is not None else ""]
                       for a, b, c, d, e, f in op_rows])
            b_rows = q(f"""SELECT variant, layout, n_files, data_bytes, metadata_bytes, duration_s FROM r
                           WHERE {W} AND op = 'build_layout' AND scenario = 'layout.build' ORDER BY n_files, layout""", ["metadata_bytes"])
            if b_rows:
                h3("Cost of building each layout's metadata")
                table(["Variant", "Layout", "Files", "Data GB", "Metadata bytes", "Build s"],
                      [[a, LAYOUT_NAMES.get(b, b), _n(c), _n(d / 1e9, 3), _n(e), _n(f, 1)] for a, b, c, d, e, f in b_rows])
            v_rows = q(f"""SELECT variant, chunk_minutes, n_files, bytes, rows, duration_s FROM r
                           WHERE {W} AND op = 'rewrite_variant' AND n_files > 0 ORDER BY n_files""", ["chunk_minutes"])
            if v_rows:
                h3("Cost of re-cutting the data to each strategy (repartitioning)")
                table(["Variant", "Minutes per file", "Files written", "GB", "Bytes per row", "Seconds", "M rows/s"],
                      [[a, b, _n(c), _n(d / 1e9, 3), _n(d / e if e else 0, 2), _n(f, 1), _n(e / f / 1e6 if f else 0, 2)] for a, b, c, d, e, f in v_rows])

        # ---- maintenance
        rows = q(f"""SELECT layout, duration_s, files_before, reads_ok, reads_wrong, reads_failed, p50_ms, max_ms, note, first_error
                     FROM r WHERE {W} AND op = 'compact' ORDER BY layout""", ["reads_wrong"])
        if rows:
            h2("Maintenance: compaction with a reader running",
               "What does it cost to compact small files back into large ones, and does a reader ever see a wrong or failed result meanwhile?")
            st = {(a, b): (c, d) for a, b, c, d in q(f"SELECT layout, phase, data_objects, bytes FROM r WHERE {W} AND op = 'storage'", ["phase"])}
            table(["Layout", "Compaction s", "Data files before", "after", "GB before", "at peak", "after cleanup",
                   "Reads ok", "Reads WRONG", "Reads FAILED", "Reader p50 ms", "Reader max ms"],
                  [[LAYOUT_NAMES.get(r_[0], r_[0]), _n(r_[1], 1), _n(r_[2]), _n(st.get((r_[0], "after"), (None,))[0]),
                    _n(st.get((r_[0], "before"), (0, 0))[1] / 1e9, 3), _n(st.get((r_[0], "peak"), (0, 0))[1] / 1e9, 3) if (r_[0], "peak") in st else "",
                    _n(st.get((r_[0], "after"), (0, 0))[1] / 1e9, 3), r_[3], r_[4], r_[5], _n(r_[6]), _n(r_[7])] for r_ in rows])
            for r_ in rows:
                note(f"{LAYOUT_NAMES.get(r_[0], r_[0])}: {r_[8]}." + (f" First reader error: {r_[9]}" if r_[9] else ""))
            qa = q(f"""SELECT layout, query, phase, median(wall_s) * 1000, median(http_requests), median(http_bytes_in) / 1e6 FROM r
                       WHERE {W} AND op = 'query' AND phase IS NOT NULL GROUP BY 1, 2, 3 ORDER BY 2, 1, 3 DESC""", ["phase"])
            if qa:
                h3("Query cost before and after compaction")
                table(["Query", "Layout", "Phase", "Wall ms", "Requests", "MB read"],
                      [[b, LAYOUT_NAMES.get(a, a), c, _n(d), _n(e, 0), _n(f, 2)] for a, b, c, d, e, f in qa])
        rows = q(f"SELECT layout, commit_index, p50_ms FROM r WHERE {W} AND op = 'commit_window' ORDER BY 1, 2", ["commit_index"])
        if rows:
            h2("Maintenance: many small commits", "Does adding one small file at a time get slower as commits pile up, and how much metadata is left behind?")
            charts([line_chart("Commit time as commits accumulate", {l: [(r_[1], r_[2]) for r_ in rows if r_[0] == l] for l in sorted({r_[0] for r_ in rows})},
                               "commits so far", "median ms per commit", logy=True)])
            s_rows = q(f"""SELECT layout, commits, first_ms, last_ms, total_s, metadata_bytes, count_wall_s * 1000, count_http_requests
                           FROM r WHERE {W} AND op = 'commits_summary' ORDER BY 1""", ["first_ms"])
            table(["Layout", "Commits", "First ms", "Last ms", "Total s", "Metadata bytes", "Count query ms after", "Requests"],
                  [[LAYOUT_NAMES.get(a, a), b, _n(c), _n(d), _n(e, 1), _n(f), _n(g), _n(h, 0)] for a, b, c, d, e, f, g, h in s_rows])

        # ---- ingest policies
        # One section per step: plans repeat a policy in several steps (other maintenance intervals, the VACUUM probe),
        # and their rows must not be drawn as one series.
        W_run = W
        ing_steps = [r_[0] for r_ in q(f"""SELECT step FROM r WHERE {W} AND op IN ('ingest_probe', 'ingest_summary')
                                           GROUP BY step ORDER BY min(ts)""", ["probe", "policy"])] or [None]
        for sid in ing_steps:
            W = W_run + (f" AND step = '{sid}'" if sid else "")
            ing_title = "Ingest policies: never compact, compact on a schedule, or inline" + (f" (step {sid})" if len(ing_steps) > 1 else "")
            rows = q(f"""SELECT layout || ':' || policy, probe, flush, wall_s * 1000, http_requests FROM r
                         WHERE {W} AND op = 'ingest_probe' AND wall_s IS NOT NULL ORDER BY 1, 2, 3""", ["probe", "policy"])
            if rows:
                h2(ing_title,
                   "As small flushes keep arriving, what happens to query time, file count, metadata and bytes written under each policy?")
                info = q(f"SELECT any_value(flush_minutes), any_value(compact_every), any_value(packets) FROM r WHERE {W} AND op = 'ingest_summary'", ["flush_minutes"])
                if info and info[0][0]:
                    note(f"One flush every {info[0][0]} min for {info[0][2]} packets. 'compact' rewrites and 'inline' flushes to files "
                         f"every {info[0][1]} flushes. 'inline' keeps new rows in the DuckLake catalog database until then.")
                cat_kind = q(f"SELECT DISTINCT catalog FROM r WHERE {W} AND op = 'ingest_summary' AND catalog IS NOT NULL", ["catalog"])
                if cat_kind and cat_kind[0][0] == "file":
                    note("The DuckLake catalog in this run was a local file, so inlined rows never crossed a network. "
                         "Re-run with a Postgres catalog before judging inlining.", "warn")
                pols = sorted({r_[0] for r_ in rows}, key=lambda k: ORDER.index(k) if k in ORDER else 99)
                titles = {"history": "One channel, everything ingested so far", "recent_10min": "One channel, the last 10 minutes",
                          "asof_all": "Latest value of every channel"}
                charts([line_chart(f"{titles.get(pr, pr)}: query time as flushes accumulate",
                                   {k: [(r_[2], r_[3]) for r_ in rows if r_[0] == k and r_[1] == pr] for k in pols},
                                   "flushes so far", "ms", logy=True) for pr in ("history", "recent_10min", "asof_all")])
                st = q(f"""SELECT layout || ':' || policy, flush, data_files, metadata_bytes, bytes_written FROM r
                           WHERE {W} AND op = 'ingest_state' ORDER BY 1, 2""", ["data_files"])
                charts([line_chart("Live data files", {k: [(r_[1], max(r_[2], 1)) for r_ in st if r_[0] == k] for k in pols},
                                   "flushes so far", "files", logy=True),
                        line_chart("Metadata or catalog size (layouts with none are not drawn)",
                                   {k: [(r_[1], r_[3] / 1e6) for r_ in st if r_[0] == k and r_[3]] for k in pols},
                                   "flushes so far", "MB", logy=True),
                        line_chart("Bytes written to S3 so far", {k: [(r_[1], max(r_[4] or 0, 1) / 1e6) for r_ in st if r_[0] == k] for k in pols},
                                   "flushes so far", "MB")])
                # Runs before metadata_bytes_written existed charged only DuckLake for its catalog.
                mw = ("metadata_bytes_written", "metadata_bytes_written_how") if "metadata_bytes_written" in have \
                    else ("catalog_bytes_written", "catalog_bytes_written_how")
                sm = q(f"""SELECT layout || ':' || policy, flushes, commit_p50_ms, commit_p99_ms, maint_total_s, final_data_files,
                                  bytes_written / 1e6, final_data_bytes / 1e6, write_amplification, metadata_bytes / 1e6, total_s,
                                  leftover_files, leftover_bytes / 1e6, {mw[0]} / 1e6, write_amplification_total,
                                  metadata_peak_bytes / 1e6, {mw[1]}
                           FROM r WHERE {W} AND op = 'ingest_summary'""", ["write_amplification", "leftover_files", "catalog_bytes_written"])
                sm.sort(key=lambda r_: ORDER.index(r_[0]) if r_[0] in ORDER else 99)
                note("Live = files the table's current state names. Left over = objects still in the bucket that no reader "
                     "needs (for the fixed scheme, one cycle of replaced files kept on purpose so a reader mid-query still "
                     "finds them). Written / live counts data-file bytes only; 'with metadata' adds what each layout "
                     "had to write besides data: every index rewrite, every marker, every Iceberg metadata object, and for "
                     "DuckLake what its catalog database wrote, which is where inlining pays."
                     + ("" if mw[0] == "metadata_bytes_written" else " This run predates that: only DuckLake is charged here."))
                if any(r_[16] and "WAL" in r_[16] for r_ in sm):
                    note("DuckLake's figure is Postgres write-ahead log, and it is not like-for-like with the object bytes of the "
                         "other layouts. WAL is counted for the whole server, so anything else writing to that Postgres during "
                         "the policy is included, and it includes full-page images (after each checkpoint the first change "
                         "to a page writes the whole 8 kB page), so it overstates the logical bytes, most of all on short runs. "
                         "Read it as what the catalog host's disk had to absorb.", "warn")
                table(["Layout:policy", "Flushes", "Commit p50 ms", "Commit p99 ms", "Maintenance s", "Live files", "Left-over files",
                       "MB written", "MB live", "MB left over", "Written / live", "Metadata MB written", "Written / live with metadata",
                       "Metadata MB at end", "Metadata MB peak", "Total s"],
                      [[r_[0], r_[1], _n(r_[2]), _n(r_[3]), _n(r_[4], 1), _n(r_[5]), _n(r_[11]), _n(r_[6], 2), _n(r_[7], 2), _n(r_[12], 2),
                        _n(r_[8], 2) + "x" if r_[8] else "", _n(r_[13], 2), _n(r_[14], 2) + "x" if r_[14] else "", _n(r_[9], 3),
                        _n(r_[15], 3), _n(r_[10], 1)] for r_ in sm])
                how = sorted({r_[16] for r_ in sm if r_[16]})
                if how:
                    table(["Layout:policy", "What 'Metadata MB written' counts"], [[r_[0], r_[16]] for r_ in sm if r_[16]])
                ph = q(f"""SELECT layout || ':' || policy, phase, n, wall_s, cpu_s, pg_cpu_s, net_in_bytes, net_out_bytes, net_loopback_bytes
                           FROM r WHERE {W} AND op = 'phase_resources' AND policy IS NOT NULL""", ["pg_cpu_s", "phase"])
                if ph:
                    h3("Where the time and compute went: commits, maintenance, queries")
                    ph.sort(key=lambda r_: (ORDER.index(r_[0]) if r_[0] in ORDER else 99, r_[1]))
                    table(["Layout:policy", "Phase", "Times", "Wall s", "Client CPU s", "Postgres CPU s", "Network in", "Network out", "Loopback"],
                          [[a, b, c, _n(d, 2), _n(e, 2), _n(f, 2), _bytes(g), _bytes(h), _bytes(i)] for a, b, c, d, e, f, g, h, i in ph])
                ins = q(f"""SELECT layout || ':' || policy, flush, stage, inlined_rows, inlined_rows_current, n_live_tup, n_dead_tup,
                                   last_autovacuum, autovacuum_count, inlined_relation_bytes, inlined_relation_bytes_after_vacuum,
                                   catalog_bytes, catalog_bytes_after_vacuum, vacuum_s
                            FROM r WHERE {W} AND op = 'inline_state' AND inlined_rows IS NOT NULL ORDER BY ts""",
                        ["inlined_rows", "stage", "vacuum_s"])
                if ins:
                    h3("Inlined rows inside Postgres: what flushing leaves behind")
                    if any(r_[2] != "end of policy" and r_[10] is not None for r_ in ins):
                        note("This step ran with vacuum_probe = true: the inlined tables were vacuumed after every flush and "
                             "every cleanup. Its catalog sizes and timings are therefore not comparable with a step that "
                             "leaves vacuuming to Postgres; it exists to show what vacuuming gives back.", "warn")
                    note("After a flush the rows are in Parquet, yet the catalog does not shrink (limitation 20). This table "
                         "says where the space is. Rows = count(*) of DuckLake's inlined-data tables ('current' = not yet "
                         "ended by a flush). Live and dead tuples and the autovacuum time are Postgres's own statistics: "
                         "estimates that lag by about a second. Where a size after VACUUM is shown, a manual plain VACUUM "
                         "was run at that point: always at the end of the policy (after every other number was recorded), "
                         "and at each stage only in steps with vacuum_probe = true, whose other numbers are then not "
                         "comparable with an un-vacuumed step. Plain VACUUM frees space for reuse and returns it to the "
                         "disk only from the end of a table; a smaller file needs VACUUM FULL, which locks the table.")
                    table(["Layout:policy", "After flush", "Stage", "Rows", "Rows current", "Live tuples", "Dead tuples",
                           "Last autovacuum", "Autovacuums", "Inlined tables", "after VACUUM", "Whole catalog", "after VACUUM", "VACUUM s"],
                          [[a, b, c, _n(d, 0), _n(e, 0), _n(f, 0), _n(g, 0), (h_ or "never")[:19], _n(i, 0),
                            _bytes(j), _bytes(k), _bytes(l), _bytes(m), _n(n, 2)] for a, b, c, d, e, f, g, h_, i, j, k, l, m, n in ins])
                last = q(f"""SELECT layout || ':' || policy, probe, wall_s * 1000, http_requests FROM r
                             WHERE {W} AND op = 'ingest_probe' AND wall_s IS NOT NULL
                             QUALIFY flush = max(flush) OVER (PARTITION BY layout, policy) ORDER BY 2, 1""", ["probe"])
                h3("Query cost after the last flush")
                table(["Query", "Layout:policy", "Wall ms", "Requests"],
                      [[titles.get(b, b), a, _n(c), _n(d, 0)] for a, b, c, d in sorted(last, key=lambda r_: (r_[1], ORDER.index(r_[0]) if r_[0] in ORDER else 99))])
                bad = q(f"SELECT layout || ':' || policy, count(*) FROM r WHERE {W} AND op = 'ingest_probe' AND correct = false GROUP BY 1", ["correct"])
                for a, b in bad:
                    note(f"{a}: {b} history probe(s) returned the WRONG row count. Do not trust this policy's timings.", "warn")
                for a, b in q(f"SELECT DISTINCT layout || ':' || policy, note FROM r WHERE {W} AND op = 'ingest_maint' AND note IS NOT NULL", ["note"]):
                    note(f"{a}: {b}.")
        W = W_run

        # ---- catalog growth
        rows = q(f"""SELECT variant, layout, days, n_files, metadata_bytes, data_bytes, add_s, "group", period_days, chunk_minutes,
                            catalog FROM r WHERE {W} AND op = 'catalog_growth' ORDER BY variant, layout, days""", ["add_s"])
        if rows:
            h2("Catalog growth: size against days of data, by partitioning strategy",
               "How large does each layout's metadata become per day of data, and how does the partitioning strategy change that?")
            kind = next((r_[10] for r_ in rows if r_[10]), "file")
            note(f"Each layout's metadata was built one day at a time over the same data files (one commit a day). "
                 f"Index = the sidecar file; DuckLake = the catalog ({'Postgres schema, tables and indexes' if kind == 'postgres' else 'DuckDB file'}); "
                 f"Iceberg = every metadata object in the bucket (snapshots are kept, none expired). Hive has no metadata. "
                 f"Sizes at each day are [measured]; the per-year column is [arithmetic]: growth per day between the "
                 f"first and last day measured, times 365.")
            vs = sorted({r_[0] for r_ in rows}, key=lambda v: max(r_[3] for r_ in rows if r_[0] == v))
            charts([line_chart(f"{v}: metadata size against days of data",
                               {l: [(r_[2], r_[4] / 2**20) for r_ in rows if r_[0] == v and r_[1] == l] for l in ("index", "ducklake", "iceberg")},
                               "days of data", "MiB") for v in vs if len({r_[2] for r_ in rows if r_[0] == v}) > 1])
            out_rows = []
            for v in vs:
                for l in ("hive", "index", "ducklake", "iceberg"):
                    rr = [r_ for r_ in rows if r_[0] == v and r_[1] == l]
                    if not rr:
                        continue
                    a, b = rr[0], rr[-1]
                    per_day = (b[4] - a[4]) / (b[2] - a[2]) if b[2] > a[2] else b[4] / max(1, b[2])
                    out_rows.append([v, GROUP_NAMES.get(b[7], b[7]), _span(b[8], b[9]), LAYOUT_NAMES.get(l, l), b[2], _n(b[3]),
                                     _n(b[3] / max(1, b[2])), _bytes(b[4]), _n(b[4] / max(1, b[3]), 0),
                                     _n(100 * b[4] / b[5], 3) if b[5] else "", _bytes(per_day), _bytes(per_day * 365),
                                     _n(sum(r_[6] for r_ in rr) / max(1, b[2]), 2)])
            table(["Variant", "A file holds", "A file spans", "Layout", "Days", "Files", "Files a day", "Metadata", "Bytes per file",
                   "Metadata % of data", "Growth a day", "A year at this rate [arithmetic]", "Commit s per day of data"], out_rows)

        # ---- compute per query
        rows = q(f"""SELECT query, variant, layout, median(cpu_s), median(wall_s), median(peak_buffer_bytes), max(peak_temp_bytes),
                            any_value(profile), any_value(n_files) FROM r WHERE {W} AND op = 'query' AND mode = 'cold' AND cpu_s IS NOT NULL
                     AND layout <> 'hive_naive' GROUP BY query, variant, layout, step ORDER BY query, any_value(n_files), variant, layout""",
                 ["cpu_s", "peak_buffer_bytes", "mode"])
        if rows:
            h2("Compute per query: CPU seconds and memory",
               "How much processor time and memory does each kind of query cost the client under each layout and strategy?")
            note("Cold runs, median of the repeats. CPU s = processor seconds (user + system) the query used across every "
                 "DuckDB thread; divide by the wall time for cores kept busy. A query with a long wall time and few CPU "
                 "seconds was waiting on storage, not computing. Buffer = DuckDB's peak buffer memory for the query; "
                 "spill = the most it wrote to its temp directory.")
            lays = [l for l in ("hive", "scheme", "index", "ducklake", "iceberg") if any(r_[2] == l for r_ in rows)]
            piv = {}
            for r_ in rows:
                piv.setdefault((r_[0], r_[8], r_[1], r_[7]), {})[r_[2]] = r_
            multi_prof = len({k[3] for k in piv}) > 1
            table(["Query", "Variant"] + (["Profile"] if multi_prof else []) + [f"{LAYOUT_NAMES[l]} CPU s" for l in lays]
                  + [f"{LAYOUT_NAMES[l]} cores busy" for l in lays] + ["Peak buffer (worst layout)", "Spill (worst layout)"],
                  [[k[0], k[2]] + ([k[3]] if multi_prof else []) + [_n(v[l][3], 3) if l in v else "" for l in lays]
                   + [_n(v[l][3] / v[l][4], 2) if l in v and v[l][4] else "" for l in lays]
                   + [_bytes(max(x[5] or 0 for x in v.values())), _bytes(max(x[6] or 0 for x in v.values()))]
                   for k, v in sorted(piv.items(), key=lambda kv: (kv[0][0], kv[0][1] or 0, kv[0][2], kv[0][3]))])

        # ---- scaling with workers
        rows = q(f"""SELECT variant, layout, threads_budget, workers, threads_per_worker, queries_per_s, p50_ms, p99_ms, cpu_s_per_query,
                            cores_used, cores_used_peak, rss_peak_bytes, host_cpu_avg_pct, net_in_bytes / duration_s / 1048576.0,
                            pg_cpu_s / nullif(queries_done, 0), agree, profile, host_cpus
                     FROM r WHERE {W} AND op = 'workers_level' ORDER BY variant, profile, threads_budget, layout, workers""", ["queries_per_s"])
        if rows:
            h2("Scaling with query workers",
               "When several query clients run at once on this machine, how do throughput, latency, CPU and memory respond?")
            note("Each worker is its own process with its own DuckDB, running the query set cold in a loop; all workers "
                 "start together. The DuckDB thread budget is shared out between the workers of a level, so a level with "
                 "more workers has the same threads in more processes. Memory is the peak resident memory of all workers "
                 "together. Catalog CPU is what Postgres processes on this machine spent per query (blank or zero when "
                 "the catalog is a file or on another machine).")
            for v, prof, budget in sorted({(r_[0], r_[16], r_[2]) for r_ in rows}):
                rr = [r_ for r_ in rows if (r_[0], r_[16], r_[2]) == (v, prof, budget)]
                h3(f"{v}, profile {prof}, {budget} DuckDB threads in total")
                if len({r_[3] for r_ in rr}) > 1:
                    charts([line_chart("Queries per second against workers", {l: [(r_[3], r_[5]) for r_ in rr if r_[1] == l] for l in LAYOUT_NAMES},
                                       "query workers", "queries/s"),
                            line_chart("Cores kept busy against workers", {l: [(r_[3], r_[9]) for r_ in rr if r_[1] == l] for l in LAYOUT_NAMES},
                                       "query workers", "cores"),
                            line_chart("Peak memory of all workers against workers", {l: [(r_[3], r_[11] / 2**30) for r_ in rr if r_[1] == l] for l in LAYOUT_NAMES},
                                       "query workers", "GiB")])
                table(["Layout", "Workers", "Threads each", "Queries/s", "p50 ms", "p99 ms", "CPU s per query", "Cores busy", "Cores busy (peak)",
                       "Peak memory", "Host CPU %", "Network in MiB/s", "Catalog CPU s per query", "Same answers"],
                      [[LAYOUT_NAMES.get(r_[1], r_[1]), r_[3], r_[4], _n(r_[5], 2), _n(r_[6]), _n(r_[7]), _n(r_[8], 3), _n(r_[9], 2), _n(r_[10], 2),
                        _bytes(r_[11]), _n(r_[12], 0), _n(r_[13], 2), _n(r_[14], 4), "yes" if r_[15] else "NO"] for r_ in rr])
            wq = q(f"""SELECT variant, query, layout, workers, p50_ms, query_cpu_s, peak_buffer_bytes FROM r
                       WHERE {W} AND op = 'workers_query' ORDER BY variant, query, layout, workers""", ["query_cpu_s"])
            if wq:
                h3("Per query: median latency and CPU seconds at each level")
                levels = sorted({r_[3] for r_ in wq})
                piv = {}
                for r_ in wq:
                    piv.setdefault((r_[0], r_[1], r_[2]), {})[r_[3]] = r_
                table(["Variant", "Query", "Layout"] + [f"p50 ms, {w} workers" for w in levels] + [f"CPU s, {w} workers" for w in levels]
                      + ["Peak buffer"],
                      [[k[0], k[1], LAYOUT_NAMES.get(k[2], k[2])] + [_n(v[w][4]) if w in v else "" for w in levels]
                       + [_n(v[w][5], 3) if w in v else "" for w in levels] + [_bytes(max(x[6] or 0 for x in v.values()))]
                       for k, v in sorted(piv.items(), key=lambda kv: (kv[0][0], kv[0][1], ORDER.index(kv[0][2]) if kv[0][2] in ORDER else 99))])

        # ---- what each step cost this machine
        rows = q(f"""SELECT step, scenario, profile, duration_s, cpu_s, cores_used, cores_used_peak, host_cpu_avg_pct, host_cpu_peak_pct,
                            rss_peak_bytes, host_mem_peak_bytes, net_in_bytes, net_out_bytes, disk_read_bytes, disk_write_bytes,
                            pg_cpu_s, pg_rss_peak_bytes, work_dir_peak_bytes, host_cpus FROM r
                     WHERE {W} AND op = 'step_resources' ORDER BY ts""", ["host_cpu_avg_pct", "rss_peak_bytes"])
        pgrows = q(f"""SELECT step, pg_wal_bytes, pg_commits, pg_rows_inserted, pg_rows_deleted, pg_blocks_read, pg_database_bytes
                       FROM r WHERE {W} AND op = 'step_resources' AND pg_wal_bytes IS NOT NULL ORDER BY ts""", ["pg_wal_bytes"])
        pgst = dict(q(f"SELECT step, pg_exec_ms FROM r WHERE {W} AND op = 'step_resources' AND pg_exec_ms IS NOT NULL", ["pg_exec_ms"]))
        if rows:
            h2("Resource use on this client, step by step",
               "What did each step cost the machine that ran it: processor, memory, network, disk, and the catalog server?")
            hi = states[rid]["host"]
            note(f"Sampled every second on {hi['host']} ({hi['cpus']} cores, {hi['ram_gb']} GiB). 'Tool' is this harness "
                 f"and every process it started; 'host' is the whole machine, so other tenants show up there. Cores busy "
                 f"= CPU seconds divided by duration. Postgres columns cover Postgres processes on this machine only. "
                 f"The full time series is in records.parquet as op = 'resource_sample'.")
            table(["Step", "Profile", "Duration s", "Tool CPU s", "Cores busy", "Cores busy (peak)", "Host CPU % avg", "Host CPU % peak",
                   "Tool memory peak", "Host memory peak", "Network in (no loopback)", "Network out (no loopback)", "Disk read", "Disk written",
                   "Postgres CPU s", "Postgres memory peak", "Work dir peak"],
                  [[r_[0], r_[2], _n(r_[3]), _n(r_[4]), _n(r_[5], 2), _n(r_[6], 2), _n(r_[7], 0), _n(r_[8], 0), _bytes(r_[9]), _bytes(r_[10]),
                    _bytes(r_[11]), _bytes(r_[12]), _bytes(r_[13]), _bytes(r_[14]), _n(r_[15]), _bytes(r_[16]), _bytes(r_[17])] for r_ in rows])
            if pgrows:
                h3("What the catalog database did, from Postgres's own statistics")
                note("Asked of the server, so it holds wherever Postgres runs. WAL is everything the server wrote in the "
                     "step (all databases). Statement time needs pg_stat_statements; blank means it is not installed.")
                table(["Step", "WAL written", "Commits", "Rows inserted", "Rows deleted", "Blocks read from disk",
                       "Statement time s", "Database size at end"],
                      [[a, _bytes(b), _n(c), _n(d), _n(e), _n(f), _n(pgst[a] / 1000, 2) if a in pgst else "", _bytes(g)]
                       for a, b, c, d, e, f, g in pgrows])

    # ---- clients side by side
    if len(run_ids) > 1:
        rows = q("""SELECT query, layout, variant, client, median(wall_s) * 1000 FROM r
                    WHERE op = 'query' AND mode = 'cold' GROUP BY 1, 2, 3, 4 ORDER BY 1, 3, 2, 4""", ["mode", "wall_s"])
        if rows:
            h2("Clients side by side", "How much does where the client runs change each layout's query time?")
            clients = sorted({r_[3] for r_ in rows})
            piv = {}
            for a, b, c, d, e in rows:
                piv.setdefault((a, c, b), {})[d] = e
            table(["Query", "Variant", "Layout"] + [f"{c} ms" for c in clients] + ([f"{clients[-1]} / {clients[0]}"] if len(clients) == 2 else []),
                  [[k[0], k[1], LAYOUT_NAMES.get(k[2], k[2])] + [_n(v.get(c)) for c in clients]
                   + ([_n(v[clients[-1]] / v[clients[0]], 2) + "x"] if len(clients) == 2 and all(c in v for c in clients) and v[clients[0]] else
                      ([""] if len(clients) == 2 else [])) for k, v in sorted(piv.items())])
        rows = q("SELECT client, op, max(mib_per_s) FROM r WHERE scenario = 'raw.net' AND op IN ('put', 'get') GROUP BY 1, 2 ORDER BY 2, 1", ["mib_per_s"])
        if rows:
            table(["Client", "Op", "Peak MiB/s (large objects)"], [[a, b, _n(c)] for a, b, c in rows])

    rows = q("SELECT run_id, step, layout, variant, query, error FROM r WHERE error IS NOT NULL LIMIT 50", ["error"])
    if rows:
        h2("Errors", "Measurements that failed, so they are not silently missing above.")
        table(["Run", "Step", "Layout", "Variant", "Query", "Error"], [[a, b, c or "", d or "", e or "", (f or "")[:160]] for a, b, c, d, e, f in rows])

    out = out or os.path.join(cfg.results_dir, run_ids[0] if len(run_ids) == 1 else "compare-" + "-vs-".join(run_ids))
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "report.md"), "w") as f:
        f.write("\n".join(md) + "\n")
    with open(os.path.join(out, "report.html"), "w") as f:
        f.write(f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>{title}</title><style>{CSS}</style></head>"
                f"<body><main>{''.join(hl)}</main></body></html>")
    return f"wrote {os.path.join(out, 'report.html')} and report.md"
