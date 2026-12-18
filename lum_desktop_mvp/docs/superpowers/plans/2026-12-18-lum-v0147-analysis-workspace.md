# LÜM v0.1.47 — Analysis Workspace (BI Faz 2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the 5-tab analysis screen and presets with a BI-style workspace: field list (★ common fields + tables), shelves (Satırlar / Sütunlar / Değerler / Filtre), automatic drill-across over common fields, calculated fields, pivot, table view, export.

**Architecture:** A pure-Python report model (`ReportSpec`) is compiled by a planner into one DuckDB SQL: each table is filtered and aggregated in its own subquery at the requested dimension grain (keys via the v0.1.46 bindings + `key_sql` rules), then the per-table results are FULL OUTER JOINed on the dimension keys — rows cannot multiply. The SQL is materialized to local Parquet with the existing `materialize` (cancellable), and the Qt page shows it paged. The UI only edits a `ReportSpec`; everything testable lives below the UI.

**Tech Stack:** Python 3.14, PySide6, DuckDB 1.5, pyarrow; existing `build_source`, `resolve_run_ids`, `run_read_lease`, `key_sql`, `compile_formula`, `materialize`, `export_result`, `publish_result`, `QueryCancel`.

**Spec:** `docs/superpowers/specs/2026-12-15-lum-bi-workspace-design.md` §7.3, §7.5, §8 Faz 2 · domain rules: `docs/lum-veri-bilgisi.md`.

## Global Constraints

- No EPYS requests anywhere in code, tests or scripts; analysis reads only shared/local Parquet.
- Only `config.example.toml` may be edited for new settings; user's `config.toml` is never touched.
- Shared root is read-only for analysis queries (reads inside `run_read_lease`); results go to the local cache (`materialize`), publish only through the existing `publish_result`.
- UI text Turkish; code identifiers English. Formula syntax: Turkish Excel (`;` separators, v0.1.42 function names).
- UI never blocks: every query runs in `FunctionWorker` with a `QueryCancel`; late results after page deletion are ignored (`shiboken6.isValid` guard, context-object `QTimer.singleShot`), as in v0.1.46.
- Only explicitly bound common fields join tables (spec §3); same display name never joins.
- Units: Ekran 1/4 kWh, Ekran 2/5/6 MWh — mixing in one report warns; conversion is explicit per value.
- Buttons on the page: **Yeni**, **Dışa aktar ▾** (CSV, Excel, Parquet, Ortak klasöre yayınla) and, when auto-run is off, **Çalıştır** / **İptal**. *Raporlar* and *Kaydet* arrive in v0.1.48 (not shown disabled).
- Grid combos in the new page ignore the mouse wheel (`_GridComboBox` pattern from v0.1.46.post2).
- Each release ships a read-only diagnose script; full suite green on a clean checkout of `origin/main` + ZIP.

## Review Focus

1. **Bound column missing in a period's data** (bindings saved, column absent in an older run): the table's values show empty with a chip warning, the rest of the report still runs — never a crash, never a silent wrong join.
2. **Composite key with one NULL part** (VKN present, Grup No NULL): that row has no `facility_group` key and falls into the "(boş)" group of its own table, never matches another table's NULL.
3. **Pivot with many distinct column values** (Sütunlar = Sayaç): capped at 200 pivot columns with a visible warning instead of a 90k-column query.
4. **Filter on a table-own field while values come from two tables**: filter applies only to its table's measures; the chip says "yalnız: <tablo>"; the other table's numbers are unchanged.
5. **Hourly tables (66 M rows)**: auto-run is off, Çalıştır/İptal work, cancelling leaves no temp file and a later run works.

Each line has a pinned test in the task that owns it (marked **[RF-n]**).

---

### Task 1: Field catalog

**Files:**
- Create: `src/lum_app/analysis/workspace/__init__.py`, `src/lum_app/analysis/workspace/fields.py`
- Move: `TableRef` + `TABLES` from `desktop/screens/data_model.py` to `src/lum_app/analysis/workspace/tables.py` (data_model imports it from there)
- Test: `tests/test_workspace_fields.py`

