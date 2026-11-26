# v0.1.35 Responsive Catalog + Maintenance Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** No screen switch blocks the Qt thread on shared-folder I/O; catalog refresh becomes incremental; the known red tests are resolved.

**Architecture:** `RunCatalog._read_all_runs` reuses parsed manifests whose (mtime_ns, size) is unchanged (one directory listing instead of 133 opens). GUI page catalogs run in *background mode*: `list_runs`/`periods`/`cache_is_stale` are memory-only; a single-flight daemon thread refreshes the shared snapshot and notifies listeners; `MainWindow` bridges the notification to a Qt signal and reloads the visible page from memory. The snapshot lock is never held during disk I/O.

**Tech Stack:** Python 3.12–3.14, PySide6, threading, os.scandir.

**Evidence:** 2026-11-25 Windows diagnosis (`lum_health_*.json`, `lum_ui_summary_*.txt`): manifest read ≈50 ms each, 133 manifests → 2.6–3.1 s full scan; GUI reloads 3.0–6.3 s on the main thread; main thread also waited 1.8 s on `_snapshot_lock` while a worker scanned.

## Global Constraints

- EPYS requests, payloads, Parquet/manifest formats, run_id, trash/lock safety rules: unchanged.
- Non-GUI callers (ETL, CLI, trash, E0) keep current semantics: `RunCatalog(layout)` still returns a fresh listing (incremental reuse only skips unchanged files).
- Queries still revalidate on the worker (`get`, `files`, read lease) – a stale GUI list can never read a trashed run.
- Acceptance: same `watch_lum_ui` tour → every NAV ≤ 200 ms on Windows/SMB.

## File Structure

- `src/lum_app/storage/catalog.py` – incremental manifest cache; background snapshot state, listeners, single-flight refresh.
- `src/lum_app/desktop/screens/base.py` – page catalogs use background mode.
- `src/lum_app/desktop/main_window.py` – warm-up at start, Qt bridge signal, memory-only navigation, visible page reload on change.
- `src/lum_app/desktop/screens/{monthly_summary,hourly_detail,merged}.py` – preserve run/view selection on reload.
- `src/lum_app/storage/run_use.py` – never create a missing shared root (E0 bug).
- Tests: `tests/test_catalog_incremental.py`, `tests/test_catalog_background.py`, `tests/test_main_window_nav_no_io_qt.py`, `tests/test_run_lease_missing_root.py`; updates to 3 stale tests.
- `scripts/diagnose_lum_health.py` → `scripts/diagnose_lum_storage.py` (avoid clobbering the user's own script); `watch_lum_ui.py` imports from the new name with fallback.

---

### Task 1: Incremental manifest scan
- [x] RED: unchanged manifests are not re-read; changed/new/deleted/corrupt-then-fixed handled; periodic full rescan.
- [x] GREEN: per-root cache keyed by file name → (mtime_ns, size, RunInfo|None) under a short lock; reads outside the lock.

### Task 2: Background snapshot mode
- [x] RED: memory-only ops never touch disk on the calling thread; first call returns [] and triggers one refresh; single-flight under concurrent requests; main thread does not wait for an in-flight scan; invalidate keeps old list visible; listeners fire on change only; tombstoned runs hidden after refresh.
- [x] GREEN: `RunCatalog(layout, cache_ttl=10, background=True)`.

### Task 3: GUI wiring
- [x] RED (Qt offscreen): navigating every page performs no catalog disk I/O on the main thread; visible page populates when the first snapshot arrives; selection preserved across refresh.
- [x] GREEN: base page background catalog; MainWindow bridge/warm-up; selection preservation.

### Task 4: Maintenance
- [x] E0: read lease refuses a missing shared root (RED existing test → GREEN).
- [x] Update stale tests to B1 behaviour (manual resume; worker-side validation; verified-batch completion rule).
- [x] `openpyxl` in dev extras; diagnosis script rename + lock heuristic (ignore permanent `.guard`, report zombie `running` manifests).
- [x] Version 0.1.35, CHANGELOG, GUNCELLEME_v0.1.35.md, full suite green.
