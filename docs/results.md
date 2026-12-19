# Results

Each run writes to `results/<run id>/`:

| File | What |
|---|---|
| `records.jsonl` | One JSON object per measurement, appended as it happens |
| `records.parquet` | The same rows, written when the run ends |
| `state.json` | Plan, client, host, and the status of every step (how a run resumes) |
| `run.log` | The console log |
| `report.html`, `report.md` | Written by `s3stress report` |

`s3stress publish <run id>` copies the first three into the scratch bucket under `results/<run id>/`;
`s3stress fetch <run id>` brings them to another machine.

## Columns on every row

`run_id`, `ts`, `step`, `scenario`, `profile` (and `profile_threads`, `profile_memory`, `profile_pinned`),
`client` (the label from config), `host`, `op`.

## Rows by `op`

| `op` | From | Main columns |
|---|---|---|
| `put`, `get`, `range`, `mixed` | raw load steps | `object_size`, `concurrency`, `ops_per_s`, `mib_per_s`, `p50_ms`, `p90_ms`, `p99_ms`, `p999_ms`, `max_ms`, `ttfb_p50_ms`, `n_ok`, `n_errors`, `n_throttled`, `error_rate`, `errors`, `client_cpu_pct`, `client_limited`, `nic_mib_per_s` |
| `list_all`, `list_delimiter`, `populate`, `delete_batch` | `raw.list` | `shape`, `n_keys`, `duration_s`, `keys_per_s`, `ms_per_page` |
| `stop` | any sweep | `concurrency`, `note` |
| `stage_copy`, `rewrite_variant`, `build_layout` | layout building | `variant`, `layout`, `group`, `period_days`, `chunk_minutes`, `n_files`, `bytes`, `metadata_bytes`, `catalog`, `duration_s` |
| `open` | `layout.query` | `variant`, `layout`, `mode`, `open_s`, request counts |
| `query` | `layout.query`, `maint.compact` (`phase` = before/after) | `variant`, `layout`, `query`, `mode`, `repeat`, `group`, `period_days`, `n_files`, `wall_s`, `planner_s`, `http_requests`, `http_get`, `http_head`, `http_list`, `http_bytes_in`, `result_rows`, `result_digest`, `files_selected` |
| `agreement` | `layout.query` | `variant`, `query`, `agree`, `digests` |
| `compact`, `storage`, `cleanup`, `clone` | `maint.compact` | `layout`, `duration_s`, `reads_ok`, `reads_wrong`, `reads_failed`, `phase`, `objects`, `bytes`, `data_objects` |
| `commit_window`, `commits_summary` | `maint.commits` | `layout`, `commit_index`, `p50_ms`, `first_ms`, `last_ms`, `metadata_bytes` |
| `ingest_probe` | `maint.ingest` | `layout`, `policy`, `flush`, `probe`, `wall_s`, request counts, `expected_rows`, `correct` |
| `ingest_state` | `maint.ingest` | `flush`, `data_files`, `data_bytes`, `metadata_bytes`, `bytes_written`, `commit_p50_ms` |
| `ingest_maint` | `maint.ingest` | `flush`, `duration_s`, `note` |
| `ingest_summary` | `maint.ingest` | `flushes`, `commit_p50_ms`, `commit_p99_ms`, `maint_total_s`, `final_data_files`, `bytes_written`, `final_data_bytes`, `write_amplification`, `metadata_bytes`, `catalog` |
| `layout_error` | anything layout-specific that failed | `layout`, `error` |

## Asking your own questions

```sql
-- duckdb
SELECT variant, layout, median(wall_s) * 1000 AS ms, median(http_requests) AS requests
FROM 'results/*/records.parquet'
WHERE op = 'query' AND mode = 'cold' AND query = 'q1_point_1h'
GROUP BY ALL ORDER BY requests;
```

Evidence tags, following the lakehouse wiki: a number in a report is [measured] by the run named beside it. Sizing
statements in the plans and runbook are [arithmetic] and say so.
