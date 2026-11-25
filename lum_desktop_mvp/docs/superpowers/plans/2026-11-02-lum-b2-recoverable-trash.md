# LUM Package B2 Recoverable Trash Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give operators a safe, shared, reversible way to remove a selected run and its exclusively owned data from normal views, restore it without overwriting another run, and permanently delete only after explicit confirmation and safety checks.

**Architecture:** Keep the original run data and manifest byte-identical within a same-filesystem `.trash/<trash_id>/` transaction until a restore or permanent delete. A journal and short atomic moves make interrupted operations recoverable; a shared lock plus per-run read leases prevent trashing a live writer/reader. All catalog/source selection checks exclude trashed items and verify dependencies.

**Tech Stack:** Python stdlib `pathlib`, `os.replace`, JSON, existing `RootLayout`/`RunCatalog`/`FileLock`, PySide6, pytest, Windows/SMB acceptance by user.

**Spec:** `docs/superpowers/specs/2026-10-12-lum-user-experience-data-governance-reporting-design.md`, section 4.2. **Prerequisite:** `docs/superpowers/plans/2026-11-02-lum-b1-safe-stop-resume.md` Task 1 (owner-safe FileLock) and B1 run-state/catalog conventions.

## Global Constraints

- Base: the accepted B1 source branch, not a stale v0.1.28 copy. Preserve existing data, EPYS parameters, source manifests, versioned normalization and date/filter UI.
- Ordinary delete is **never** an unlink/rmtree: it is a recoverable move into `.trash/` under the same `RootLayout.root` filesystem. Permanent deletion is a separate, two-step confirmed operation.
- Do not trash `running`, locked, or currently used data. Do not move or delete physical files referenced by any other active or retained run.
- Do not follow symlinks or trust absolute, `..`, or outside-root manifest paths. A manifest can contain paths that came from a remote machine and must be validated against the selected run's own data directory before mutation.
- Trash is a shared project feature, not a local recycle bin. Transactions are journaled and idempotently recovered after interrupted SMB moves; status must not falsely claim success.
- Resolve deleted dependencies as unavailable in reports without deleting report templates. Recovered sources may be used again. Old cached selectors must be invalidated.
- Never infer deletion eligibility merely from existing cached `RunInfo` objects. Fail closed on unknown owner, permission/access failure, invalid manifest, ambiguous shared reference, or journal state.
- Windows UI is Turkish. Avoid full manifest scans during app startup: inventory/Trash view are loaded on demand, reuse the v0.1.28 cache where safe, and bypass it for destructive prechecks.
- Work in an isolated versioned copy; test only against disposable roots. No destructive tests on the production share.

## Review Focus

1. Run A and Run B point at the same Parquet file: neither Trash nor purge can remove B's data (Task 1).
2. User attempts to trash a running run or one being read/exported on another machine: operation is rejected, not deferred into an unsafe move (Task 2).
3. Crash after data-directory move but before manifest move or after one journal transition: recovery yields a single consistent active/trash state, with no orphaned manifest exposed to queries (Task 3).
4. Restore when original directory/manifest was recreated: no overwrite, no partial restore and no silent name change (Task 4).
5. Network permission error mid-transaction or symlink/`../` manifest path: fail closed with preserved bytes and a user-actionable journal state (Tasks 1,3,4).

---

## File Map

- Modify `src/lum_app/paths.py`: `.trash` and lease directory helpers; creation only when needed.
- Create `src/lum_app/storage/trash_inventory.py`: run-owned file inventory, path validation and sharing detection.
- Create `src/lum_app/storage/run_use.py`: cross-process per-run active read leases coordinated with lock guard.
- Create `src/lum_app/storage/trash.py`: journaled state machine, restore, purge and startup recovery on demand.
- Modify `src/lum_app/storage/catalog.py`: exclusion/invalidation and run identity to inventory interfaces.
- Modify `src/lum_app/desktop/screens/base.py` and source-specific ExplorerPage subclasses: acquire per-run leases for query/export/filter suggestions, release in `finally`.
- Add `src/lum_app/desktop/screens/trash.py` and update `src/lum_app/desktop/main_window.py`, `data_management.py`.
- Add test modules and Windows acceptance docs.

### Task 1: Inventory ownership and validate every path before moving

**Files:**
- Create: `src/lum_app/storage/trash_inventory.py`, `tests/test_trash_inventory.py`
- Modify: `src/lum_app/paths.py`, `src/lum_app/storage/catalog.py`

