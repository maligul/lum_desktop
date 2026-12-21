# LÜM v0.1.50 — Local Mirror + Risk data source and production scope Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Read Parquet from a local copy instead of the network share. Each completed run's files are copied once, sequentially, to `<local_cache>/mirror/<run_id>/…`. Every query then reads the local copy whenever one exists.

**Why (21.12 measurements on the user's PC, 2026-11):**
- **DuckDB reading over SMB:** about 1 MB/s with about 0.4 s per file open. Hourly consumption (257 MB, 111 M rows) could not even be deduplicated in 3 minutes.
- **Plain copy of the same files:** about 2 MB/s. That is 1.1 min for hourly production and 2.3 min for hourly consumption.
- **The same narrow read on the local copies:** 0.1–0.2 s.
- An occasional "Beklenmeyen ağ hatası" during reads also goes away once the data is local.

**Architecture:**
- **Runs are immutable once complete**, so a mirror entry keyed by run id never goes stale. A new resume or re-fetch is a new run that gets copied in addition.
- **One choke point:** `RunCatalog.files(run, dataset)` returns the local path for every file whose local copy exists with the manifest's size, and the share path otherwise.
- **Callers need no change.** Analysis, Risk, the hourly pages, the match check and the data model all go through it.
- **Copying is explicit.** It runs in a worker with progress and cancel, inside `run_read_lease` (it is a read). Pages that need heavy data call `ensure_local(runs, datasets)` first.
- **Size limit:** `max_gb`. Least-recently-used runs are dropped. A run that left the catalog (trash/purge) is dropped on the next prune.

**Tech Stack:** Python stdlib (`shutil.copyfile`, atomic temp + rename), existing RunCatalog / leases / FunctionWorker.

**Spec:** this plan (design accepted from the 21.12 measurements). Risk design: `docs/superpowers/specs/2026-12-21-lum-risk-analysis-design.md`.

## Global Constraints

- Nothing is written to the shared root. Only reads, plus the read lease the app already takes for reads.
- No EPYS requests.
- Mirror files live under `<local_cache>/mirror/`.
- A partially copied file is never used. Copies go to a sibling temp file and are renamed after the size check.
- Two app instances on one PC may share the cache. Copy writes are atomic, the index is rebuilt from disk, and no lock file is placed on the share.
- New optional config `[desktop]` keys (only in `config.example.toml`):
  - `mirror_enabled = true`
  - `mirror_max_gb = 20.0`
- UI text is Turkish. Workers use `isValid` guards.

## Review Focus

1. **Share file changed size / run reprocessed** → local copy not used (size mismatch), re-copied on next ensure (T1).
2. **Cancel in the middle of a 157 MB file** → no partial file left, share untouched, next ensure resumes from the first missing file (T1).
3. **Disk full / OSError while copying** → clear Turkish message, partial temp removed, queries keep using the share (T1).
4. **Run trashed after mirroring** → `files()` raises as today (tombstone check first), and prune deletes the local copy (T2).
5. **mirror_enabled = false** → behaviour identical to v0.1.49 (T2).

---

### Task 1: Mirror store

**Files:** Create `src/lum_app/storage/mirror.py`; Test `tests/test_mirror.py`.

**Interfaces:**
- `LocalMirror(cache_dir: Path, *, max_bytes: int)`.
- `local_path(run_id, share_path: Path, expected_size: int | None) -> Path | None`. Returns a path only when the copy exists and its size equals the share file's size: the manifest size when present, else a cached `stat`.
- `missing(catalog, runs, datasets) -> list[tuple[RunInfo, str, Path]]`.
- `ensure(catalog, layout, runs, datasets, *, cancel: threading.Event, progress(done_bytes, total_bytes, text)) -> EnsureResult(copied_files, copied_bytes, seconds, skipped_existing)`.
  - Runs inside `run_read_lease(layout, run ids)`.
  - Copies file by file to `name.part`, verifies the size, then `os.replace`.
  - Cancel is checked between 8 MB chunks (`shutil.copyfileobj` loop).
  - Raises `MirrorError` with a Turkish text on `OSError`.
- `prune(catalog) -> int` (bytes freed). Drops run folders not in the catalog. Then drops the least recently touched folders until the total is ≤ max_bytes. `touch` = mtime of `<run>/.used`, updated by `local_path` hits at most once per minute.
- `usage() -> dict` (runs, files, bytes).
- `clear()`.
- [ ] Failing tests:
  - `test_ensure_copies_and_local_path_hits`
  - `test_size_mismatch_not_used` **[RF-1]**
  - `test_cancel_leaves_no_partial_and_resumes` **[RF-2]**
  - `test_oserror_message_and_cleanup` **[RF-3]**
  - `test_prune_drops_unknown_runs_then_lru`
  - `test_share_untouched`
- [ ] RED → implement → GREEN → commit `v0.1.50 T1: local mirror store`

### Task 2: Catalog integration + config

**Files:** Modify `src/lum_app/storage/catalog.py` (`files()` consults `mirror.local_path`), `src/lum_app/config.py` (`DesktopConfig.mirror_enabled`, `mirror_max_gb`, validation), `config.example.toml`, `src/lum_app/desktop/app.py` / main window (process-wide `set_default_mirror(LocalMirror(...))` at start; scripts can call it too). Test `tests/test_mirror_catalog.py`.

**Interfaces:** `storage.mirror.set_default_mirror(mirror | None)`, `default_mirror()`. `RunCatalog.files()` applies it **after** the tombstone check.
- [ ] Failing tests:
  - `test_files_use_local_copy_when_present`
  - `test_trashed_run_still_raises` **[RF-4]**
  - `test_disabled_mirror_identical` **[RF-5]**
  - `test_build_source_reads_local` (`read_parquet` paths point into the mirror)
  - `test_config_defaults_and_validation`
- [ ] RED → implement → GREEN → commit `v0.1.50 T2: catalog reads local copies`

### Task 3: Pages ensure local data

**Files:**
- Modify `src/lum_app/desktop/screens/risk.py`: the run first ensures, per period, the hourly, monthly and approved runs of the chosen kinds. The progress bar shows "Yerele alınıyor: 2026-11 · 84/257 MB". İptal stops the copy.
- Modify `src/lum_app/desktop/screens/workspace.py`: for a heavy plan, Çalıştır ensures that plan's runs first, with progress and cancel.
- Create `src/lum_app/desktop/mirror_panel.py`: a **Yerel önbellek** dialog, opened from the main window's help/settings menu. It shows the size, a "Seçili dönemleri yerele al" action (periods × groups) and Temizle.
- Tests: `tests/test_risk_page_qt.py`, `tests/test_workspace_page_qt.py`, `tests/test_mirror_panel_qt.py`.
- [ ] Failing tests:
  - `test_risk_run_mirrors_first_and_reads_local`
  - `test_risk_cancel_during_copy`
  - `test_workspace_heavy_run_mirrors_first`
  - `test_panel_shows_usage_and_clears`
  - `test_panel_prefetch_periods`
- [ ] RED → implement → GREEN (full suite) → commit `v0.1.50 T3: pages read local data`

### Task 4: Diagnose, docs, version

**Files:**
- Modify `scripts/diagnose_read_speed.py`: a **mirror** section with mirror usage, and per table "yerelde: x/y dosya".
- Modify `scripts/diagnose_risk.py`: with `--mirror`, it first ensures local copies of the period. That writes only to the local cache, and the step is timed.
- Docs and version: `GUNCELLEME_v0.1.50.md`, CHANGELOG, README, version 0.1.50.
- [ ] Failing tests:
  - `test_read_speed_reports_mirror`
  - `test_diagnose_risk_mirror_flag_reads_local`
- [ ] RED → implement → GREEN → full suite → commit.

### Task 5: Risk data source — LÜM (Ekran 4) or Onaylı sayaç (Ekran 5)  *(added 21.12)*

User request (21.12):
- For 40Z meters the risk analysis must optionally run on approved hourly data:
  - Production uses **kayıplı veriş** (`lossesSupply`).
  - Consumption uses **kayıplı çekiş** (`lossesWithdrawal`).
- Power (installed / contract), VKN, group, company and source type come from the LÜM data (Ekran 1) of the same EIC and period.
- The user chooses the source. The Ekran 4 path stays untouched; this is a separate builder.

**Files:** Create `src/lum_app/risk/features_approved.py`. Modify `src/lum_app/risk/run.py` (`source='lum'|'approved'`; result and run.json record it) and `src/lum_app/desktop/screens/risk.py` (a **Veri kaynağı** combo: "LÜM saatlik (Ekran 4)" / "Onaylı sayaç saatlik (Ekran 5)"). Test `tests/test_risk_features_approved.py`, page test.

**Interfaces:**
- `build_period_features_approved(kind, period, *, …same kwargs…, lease=True) -> pa.Table`. It returns the same `FEATURE_COLUMNS`, with `meter_key = 'eic'`.
- Source tables: `approved_meter_hourly/meter_hourly` (EIC via `eic` binding, hour via `hour` binding).
- Values are MWh × 1000 → kWh, so all checks and thresholds stay in kWh.
- A meter is in `production` when its EIC appears in Ekran 1 monthly production for the period, and in `consumption` when it appears in Ekran 1 monthly consumption. A meter in both appears in both kinds.
- Descriptors and power come from that Ekran 1 row (min over duplicates). Region and city come from Ekran 2 as in the LÜM path.
- `monthly_totals` for K3/K7 stays Ekran 1 (LÜM), so the two sources share the monthly comparison. This is stated in the run summary.
- [ ] Failing tests:
  - `test_approved_values_converted_to_kwh`
  - `test_power_and_descriptors_from_lum_by_eic`
  - `test_meter_in_both_kinds`
  - `test_meters_without_lum_row_dropped_and_counted`
  - `test_run_records_source`
  - `test_page_source_combo`
- [ ] RED → implement → GREEN → commit `v0.1.50 T5: risk on approved hourly data`

### Task 6: Production scope — çatı (40Z / EIC) vs arazi (tesisat no)  *(added 21.12)*

User request (21.12): production facilities whose `uniqueId` is not a 40Z EIC are land installations (no shading) and have a cleaner profile than rooftop 40Z ones. The analysis needs an option to run only on those. Rooftop-only and all-together are the other two options.

**Files:** Modify `src/lum_app/risk/features.py` (new column `facility_class` = `'çatı'` when meter_key = 'eic', `'arazi'` otherwise; production only), `src/lum_app/risk/features_approved.py` (always 'çatı'), `src/lum_app/risk/checks.py` (production peer levels gain the class: kurum × kaynak × sınıf × bölge → kurum × kaynak × sınıf → kaynak × sınıf), `src/lum_app/risk/run.py` (`scope='all'|'roof'|'land'`, filters production features before checks), and the page (a **Üretim kapsamı** combo: "Tümü" / "Yalnız arazi (tesisat no'lu)" / "Yalnız çatı (40Z)"). The approved source forces 'roof' and disables the combo, with a note. Tests: `tests/test_risk_checks.py`, `tests/test_risk_run.py`, page test.
- [ ] Failing tests:
  - `test_facility_class_column`
  - `test_peer_groups_split_by_class` (a land meter is never compared with roof meters)
  - `test_scope_land_only`
  - `test_scope_roof_only`
  - `test_approved_source_forces_roof`
  - `test_page_scope_combo`
- [ ] RED → implement → GREEN → commit `v0.1.50 T6: production scope and class-aware peers`

## After v0.1.50 (unchanged order)

v0.1.51 Risk Faz 2:
- **K5 usulsüzlük karşılaştırma.** Monthly irregularity records give VKN + Grup No (sometimes the installation no). From those, find the group's EICs in Ekran 1. Take their hourly behaviour up to the irregularity from Ekran 4/5 (local mirror). Then search for unflagged meters with similar behaviour.
- **K6 Isolation Forest.**
- **Excel sheets 5–6.**
