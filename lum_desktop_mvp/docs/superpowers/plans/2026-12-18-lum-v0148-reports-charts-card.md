# LÜM v0.1.48 — Saved Reports, Charts, Meter Card (BI Faz 3) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the BI loop on the v0.1.47 workspace: saved reports (personal + shared), line/bar charts, the dated meter card (Ekran 2/4/5/6 broken by Ekran 1's per-period reading company / retail / facility group …), value pickers in filters, sortable result grid, and a diagnose that tells "no data this period" from "column missing".

**Architecture:** Saved reports reuse the v0.1.42 template-store rules (personal = local cache, shared = common root, owner-only overwrite/delete) through one generic JSON store; the payload is `ReportSpec.to_dict()` + chart settings. The meter card is a planner feature: when a value table cannot resolve a common dimension/filter itself but has `meter_id` (or `eic`) and `period_month`, its source rows are LEFT JOINed (before aggregation) to a one-row-per-(meter, period) card subquery built from the card tables; a duplicate check query reports meters with several values. Charts are QtCharts views of the materialized result.

**Tech Stack:** as v0.1.47 + `PySide6.QtCharts`.

**Spec:** `docs/superpowers/specs/2026-12-15-lum-bi-workspace-design.md` §7.1 (sayaç kartı), §7.3 (grafik, kayıtlı raporlar), §8 Faz 3 · previous plan `2026-12-18-lum-v0147-analysis-workspace.md`.

## Global Constraints

- All v0.1.47 Global Constraints hold (no EPYS, config.example only, shared root read-only for queries, Turkish UI, workers + QueryCancel + `isValid` guards).
- Report files never contain data, only the definition. Shared reports: `<root>/shared/reports/*.json`; personal: `<local_cache>/reports/*.json`. Saving shared never creates a missing common root. Only the owner overwrites/deletes a shared report.
- Meter card: one value per (meter, period); duplicates → first value + warning with the meter count, never row multiplication (spec §7.1). Retail company in hourly analysis by validity range stays out (Faz 4).
- Page buttons become: **Yeni**, **Raporlar ▾** (Aç…, Kaydet, Farklı kaydet…, Sil), **Dışa aktar ▾** (+ *Grafiği PNG kaydet*), Çalıştır/İptal (heavy only).

## Review Focus

1. **Shared report saved by someone else with the same name** → clear Turkish refusal, nothing overwritten (pinned in T1).
2. **Report opened whose fields no longer exist** (column renamed/removed, common field deleted) → report opens, the missing chips are dropped with a warning listing them; never a crash (pinned in T1/T5).
3. **Meter card duplicates** (a meter with two reading companies in one period) → first value, warning "N sayaçta dönem içinde birden fazla değer", totals not multiplied (pinned in T2).
4. **Chart of a result with thousands of x values or no numeric value column** → chart shows first 500 x values with a note / says "Grafik için sayısal değer yok"; never freezes (pinned in T3).
5. **Value picker on a 66 M-row hourly table** → runs in background, cancellable, limited to 500 values (pinned in T4).

---

### Task 1: Report store

**Files:** Create `src/lum_app/analysis/workspace/saved.py`; Modify `src/lum_app/analysis/templates.py` (extract the generic store, keep `AnalysisTemplateStore` behaviour and tests); Test `tests/test_workspace_saved.py`

**Interfaces:**
- Produces: `ReportInfo(name, shared, owner, saved_at)`; `ReportStore(cache_dir, layout, *, user=None)` with `list() -> list[ReportInfo]`, `save(name, spec: ReportSpec, chart: dict, *, shared: bool)`, `load(name, *, shared) -> tuple[ReportSpec, dict]`, `delete(name, *, shared)`; errors `TemplateError` (same Turkish texts, "analiz" → "rapor").
- Produces: `prune_spec(spec, catalog: FieldCatalog, common_fields) -> tuple[ReportSpec, list[str]]` — drops chips whose field no longer exists; messages `"'<key>' artık yok; rafdan çıkarıldı"`.
- [ ] Failing tests: `test_save_list_load_personal_and_shared`, `test_shared_report_of_other_owner_refused` **[RF-1]**, `test_shared_needs_reachable_root`, `test_load_unknown_schema_ignored`, `test_prune_spec_drops_missing_fields` **[RF-2]**, existing `tests/test_analysis_templates*.py` stay green.
- [ ] RED → implement → GREEN → commit `v0.1.48 T1: report store`.

### Task 2: Meter card in the planner

**Files:** Modify `src/lum_app/storage/common_fields.py` (`meter_cards` list in the document, default `[['monthly_summary','consumption'], ['monthly_summary','production']]`, `set_meter_cards(tables, *, expected_revision)`), `src/lum_app/analysis/workspace/planner.py`, `src/lum_app/analysis/workspace/runner.py` (run `plan.checks`); Test `tests/test_workspace_card.py`, `tests/test_common_fields.py`