**Interfaces:**
- `RootLayout.trash -> Path`, `RootLayout.run_leases -> Path` (shared root, not local cache).
- `@dataclass(frozen=True) class RunDeletionInventory`: `run_id`, `group`, `period`, `run_dir: Path`, `manifest_path: Path`, `file_count: int`, `total_bytes: int`, `shared_references: tuple[str,...]`, `dependent_run_ids: tuple[str,...]`.
- `build_deletion_inventory(layout: RootLayout, run_id: str) -> RunDeletionInventory`: read selected manifest using `RunCatalog.get`, validate the run ID is an existing path-safe manifest name, verify all referenced Parquet paths resolve inside **its own** `run_data_dir`, search other live and trashed retained manifests for references under this run's directory, and fail closed on traversal/symlink/unknown paths. Windows symlink tests skip **only** WinError 1314 when the OS forbids link creation; do not mask other failures.

- [ ] **Step 1: Write failing tests.** `test_inventory_counts_owned_files_and_bytes`; `test_absolute_or_parent_path_rejected`; `test_symlink_or_junction_outside_root_rejected`; `test_other_run_referencing_same_file_blocks_trash`; `test_unknown_run_or_malformed_manifest_rejected`.
- [ ] **Step 2: Run red.** `python -m pytest tests/test_trash_inventory.py -q` -> FAIL due to unavailable inventory API.
- [ ] **Step 3: Implement manifest/reference validation and metadata-only inventory.** Treat size/stat failures as explicit unsafe-to-delete errors, not empty sizes. Do not scan Parquet contents. Use canonical path validation and do not follow source symlinks on deletion.
- [ ] **Step 4: Verify green.** `python -m pytest tests/test_trash_inventory.py tests/test_run_store_catalog.py -q` -> PASS.
- [ ] **Step 5: Commit.** `git add src/lum_app/paths.py src/lum_app/storage/catalog.py src/lum_app/storage/trash_inventory.py tests/test_trash_inventory.py && git commit -m "feat: inventory run-owned files before trash"`.

### Task 2: Cross-machine read leases and active-writer exclusion

**Files:**
- Create: `src/lum_app/storage/run_use.py`, `tests/test_run_use.py`
- Modify: `src/lum_app/desktop/screens/base.py`, `monthly_summary.py`, `approved_meter.py`, `merged.py`, `hourly_detail.py`, `errors.py`, and relevant diagnostic/export read paths.
- Test: `tests/test_explorer_read_lease_qt.py`

**Interfaces:**
- `run_read_lease(layout: RootLayout, run_ids: tuple[str,...]) -> AbstractContextManager[None]`: under the stable OS guard, verify not trashing/trashed; write unique, ownership-tagged lease markers, keep until query/Excel export/metadata access ends, remove only own markers in `finally`.
- `has_live_read_leases(layout: RootLayout, run_id: str) -> bool`: lock-protected fail-closed check, including remote/unknown leases. A confirmed-dead local PID can be reclaimed under the guard.
- `ExplorerPage.source_run_ids() -> tuple[str,...]`: overridable selector using the existing exact Run IDs, never a guessed dataset name; wrapping async worker body keeps the lease alive through DuckDB execution, not just initial SQL creation.

- [ ] **Step 1: Write failing tests.** `test_active_read_lease_blocks_delete`; `test_query_export_and_suggestions_hold_lease_through_completion`; `test_reader_started_after_tombstone_fails`; `test_remote_or_malformed_lease_fails_closed`; `test_reader_crash_local_dead_lease_recoverable`.
- [ ] **Step 2: Run red.** `QT_QPA_PLATFORM=offscreen python -m pytest tests/test_run_use.py tests/test_explorer_read_lease_qt.py -q` -> FAIL.
- [ ] **Step 3: Implement lease acquisition/release and integrate every file reader.** The same OS guard synchronizes lease admission with the Trash tombstone; no reader may join after Trash preparation. Include 3rd-screen multi-run joins, error page, filtered exports, report diagnostics; add tests for lazy source-changed behavior and lease cleanup on exception.
- [ ] **Step 4: Verify green.** `QT_QPA_PLATFORM=offscreen python -m pytest tests/test_run_use.py tests/test_explorer_read_lease_qt.py tests/test_desktop_state.py tests/test_query_export.py -q` -> PASS.
- [ ] **Step 5: Commit.** `git add src/lum_app/storage/run_use.py src/lum_app/desktop/screens tests/test_run_use.py tests/test_explorer_read_lease_qt.py && git commit -m "feat: protect live run readers from trash operations"`.

### Task 3: Journaled move to Trash and interrupted-operation recovery

