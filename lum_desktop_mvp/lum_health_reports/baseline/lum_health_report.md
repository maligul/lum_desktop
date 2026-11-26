# LUM v0.1.33 read-only baseline diagnosis

- Date UTC: 2026-11-12T07:12:58+00:00
- Run ID: `r-20261111T161353-8afdc0b6`
- Period: `2026-10`
- Probe timeout: 30 seconds each
- Shared paths, raw data values, passwords and TGT are intentionally not included.

## Probe results

| Probe | Status | Duration (s) |
|---|---|---:|
| manifest | ok/partial | 0.23 |
| batches | ok/complete | 2.234 |
| catalog | ok/complete | 7.673 |
| share | ok | 0.26 |
| local | ok | 0.173 |
| parquet_errors | ok | 0.994 |

## Selected run

- Manifest status: **partial**; error_count: **1**
- Finished: True
- Normalization: **not_published**; detailed errors in batch outcomes below
- Raw rows: 86251
- Normalized rows: 0

## Combined normalization diagnosis

```json
{
  "diagnosis": "normalization_stage_failed",
  "stage_error_count": 1,
  "request_error_count": 0,
  "batch_scan_limited": false
}
```

## Latest per-source outcomes (sample-limited)

```json
{
  "approved_meter": {
    "success": 94969,
    "empty": 42
  },
  "input_rejects": {
    "success": 1
  },
  "normalization_errors": {
    "error": 1
  }
}
```

## Error examples from batches (redacted)

```json
[
  {
    "dataset": "normalization_errors",
    "error_type": "[WinError 206] Dosya adı veya uzantısı çok uzun",
    "detail": "[WinError 206] Dosya adı veya uzantısı çok uzun: '[NETWORK_PATH]"
  }
]
```

## Error examples from parquet_errors (redacted)

```json
[
  {
    "dataset": "errors",
    "request_name": "approved_meter_normalization",
    "detail": "[WinError 206] Dosya adı veya uzantısı çok uzun: '[NETWORK_PATH]"
  }
]
```

## Other metrics

```json
{"catalog": {"status": "complete", "sampled_manifests": 133, "limit_reached": false, "listing_seconds": 0.001, "json_read_seconds": 7.515, "read_errors": 0, "status_counts": {"success": 74, "failed": 27, "partial": 29, "running": 3}, "group_counts": {"monthly_summary": 86, "approved_meter": 26, "hourly_detail": 11, "approved_meter_hourly": 4, "approved_meter_phase_hourly": 2, "approved_meter_hourly_other": 4}, "period_counts": {"2026-08": 41, "2026-09": 27, "2026-07": 17, "2026-06": 23, "2026-05": 19, "2026-10": 6}}}
{"share": {"checks": {"root": {"status": "ok", "seconds": 0.018, "is_directory": true, "size_bytes": null}, "run_manifests": {"status": "ok", "seconds": 0.012, "is_directory": true, "size_bytes": null}, "locks": {"status": "ok", "seconds": 0.019, "is_directory": true, "size_bytes": null}, "trash": {"status": "ok", "seconds": 0.031, "is_directory": true, "size_bytes": null}, "selected_run_manifest": {"status": "ok", "seconds": 0.0, "is_directory": false, "size_bytes": 8610}}}}
{"local": {"status": "ok", "local_disk_free_gb": 305.14, "staging_temporary_directory_count": 0, "staging_directory_exists": true}}
```

## Interpretation notes

- A partial status means the run has finished with errors; it is not an active background task.
- No published normalization with normalization_errors suggests stage/partition failure; examine error examples.
- No published normalization without stage errors requires checking raw rows, batch error and published generation metadata.
- Filtering DISTINCT values can scan all underlying Parquet files even with a 10-value result limit.
- A timeout is a measurement: the subprocess was terminated; it is not permission to delete files or locks.

No data was modified in the common root by this diagnostic tool.
