# v0.1.36 P2b — Filter Suggestions: Off-Thread, Cancellable, Never Stale

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** "Değerleri Listele" never blocks the Qt thread, an older search can never overwrite a newer one, and a running DISTINCT can be cancelled by the user, a new search, a source change or closing the dialog.

**Architecture:** `_request_suggestions` takes dtype from the already loaded schema (`_known_columns`) and moves the read lease into the worker. Each request gets a monotonically increasing id and a `QueryCancel` handle; the engine attaches its DuckDB connection to the handle so the GUI can call `interrupt()`. Results/errors carry the request id and are dropped unless current. The suggestion dialog shows elapsed time and an İptal button.

**Also (v0.1.35 follow-ups from 26.11 Windows run):** start the catalog warm-up after the window is shown (startup 0.06 s → 0.4 s regression); concurrent `_read_all_runs` scans of the same root are serialized so a second scanner reuses the first one's parsed manifests (duplicate 4.1 s scan seen at start).

**Evidence:** `base.py` line 268 ran `run_read_lease` (several SMB operations, can wait for the Trash guard) on the GUI thread; `_suggestions_loaded` checked generation/source but not the search, so a slow earlier search could replace a newer list; DISTINCT over 40–50 Parquet files measured 1.5–4 s with no way to stop it.

## Global Constraints
- Exact DISTINCT semantics unchanged (bounded 100, same ordering/filters); no preloading.
- Read lease still held for the whole DISTINCT (Trash safety).
- EPYS, Parquet, manifests, trash/lock rules unchanged.

## Tasks
### Task 1: Cancellable engine query
- [x] RED: pre-cancelled handle raises `QueryCancelledError` without querying; cancel from another thread interrupts a heavy DISTINCT within 2 s; normal call unchanged.
- [x] GREEN: `QueryCancel` (attach/detach/cancel with lock) in `storage/query.py`; `distinct_values(..., cancel=None)`.

### Task 2: Async, id-guarded suggestions in ExplorerPage
- [x] RED (Qt): no lease on GUI thread and request returns immediately while lease blocks; older result dropped after newer; new request / source change / dialog close cancel the in-flight query; cancelled outcome is silent.
- [x] GREEN: base.py changes; FilterWidget `suggestions_cancelled` signal; dialog İptal + elapsed timer.

### Task 3: Startup and scan single-flight
- [x] RED: MainWindow constructor does not start the refresh before the event loop runs; two concurrent cold scans read each manifest once.
- [x] GREEN: `QTimer.singleShot(0, request_refresh)`; per-root scan lock in `_read_all_runs`.

### Task 4: Release
- [x] Version 0.1.36, CHANGELOG, GUNCELLEME_v0.1.36.md, full suite green, repeated runs for thread tests.
