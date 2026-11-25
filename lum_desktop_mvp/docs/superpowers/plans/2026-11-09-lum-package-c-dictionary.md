# Package C: Shared Column Dictionary Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Tasks use test-first checkboxes.

**Goal:** A shared, audited, conflict-safe column dictionary with friendly UI/Excel labels but unchanged source column identities.

**Architecture:** JSON snapshot with embedded revision history lives at `<common-root>/metadata/column_dictionary.json`, guarded by a permanent cross-machine OS lock file in `locks/`. All edits use compare-and-swap and atomic replacement; readers never write. Pure header and semantic helpers map raw schema to display-only labels. A dedicated lazy GUI page edits dictionary entries; Explorer and Excel consume snapshots without changing source SQL.

**Tech Stack:** Python 3.12+, PySide6, XlsxWriter, existing RootLayout, atomic_write_json and guard_file.

**Spec:** docs/superpowers/specs/2026-10-12-lum-user-experience-data-governance-reporting-design.md, section 5.

## Global Constraints

- Do not rewrite EPYS requests, Parquet schemas, historic manifests, technical run_id, sorting, filters or joins.
- All users may edit; stale writes fail closed; conflicts must be visible to the user.
- Undo appends a new audit event, not a history rewrite.
- Duplicate display names are visibly disambiguated, never inferred as SQL join keys.
- Only isolated local fixtures are used for automated testing. No production root operations.

## Review Focus

- Stale editor and cross-thread concurrent edits: one accepted, one conflict, data intact.
- JSON corruption: fail rather than reset history or overwrite.
- Reverting an older edit after the same column changed again: reject; do not silently discard newer edit.
- Multiple raw columns with the same display label: unique display captions, original filter keys.
- Export with unknown/bad dictionary: retain existing raw source names without corrupting workbook.

---

### Task 1: Atomic shared dictionary and audit

**Files:** create `src/lum_app/storage/column_dictionary.py`; tests `tests/test_column_dictionary_store.py`.

**Interfaces:** `ColumnDictionaryStore(layout).read() -> dict`; `.upsert(group,dataset,column,properties,*,expected_revision) -> dict`; `.delete(...,expected_revision) -> dict`; `.undo(change_revision,*,expected_revision) -> dict`; `ColumnDictionaryConflict`.

- [ ] Write tests covering revisioned updates, stale revision, concurrent writers, malformed JSON, audit identity, undo/reject after newer change.
- [ ] Run tests and see missing module failures (RED).
- [ ] Implement guarded CAS, validation, append-only audit and atomic write.
- [ ] Verify focused tests pass (GREEN).
- [ ] Commit.

### Task 2: Pure semantic conversion and visible labels

**Files:** create `src/lum_app/storage/column_presentation.py`; tests `tests/test_column_presentation.py`.

**Interfaces:** `column_headers(columns, snapshot, sources) -> dict[str,str]`; `normalize_canonical_value(value, canonical_field) -> tuple[str|None,str]`.

- [ ] RED tests: prefix-aware merged fields, duplicate labels, unknown fields, month conversion, no leading-zero loss for identifiers.
- [ ] Implement pure functions, no SQL join.
- [ ] GREEN tests, commit.

### Task 3: Excel header labeling

**Files:** modify `src/lum_app/storage/export.py`; test `tests/test_export_dictionary_headers.py`.

**Interfaces:** `ExcelExporter.export(..., header_labels: Mapping[str,str] | None = None)`; data stays original; header only.

- [ ] RED: read resulting XLSX and assert display headings and exact numeric raw cell values.
- [ ] Implement optional labels, preserve current signature and fallback.
- [ ] GREEN tests, commit.

### Task 4: Explorer header and filter presentation

**Files:** modify `src/lum_app/desktop/{table_model.py,filter_widget.py}` and `desktop/screens/{base,monthly_summary,approved_meter,hourly_detail,merged,errors}.py`; tests `tests/test_column_dictionary_qt.py`.

**Interfaces:** `PageTableModel.set_header_labels`; `FilterWidget.set_columns(columns, labels=None)`; `ExplorerPage.dictionary_sources()` and background-loaded dictionary snapshot.

- [ ] RED tests: label shown, raw `Qt.UserRole` and sort/filter identities unchanged, export labels.
- [ ] Implement presentation-only mapping with dictionary read in worker, no Parquet rewrite.
- [ ] GREEN Qt tests (or clearly skipped where PySide6 unavailable), commit.

### Task 5: Dictionary management screen and discovery

**Files:** create `desktop/screens/column_dictionary.py`, modify `desktop/main_window.py`; tests `tests/test_column_dictionary_page_qt.py`; docs and release metadata.

**Interfaces:** lazy 'Sutun Sozlugu' page; dataset/group/physical column selector; edit form; save, history, undo, delete override; background schema discovery from manifest with optional DuckDB fallback; conflict reload.

- [ ] RED Qt tests for displayed fields, conflict handling and source discovery.
- [ ] Implement worker-based catalog/schema loading; CAS save/revert; refresh other page labels on revisit.
- [ ] GREEN focused tests; verify whole test suite constraints, compileall, archive integrity.
- [ ] Commit and package release v0.1.32.