**Interfaces:**
- Produces:
  - `TableRef(group, dataset, label)` (unchanged), `TABLES`, `table_by_key(group, dataset) -> TableRef`
  - `@dataclass(frozen=True) Field(table: tuple[str,str] | None, key: str, label: str, role: str, data_type: str, unit: str, aggregation: str, semantic: str, hidden: bool)` — `table=None` and `key=<field key>` for a common field; for a table field `key` is the raw column.
  - `FieldCatalog.build(snapshot, common_fields: dict[str, CommonField], columns: dict[tuple[str,str], dict[str,str]]) -> FieldCatalog`
  - `FieldCatalog.common() -> list[Field]`, `.table_fields(group, dataset, *, include_hidden=False) -> list[Field]`, `.find(table, key) -> Field`, `.bound_tables(field_key) -> list[tuple[str,str]]`, `.label_column(table, field_key) -> str | None`
  - `load_columns(catalog: RunCatalog, periods: Sequence[str]) -> dict[(group,dataset), dict[name,type]]` (from manifests, `fields_from_manifests`)

- [ ] **Step 1: Write failing tests** `test_table_field_uses_dictionary_label_role_unit`, `test_technical_and_label_columns_hidden_by_default` (role `technical` and `_lum_*` hidden; `label_for` columns hidden from the table list because they appear through the common field), `test_common_field_lists_bound_tables_only` (`period_month` bound in 2 of 3 fixture tables → 2), `test_undefined_column_defaults` (no dictionary entry: numeric → role `measure`, agg `sum`; other → `dimension`; label = raw name — spec §10 role defaults), `test_label_column_lookup` (`meterReadingCompany` is label for `reading_company`).
- [ ] **Step 2: Run** `pytest tests/test_workspace_fields.py -q` — Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `fields.py` and `tables.py`; switch `data_model.py` import. Proposals (`proposal_for`) are NOT used as definitions — only saved entries; undefined columns use the §10 defaults.
- [ ] **Step 4: Run** `pytest tests/test_workspace_fields.py tests/test_data_model_page_qt.py -q` — Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "v0.1.47 T1: field catalog for the analysis workspace"`

### Task 2: Report model

**Files:**
- Create: `src/lum_app/analysis/workspace/report.py`
- Test: `tests/test_workspace_report.py`

**Interfaces:**
- Produces (all frozen dataclasses, `to_dict()` / `from_dict()` JSON round-trip for v0.1.48 saved reports, `schema = 1`):
  - `FieldRef(table: tuple[str,str] | None, key: str)` (`table=None` → common field)
  - `Dim(ref: FieldRef, grain: str = '')` — grain for time fields: `''`, `'hour'`, `'day'`, `'month'`, `'year'`
  - `Value(ref: FieldRef, aggregation: str, label: str = '', unit_to: str = '')` — aggregation from `AGGREGATIONS` minus `''`/`none`; `ref` must be a table field or a row-level calc
  - `Filter(ref: FieldRef, op: str, values: tuple[str, ...] = ())` — ops: `eq ne in not_in contains gt ge lt le between empty not_empty`
  - `ValueFilter(label: str, op: str, values: tuple = ())` — post-join filter on a value column (same ops minus `contains`, `in`, `not_in`)
  - `Calc(name: str, formula: str, level: str, table: tuple[str,str] | None)` — `level` `row` (needs `table`) or `summary`
  - `ReportSpec(periods: tuple[str,...], rows: tuple[Dim,...], columns: tuple[Dim,...], values: tuple[Value,...], filters: tuple[Filter,...], value_filters: tuple[ValueFilter,...], calcs: tuple[Calc,...])`
  - `ReportSpec.validate() -> list[str]` (Turkish messages; empty = ok): no periods; no values; same Dim twice; `columns` more than 1 dim; duplicate value labels; calc name clash.
  - `default_label(value, catalog) -> str` e.g. `"Σ Üretim (Ekran 1 · Aylık Üretim)"`; aggregation symbols Σ / Ø / min / maks / # / #≠.

- [ ] **Step 1: Failing tests** `test_round_trip_json`, `test_validate_messages` (each rule one assert with the exact Turkish text), `test_default_label`.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `v0.1.47 T2: report model`

### Task 3: Drill-across planner

**Files:**
- Create: `src/lum_app/analysis/workspace/planner.py`
- Test: `tests/test_workspace_planner.py` (real DuckDB on small Parquet fixtures written with `RunStore.commit_batch`, as in `test_match_check.py`)

**Interfaces:**
- Consumes: `FieldCatalog`, `ReportSpec`, `binding_columns`, `key_expression` (match_check), `key_sql`, `build_source`, `resolve_run_ids`, `compile_formula`.
- Produces:
  - `@dataclass Plan(sql: str, run_ids: tuple[str,...], columns: tuple[str,...], warnings: tuple[str,...], heavy: bool)`
  - `plan_report(spec, catalog: FieldCatalog, run_catalog, engine, config, snapshot, common_fields) -> Plan` — raises `PlanError(str)` only for `spec.validate()` failures; everything else becomes a warning.
- Rules (spec §7.3 drill-across, copy exact):
  1. Tables = tables of the values (row-level calcs count as their table).
  2. Per table, each Dim resolves to: common field → `key_expression(binding parts)`; own field of that table → raw column (time fields via `key_sql(rule=grain)`); otherwise the table **cannot** be broken by it → warning `"<tablo> '<alan>' ile kırılamaz; ortak alan değil"` and that dim is `NULL` in that table's subquery.
  3. Each table subquery: `SELECT <dim keys AS d0..dn>, <agg(value) AS v_i> FROM (<build_source over spec.periods>) WHERE <filters> GROUP BY ALL`.
  4. Filters: common-field filter → applied in every table where bound; own-field filter → only in its table, warning text `"yalnız: <tablo>"` is returned for the chip.
  5. Join: first table, then `FULL OUTER JOIN ... USING (d0..dn)`; NULL dim keys are coalesced to the literal `'(boş)'` **before** the join so NULL groups of different tables join to each other only through that literal — and composite keys with a NULL part are NULL (RF-2).
  6. Labels: for a common dim with a `label_for` column in a participating table, add `any_value(label)` per table and `coalesce` across tables as `"<Alan> adı"`.
  7. Grain: `period_month` key `YYYY-MM` → `year` = `left(key,4)`; `hour` key timestamp → `day`/`month`/`year` via `strftime`. Monthly table asked for `hour` → warning `"<tablo> saat düzeyine inemez"`, dim NULL.
  8. Units: values whose `unit` differ (kWh vs MWh) without `unit_to` → warning `"Birimler karışık: …"`; `unit_to` applies factor (Wh 1e-3 kWh, kWh 1e-3 MWh, MWh 1e-3 GWh; chainable).
  9. Summary calcs: compiled with `compile_formula` against `ColumnInfo(label, 'DOUBLE')` of the joined values, added in an outer SELECT; row calcs compiled against the table's raw columns where `[Görünen ad]` is first rewritten to `[raw]` (unique display names only; ambiguous → `FormulaError` text as warning, calc dropped).
  10. Value filters → outer `WHERE` on value columns.
  11. Pivot (`columns` dim): DuckDB `PIVOT … ON d_col USING first(v_i)`; distinct count checked first, > 200 → no pivot, warning `"Sütunlar 200'den fazla değer içeriyor; pivot yapılmadı"` (RF-3).
  12. `heavy = True` when any table group is in `HOURLY_GROUPS` or `approved_meter_hourly*` / `approved_meter_phase_hourly`.
  13. Bound column missing in the source columns → that table's values NULL + warning `"<tablo>: bağlı sütun bu dönemde yok: <col>"` (RF-1).
- [ ] **Step 1: Failing tests** (fixture: monthly production + consumption + approved_meter for 2026-11, overlapping and non-overlapping meters):
  `test_single_table_sum_by_common_dim`, `test_drill_across_two_tables_no_row_multiplication` (consumption has 3 rows per meter, approved 1 → totals equal per-table sums), `test_non_bound_dim_warns_and_leaves_nulls`, `test_own_field_filter_only_hits_its_table` **[RF-4]**, `test_common_filter_hits_all_tables`, `test_composite_key_null_part` **[RF-2]**, `test_label_column_added`, `test_year_grain_from_period`, `test_monthly_table_cannot_go_to_hour`, `test_unit_mix_warns_and_unit_to_converts`, `test_summary_calc_difference`, `test_row_calc_with_display_names`, `test_value_filter_only_left_rows` (LÜM'de olup onaylıda olmayan sayaçlar: `Σ Onaylı` `empty`), `test_pivot_and_pivot_cap` **[RF-3]**, `test_missing_bound_column_warns` **[RF-1]**, `test_heavy_flag`.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement** `plan_report`. Identifiers quoted with `quote_identifier`; user values only as SQL literals through one `_literal` helper (no string formatting of raw input).
- [ ] **Step 4: Run** `pytest tests/test_workspace_planner.py -q` — Expected: PASS.
- [ ] **Step 5: Commit** `v0.1.47 T3: drill-across planner`

### Task 4: Runner

**Files:**
- Create: `src/lum_app/analysis/workspace/runner.py`
- Test: `tests/test_workspace_runner.py`

**Interfaces:**
- Produces: `run_report(plan: Plan, engine, layout, cache_dir, cancel: QueryCancel) -> MaterializedResult` — inside `run_read_lease(layout, plan.run_ids)`, calls `materialize`. `export_report(engine, result_path, output, fmt)` for `csv`/`parquet` via `export_result`, `xlsx` via openpyxl when rows ≤ 1,048,575 else `ValueError('Excel 1.048.575 satırı aşamaz; CSV veya Parquet seçin')`. `publish_report(...)` delegates to `publish_result`.
- [ ] **Step 1: Failing tests** `test_run_materializes_and_counts`, `test_cancel_leaves_no_temp_file_and_rerun_works` **[RF-5]**, `test_export_formats`, `test_excel_row_limit_message`.
- [ ] **Step 2–4:** run FAIL → implement → PASS.
- [ ] **Step 5: Commit** `v0.1.47 T4: report runner and export`

### Task 5: Analysis page (UI)

**Files:**
- Create: `src/lum_app/desktop/screens/workspace.py` (`WorkspacePage`), `src/lum_app/desktop/workspace_widgets.py` (field tree, shelf, chip, calc dialog, filter dialog)
- Modify: `src/lum_app/desktop/main_window.py` (`'analysis_page': WorkspacePage`, nav label "7  Analiz")
- Delete: `desktop/screens/analysis.py`, `desktop/analysis_dialogs.py`, `analysis/presets.py`, `tests/test_analysis_page_qt.py` and preset tests (engine modules `pipeline`, `joins`, `spec`, `templates`, `formula`, `results`, `publish`, `sources` stay)
- Test: `tests/test_workspace_page_qt.py`

**Interfaces:**
- Consumes: Tasks 1–4.
- Produces (public, for tests): `WorkspacePage.spec` (current `ReportSpec`), `add_to_shelf(shelf: str, ref: FieldRef)`, `remove_chip(shelf, index)`, `set_aggregation(index, agg)`, `set_periods(periods)`, `add_calc(Calc)`, `add_filter(Filter)`, `run()`, `cancel()`, `new_report()`, `export(path, fmt)`, `busy`, `last_warnings`, `result_rows`, `auto_run` (bool).
- Layout per spec §7.3 sketch: left field tree (search box; ★ Ortak alanlar on top; tables with role icons; technical hidden, "Teknik alanları göster" checkbox), top bar (Dönem multi-select, Yeni, Dışa aktar ▾), four shelves with chips (drag from tree or double-click → Satırlar for dimensions/time, Değerler for measures; right-click: *Satırlara / Sütunlara / Değerlere / Filtreye ekle*, *Hesaplanan alan…*), warnings line under shelves, result grid (paged 500, sortable), status line with row count and seconds.
- Auto-run: 600 ms debounce after a spec change when `plan.heavy` is False; when heavy, show **Çalıştır** and a note "Saatlik tablo: çalıştırmak için Çalıştır'a basın". **İptal** visible while running.
- [ ] **Step 1: Failing Qt tests** (offscreen, fixture as Task 3): `test_double_click_measure_goes_to_values_and_runs`, `test_common_dim_drill_across_result_rows`, `test_warning_chip_for_unbindable_dim`, `test_heavy_tables_disable_auto_run` **[RF-5]**, `test_cancel_then_run_again`, `test_new_report_clears_shelves`, `test_export_csv`, `test_aggregation_combo_ignores_wheel`, `test_page_deleted_while_running_ignores_result`, `test_main_window_uses_workspace_page`.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement**; remove old screen files.
- [ ] **Step 4: Run** full suite `pytest -q` — Expected: PASS (removed tests gone, nothing else imports the deleted modules: `grep -rn "screens.analysis\|analysis_dialogs\|analysis.presets" src tests` → empty).
- [ ] **Step 5: Commit** `v0.1.47 T5: analysis workspace page replaces old analysis screen`

### Task 6: Match result survives closing the dialog (v0.1.46 follow-up)

**Files:** Modify `desktop/screens/data_model.py`; Test `tests/test_data_model_page_qt.py`

- [ ] **Step 1: Failing test** `test_match_result_kept_when_dialog_closed`: run match with no dialog open → `page.last_match_text` set and status line shows first result line; a "Son sonucu göster" button re-opens it.
- [ ] **Step 2–4:** FAIL → implement → PASS.
- [ ] **Step 5: Commit** `v0.1.47 T6: keep match result after dialog closes`

### Task 7: Diagnose, docs, version

**Files:**
- Create: `scripts/diagnose_analysis.py` (read-only), `GUNCELLEME_v0.1.47.md`
- Modify: `CHANGELOG.md`, `README.md`, `pyproject.toml`, `src/lum_app/__init__.py` (0.1.47)
- Test: `tests/test_diagnose_analysis.py`

**Interfaces:** `summarize(layout, config, period, *, run: bool) -> list[str]`; CLI `--config --period --run --output-dir`. Reports: fields per table (visible/hidden counts, undefined columns), common fields × tables matrix (bound / not bound / bound column missing in that period), the planner warnings and SQL size for three fixed sample reports (Sayaç okuyan kurum × Σ LÜM tüketim × Σ onaylı kayıplı çekiş; Dönem × #≠ Sayaç for Ekran 1 üretim; Tesis grubu × Σ üretim), and with `--run` their row counts and seconds (monthly tables only; hourly never run by the script). Writes only `lum_health_reports/lum_analysis_<stamp>.txt`.

- [ ] **Step 1: Failing test** `test_diagnose_analysis_readonly_and_reports_matrix` (shared root file listing unchanged; matrix line for `eic`; `--run` row counts present).
- [ ] **Step 2–4:** FAIL → implement → PASS.
- [ ] **Step 5:** Docs: GUNCELLEME with install (`Remove-Item` for the deleted files), a 1-page usage guide (alan listesi, raflar, ortak alan uyarıları, hesaplanan alan örneği `[Σ Üretim] - [Σ Onaylı]`, "LÜM'de olup onaylıda olmayan sayaçlar" örneği with value filter), what is not yet there (Raporlar/Kaydet, grafik, sayaç kartı → v0.1.48).
- [ ] **Step 6: Full suite** `pytest -q` — Expected: PASS. **Commit** `v0.1.47 T7: diagnose, docs, version`

## Final checks (after Task 7)

- `grep -rn "requests\.\|ApiClient" src/lum_app/analysis/workspace scripts/diagnose_analysis.py` — Expected: no matches (no EPYS).
- Clean checkout of `origin/main` + ZIP (with `Remove-Item` of deleted files): `pytest -q` — Expected: all pass.
- Final whole-branch review (fresh reviewer if available; else self-review, stated to the user).

## Deliberately not in v0.1.47 (rulings; cost if wrong)

- **Meter card** (dated meter properties borrowed from Ekran 1 into Ekran 2/4/5 by `meter_id` + period, spec §7.1) → v0.1.48. Until then, breaking Ekran 4/5 by reading company works only where that table has its own bound column. Cost: hourly tables without a bound reading-company column can't be split by it in v0.1.47.
- **Saved reports / Raporlar / Kaydet / Grafik** → v0.1.48 (spec §8 Faz 3).
- **Distinct-value pickers in filter dialog**: v0.1.47 takes typed values (comma-separated); value suggestions in v0.1.48. Cost: user types meter ids / names.
- **Old v0.1.43 saved analyses** are left on disk untouched; they become usable again in Faz 4 data-prep mode.