**Files:**
- Create: `src/lum_app/storage/trash.py`, `tests/test_trash_transactions.py`
- Modify: `src/lum_app/storage/catalog.py`, `src/lum_app/paths.py`

**Interfaces:**
- `TrashService(layout: RootLayout)` with `move_to_trash(run_id: str) -> dict[str, Any]`, `recover_incomplete() -> list[dict[str, Any]]`, `list_items() -> list[dict[str, Any]]` (include only transaction directories with validated journals, never `_tombstones` or `audit`).
- Unique `.trash/<trash_id>/journal.json` includes schema revision, initial run ID/group/period/status, original manifest/data paths, owner/host/time and current transaction state.
- Under shared deletion guard, acquire the existing group/period FileLock and check no reader lease or another retained manifest reference; write durable `preparing` journal, create an atomic `.trash/_tombstones/<run_id>.json` marker to block new reads **without editing the source manifest**, rename run data dir to trash, then rename the original manifest byte-for-byte into trash, and atomically mark journal `trashed`. Remove the tombstone only after the manifest is no longer visible in normal catalog. Deleting/reading cached snapshot state without revalidating is prohibited.
- `recover_incomplete()` handles `preparing`, `tombstoned`, `data_moved`, `manifest_moved`, `restoring`, `purging` idempotently. Interrupted initial move completes to Trash if safe, otherwise reverses to original paths without overwrite; an unrecoverable conflict stays explicitly blocked for operator intervention.

- [ ] **Step 1: Write failing tests.** `test_trash_hides_manifest_and_keeps_parquet_byte_identical`; `test_crash_after_tombstone_recoverable`; `test_crash_after_data_moved_recovers_to_trashed`; `test_collision_recovery_never_overwrites`; `test_two_concurrent_delete_attempts_one_wins`; `test_external_client_cache_invalidated_by_trash_epoch`; `test_permission_error_preserves_journal_and_active_data`.
- [ ] **Step 2: Run red.** `python -m pytest tests/test_trash_transactions.py -q` -> FAIL.
- [ ] **Step 3: Implement prepare/move/finalize state machine and recovery.** Each state transition is atomically journaled before the next irreversible rename; use the tombstone marker as the reader-admission gate and data moves as idempotent operations. Do not rewrite the original manifest contents. Increment a shared small catalog epoch marker on successful Trash/Restore, and ensure other-process cached selectors check that epoch before returning stale entries. Ensure `RunCatalog.list_runs/periods/completed_source_ids` no longer include trashed runs, including v0.1.28 cache invalidation across machines.
- [ ] **Step 4: Verify green.** `python -m pytest tests/test_trash_transactions.py tests/test_trash_inventory.py tests/test_run_store_catalog.py tests/test_catalog_snapshot_cache.py -q` -> PASS.
- [ ] **Step 5: Commit.** `git add src/lum_app/storage/trash.py src/lum_app/storage/catalog.py src/lum_app/paths.py tests/test_trash_transactions.py && git commit -m "feat: move runs to recoverable journaled trash"`.

### Task 4: Restore without collisions, permanently delete only with confirmation

**Files:**
- Modify: `src/lum_app/storage/trash.py`
- Create: `tests/test_trash_restore_purge.py`

**Interfaces:**
- `TrashService.restore(trash_id: str) -> dict[str, Any]`: lock and verify `trashed`, destination manifest and data dir both absent, move data first, manifest last, update journal to `restored`; preserve original run ID and manifest bytes/status; never leave a stale tombstone after successful publication. Reject any collision, live active lease, malformed journal or source-path mismatch.
- `TrashService.permanently_delete(trash_id: str, *, confirmed_run_id: str) -> None`: reject unless exact original run ID confirmation matches, transaction is `trashed`, no dependent retained run or active lease exists; write `purging` journal, delete only the validated private trash tree, retain a minimal immutable audit receipt in `.trash/audit/`.

- [ ] **Step 1: Write failing tests.** `test_restore_recovers_original_manifest_and_rows`; `test_restore_collision_preserves_both_locations`; `test_restore_after_partial_network_failure_recovers`; `test_purge_requires_exact_run_id_and_blocks_active_leases`; `test_purge_preserves_shared_references_and_writes_audit`; `test_purge_never_traverses_symlink`.
- [ ] **Step 2: Run red.** `python -m pytest tests/test_trash_restore_purge.py -q` -> FAIL.
- [ ] **Step 3: Implement safe restore/purge with operator-auditable states.** Use `os.replace` within the same filesystem, disallow overwrite and remove only verified trash-owned files after explicit confirmation. Recheck dependencies at action time, not just at initial inventory.
- [ ] **Step 4: Verify green.** `python -m pytest tests/test_trash_restore_purge.py tests/test_trash_transactions.py tests/test_run_use.py -q` -> PASS.
- [ ] **Step 5: Commit.** `git add src/lum_app/storage/trash.py tests/test_trash_restore_purge.py && git commit -m "feat: restore trashed runs and confirm permanent purge"`.