**Interfaces:**
- `Plan.checks: tuple[tuple[str, str], ...]` — (warning template with `{n}`, SQL returning one integer); runner runs each inside the lease and appends the warning when n > 0.
- Planner rule: for table T and common field F (dim or filter) where T has no complete binding of F: if F is bound in a card table C, and both T and C bind `period_month` and a shared key K ∈ (`meter_id`, `eic`) in that order, T's source becomes `src LEFT JOIN card ON key_T = key_C AND period_T = period_C` and F resolves to `card.f_<F>`. Card subquery: `SELECT key, period, first(F expr) … FROM C GROUP BY key, period` (cards in priority order, coalesced). Warning text on the chip line: `"<T> '<F>' sayaç kartından (<C>)"`. Check SQL: count of (key, period) with `count(DISTINCT F) > 1` → `"Sayaç kartı: {n} sayaçta dönem içinde birden fazla '<F>' değeri; ilki alındı"`.
- Tables that are themselves card tables never use the card.
- [ ] Failing tests (fixture: Ekran 1 consumption as card with reading company 10/20, approved meter without company, hourly consumption with eic only): `test_card_gives_reading_company_to_approved_meter`, `test_card_by_eic_for_hourly`, `test_card_period_matters` (meter changes company between 2026-10 and 2026-11), `test_card_duplicate_first_value_and_warning` **[RF-3]**, `test_card_used_for_filter`, `test_no_card_when_table_binds_field_itself`, `test_meter_cards_setting_round_trip`.
- [ ] RED → implement → GREEN → commit `v0.1.48 T2: meter card`.

### Task 3: Chart

**Files:** Create `src/lum_app/desktop/workspace_chart.py`; Test `tests/test_workspace_chart_qt.py`

**Interfaces:** `ChartView(QWidget)` with `show_result(columns, rows, *, kind: str, dims: int)` (`kind` `'line'|'bar'`), `message` (str shown instead of a chart), `series_names() -> list[str]`, `save_png(path)`. X axis = first row dim (category); series = every numeric non-dim column (max 12, note when more); rows capped at 500 with note `"Grafikte ilk 500 değer gösteriliyor"`; no numeric column → `"Grafik için sayısal değer yok"` **[RF-4]**.
- [ ] Failing tests: `test_bar_series_from_values`, `test_line_kind`, `test_caps_and_no_numeric_message`, `test_save_png`.
- [ ] RED → implement → GREEN → commit `v0.1.48 T3: chart view`.

### Task 4: Workspace page additions

**Files:** Modify `src/lum_app/desktop/screens/workspace.py`, `src/lum_app/desktop/workspace_widgets.py`, `src/lum_app/desktop/screens/data_model.py` (Sayaç kartı… dialog on ★ Ortak alanlar: ordered table list), `src/lum_app/analysis/workspace/planner.py` (`distinct_values_sql(ref, spec, catalog, run_catalog, engine, config, snapshot, common_fields, limit=500) -> tuple[str, tuple[str,...]]`); Test `tests/test_workspace_page_qt.py`, `tests/test_data_model_page_qt.py`

**Interfaces:** page gains `save_report(name, *, shared)`, `open_report(name, *, shared)`, `delete_report(name, *, shared)`, `report_name`, `view` (`'table'|'chart'`), `set_chart_kind(kind)`, `sort_by(column, descending)`, `fetch_values(ref) ` → fills the filter dialog list; Tablo/Grafik tabs under the shelves.
- [ ] Failing tests: `test_save_and_open_report_round_trip`, `test_open_report_with_missing_field_warns` **[RF-2]**, `test_chart_tab_shows_series`, `test_sort_by_header`, `test_value_picker_lists_values` and `test_value_picker_cancel` **[RF-5]**, `test_meter_card_dialog_saves_order` (data model page).
- [ ] RED → implement → GREEN (full suite) → commit `v0.1.48 T4: reports, chart tab, sort, value picker, card setting`.

### Task 5: Diagnose, docs, version

**Files:** Modify `scripts/diagnose_analysis.py` (a table with no run in the period prints `"<tablo>: bu dönemde veri yok"` once instead of "bağlı, sütun yok" per field; new section *Sayaç kartı*: card tables, properties, duplicate counts for the period; *Kayıtlı raporlar*: personal/shared counts), `tests/test_diagnose_analysis.py`, `CHANGELOG.md`, `README.md`, `GUNCELLEME_v0.1.48.md`, version 0.1.48.
- [ ] Failing tests: `test_no_data_period_reported_once`, `test_card_section`.
- [ ] RED → implement → GREEN → full suite → commit `v0.1.48 T5: diagnose, docs, version`.

## Final checks

- No EPYS imports in new code; clean checkout of `origin/main` + ZIP: full suite green.
- Final whole-branch self-review (stated to the user).

## Not in v0.1.48

- Value labels (code → description tables, spec §11) — needs the code lists from the user.
- Retail company per hour by Ekran 2 validity range, data-prep mode, chunked hourly runs + Safe Stop → v0.1.49.
