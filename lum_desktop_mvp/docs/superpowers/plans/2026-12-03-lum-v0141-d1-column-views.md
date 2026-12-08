# v0.1.41 D1 — Column Views ("Sütunları Düzenle") Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax for tracking.

**Roadmap change (03.12, user decision):** D1 → D2 → D3 first; E1 is considered closed (v0.1.26 EIC fix confirmed by user); P4 two-PC acceptance moves to the very end, right before distributing the EXE.

**Goal:** On every data screen the user can hide/show and reorder columns, the table and the Excel export follow that layout, and the layout is remembered per screen + data type; named personal views can be saved and reapplied. Spec §6.1.

**Architecture:**
- `storage/column_views.py` (no Qt): `ColumnView(order, hidden)`; `apply(view, available)` → visible names in order (unknown names ignored; new columns appended visible, so a schema change never hides data silently). `ColumnViewStore`: versioned JSON in the local cache (`column_views.json`, atomic write): per scope `last` view + named views. Personal only (shared report templates belong to D2).
- `QueryEngine.select_sql/page(selected_columns=…)`: returned `ColumnInfo` tuple follows the **selected order** (bug fix: it followed source order → header/data mismatch on reorder).
- `ExcelExporter.export(selected_columns=…, raw_headers=…)`.
- `ExplorerPage`: `view_scope()` = page class + `dataset_combo` value; query/export pass visible columns; filters keep working on all columns; sorting by a header uses the visible column.
- `ColumnViewDialog`: checkbox list with dictionary labels (raw name tooltip), search, Up/Down/Top/Bottom, Show all, Reset, saved views (load/save/delete). Button "Sütunları Düzenle" in the action bar; the table header shows "N/M sütun".

**Constraints:** physical values unchanged (sort/filter on raw columns); no Parquet/manifest/shared-root writes; views are local per user.

## Tasks
- [x] RED/GREEN `column_views`: apply rules, store round-trip, corrupt file → defaults (never blocks viewing), atomic write, named views.
- [x] RED/GREEN engine: selected order kept in columns and rows; unknown column rejected; page() supports selection.
- [x] RED/GREEN export: selected order + labels; raw-header option.
- [x] RED/GREEN Qt: dialog behaviour; page query/export use the view; view remembered per scope across page instances; schema change appends new columns.
- [x] Version 0.1.41, CHANGELOG, GUNCELLEME_v0.1.41.md, full suite.