### Task 5: Data Management and Trash UI

**Files:**
- Create: `src/lum_app/desktop/screens/trash.py`, `tests/test_trash_screen_qt.py`
- Modify: `src/lum_app/desktop/main_window.py`, `src/lum_app/desktop/screens/data_management.py`, `README.md`

**Interfaces:**
- `TrashPage(QWidget)` shows deletion time, period, original run label/ID, group, bytes, transaction status; has restore and separately confirmed permanent-delete actions.
- `DataManagementPage` adds a selected-run delete action with metadata preview (group/period/run/file count/size and dependent run IDs); no action is enabled for a running or locked run. It never calls `shutil.rmtree` itself; all work goes through `TrashService` in a worker.
- `MainWindow._PAGE_CLASSES` and navigation include Trash lazily, preserving v0.1.28 startup behavior; `data_changed` refreshes only visited pages.

- [ ] **Step 1: Write failing Qt tests.** `test_delete_preview_shows_run_and_size`; `test_delete_requires_confirmation_and_calls_trash_service_once`; `test_trash_hidden_from_normal_selectors`; `test_restore_refreshes_original_data_views`; `test_permanent_delete_is_separately_confirmed`; `test_trash_page_constructed_lazily`.
- [ ] **Step 2: Run red.** `QT_QPA_PLATFORM=offscreen python -m pytest tests/test_trash_screen_qt.py -q` -> FAIL.
- [ ] **Step 3: Implement UI with existing FunctionWorker and catalog signals.** A failed or interrupted move leaves a visible blocked journal and actionable error, never a success toast. Use the familiar Turkish period/run labels, but preserve technical ID on copy/detail.
- [ ] **Step 4: Verify green.** `QT_QPA_PLATFORM=offscreen python -m pytest tests/test_trash_screen_qt.py tests/test_desktop_state.py tests/test_lazy_page_source.py tests/test_period_display.py -q` -> PASS.
- [ ] **Step 5: Commit.** `git add src/lum_app/desktop/screens/trash.py src/lum_app/desktop/screens/data_management.py src/lum_app/desktop/main_window.py tests/test_trash_screen_qt.py README.md && git commit -m "feat: expose recoverable run trash in desktop"`.

### Task 6: Full regression and Windows/SMB acceptance/rollback guide

**Files:**
- Create: `docs/package-b2-trash-windows.md`
- Modify: `CHANGELOG.md`, `src/lum_app/__init__.py`, `pyproject.toml`, `README.md`
- Test: all B2 tests and existing catalog/ETL/UI suite.

**Interfaces:**
- Version bump is applied to the next released source ZIP only; B2 must not silently delete B1 data. Operator acceptance uses disposable local and SMB roots with two independent app processes.

- [ ] **Step 1: Run full local suite.** `QT_QPA_PLATFORM=offscreen python -m pytest -q` -> PASS (missing GUI/Parquet dependencies must be reported as unavailable, not PASS).
- [ ] **Step 2: Write Windows acceptance procedure.** In a disposable share: create two runs and a shared reference, attempt running-run delete (reject), read-while-delete (reject), delete a completed unshared run, confirm normal UI hides it, restore with byte comparison, create collision and confirm rejection, interrupt midway and run journal recovery, test exact-ID permanent purge on a copied test item only.
- [ ] **Step 3: Document operational rollback and version mixing.** Back up shared root before rollout; stop all old writers; never manually move `.trash` or `.guard` files; no production purge before the two-host SMB acceptance; record actor/host/time without recording credentials.
- [ ] **Step 4: Commit.** `git add docs/package-b2-trash-windows.md README.md CHANGELOG.md src/lum_app/__init__.py pyproject.toml && git commit -m "docs: validate and deploy recoverable trash safely"`.

## Handoff

B2 is independently reviewable after B1 deployment; its cross-process guard and leases cannot be bypassed for speed. Keep the B1 release package available as rollback. A normal user delete must always be reversible; permanent delete stays behind exact-run confirmation and explicit danger messaging. The approved design permits planning; this written implementation plan still requires user review before implementation.
