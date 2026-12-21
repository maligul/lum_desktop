# LÜM v0.1.49 — Risk Analizi Faz 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A "8 Risk Analizi" screen that builds a meter-month feature table from the existing Parquet data, runs six explainable checks (K1 gece güneş, K2 akran sapması, K3 dönemsel sıçrama, K4 grup içi sapma, K7 kurum sayı sıçraması, K8 sıfır saat oranı), turns them into a 0–100 risk score with Turkish reasons, and exports sheets 1–4 of the requested Excel.

**Architecture:** Pure SQL on DuckDB, one period at a time, with results written to the local cache:
- `features` builds one row per (kind, meter, period) from Ekran 4 hourly (+ Ekran 1 monthly for power, Ekran 2 for region/city).
- `checks` turns feature rows into finding rows (kind, meter, period, check, score 0–1, triggered, reason).
- `scoring` aggregates findings to the facility list, the VKN-group summary and the company findings.
- The page drives these steps in a worker with progress, İptal (immediate) and Güvenli durdur (finish the current period, keep what is done).

Column names come from the column dictionary bindings (common fields). The measure and power columns, solar values, night hours, thresholds and weights come from a new optional `[risk]` config section.

**Tech Stack:** Python 3.14, DuckDB 1.5, PySide6 (+QtCharts), openpyxl. No scikit-learn yet (v0.1.50).

**Spec:** `docs/superpowers/specs/2026-12-21-lum-risk-analysis-design.md` (approved 21.12, §11 answers).

## Global Constraints

- No EPYS requests. Reads Parquet via `build_source` inside `run_read_lease`. Writes only the local cache `risk/<result_id>/`. Publishing goes through `publish_result` and only when asked.
- `[risk]` is optional. A user `config.toml` without it gets the defaults. Only `config.example.toml` documents it.
- Units:
  - Ekran 4 values are kWh.
  - Power columns are kW. Capacity factor = kWh / (kW × hours).
  - Ekran 2 is used only for region/city, never for amounts in Faz 1.
- Facility = meter: `eic` common field. A row without a valid EIC uses `meter_id` (production `uniqueId` tesisat no). The key column says which.
- Every finding row carries a Turkish `reason`. A check that cannot run for a meter (too few hours or peers) writes no finding. Its count goes to the run log.
- UI rules as v0.1.47/48: workers, QueryCancel, `isValid` guards, no blocking, Turkish text.

## Review Focus

1. **A meter with very few hours** (e.g. new in the month, 30 hours) must not get extreme z-scores. Below `min_hours` (500) it is skipped with a log count (T3).
2. **Peer group smaller than `min_peers`** must fall back kurum×kaynak×bölge → kurum×kaynak → kaynak, and the reason must say which group was used. It must never divide by MAD = 0 (T3).
3. **Previous value 0 or tiny** in K3 must not trigger "+∞%". The `jump_floor_kwh` base is required (T3).
4. **Güvenli durdur during period 3 of 6** must keep periods 1–2 (and 3 when it finishes), so the result opens as "kısmi" with the list of done periods (T5).
5. **Missing region/city** (meter not in Ekran 2 for that month) must use the group label "(bölge yok)". It must not drop the meter (T2).

---

### Task 1: Risk settings

**Files:** Modify `src/lum_app/config.py` (`RiskConfig` dataclass, `AppConfig.risk`, `load_config` reads `[risk]`, validation), `config.example.toml` (documented `[risk]`). Test `tests/test_risk_config.py`.

**Interfaces:**
- `RiskConfig` fields (defaults):

  | Field | Default |
  |---|---|
  | `solar_source_types` | `["Güneş"]` |
  | `night_hours` | `[22,23,0,1,2,3,4]` |
  | `min_hours` | `500` |
  | `min_peers` | `10` |
  | `min_group_meters` | `3` |
  | `peer_z` | `3.5` |
  | `group_z` | `3.0` |
  | `jump_up_ratio` | `3.0` (= +300 %) |
  | `jump_down_ratio` | `0.75` |
  | `jump_floor_kwh` | `1000.0` |
  | `count_jump_ratio` | `0.20` |
  | `count_jump_min` | `50` |
  | `night_min_hours` | `3` |
  | `night_min_share` | `0.01` |
  | `zero_ratio_min` | `0.5` |
  | `zero_ratio_percentile` | `0.95` |
  | `weights` | `{K1:3, K2:2, K3:2, K4:2, K7:1, K8:1}` |
  | `levels` | `[30, 60, 80]` |
  | `production_value` | `"supply"` |
  | `consumption_value` | `"withdrawal"` |
  | `installed_power` | `"installedPower"` |
  | `contract_power` | `"facilityContractPower"` |
  | `region_columns` | `["region", "city.value"]` |
- `validate_config` messages (Turkish):
  - hours must be 0–23;
  - ratios must be > 0;
  - `levels` must be increasing within 0–100;
  - weights must be ≥ 0 and keyed by known checks.
- [ ] Failing tests:
  - `test_defaults_without_section`
  - `test_reads_section`
  - `test_validation_messages`
  - `test_example_config_parses` (loads `config.example.toml`)
- [ ] RED → implement → GREEN → commit `v0.1.49 T1: risk settings`

### Task 2: Feature builder

**Files:** Create `src/lum_app/risk/__init__.py`, `src/lum_app/risk/features.py`. Test `tests/test_risk_features.py` (small Parquet runs via `RunStore`, as the planner tests).

**Interfaces:**
- `FEATURE_COLUMNS` (fixed schema):
  - Keys: `kind` (`'production'|'consumption'`), `meter`, `meter_key` (`'eic'|'meter_id'`), `period`.
  - Descriptors: `vkn`, `group_no`, `facility_group`, `reading_company`, `reading_company_name`, `source_type`, `region`, `city`.
  - Power and hours: `power_kw`, `hours`.
  - Hourly statistics: `total_kwh`, `avg_kwh`, `max_kwh`, `min_kwh`, `std_kwh`, `cv`, `zero_hour_ratio`, `mean_abs_change`.
  - Night: `night_hours_positive`, `night_share`.
  - Ratios: `capacity_factor`, `per_kw_avg`, `peak_to_power`.
- `build_period_features(kind, period, *, run_catalog, engine, config, snapshot, common_fields, layout, cancel) -> pyarrow.Table`
  - One SQL over Ekran 4 (`hourly_detail/<kind>`), grouped by meter.
  - Hour = `local_time_sql(hour column)`; night = hour in `night_hours`.
  - `mean_abs_change` = avg |x − lag(x) over meter by hour|.
  - Power and descriptors use `any_value` of the hourly row when present, else Ekran 1 monthly of the same period via the meter card join.
  - Region/city: LEFT JOIN Ekran 2 by meter + period. Missing → `NULL` (label `(bölge yok)` later).
- `monthly_totals(kind, periods, …) -> pyarrow.Table` (`kind, meter, period, total_kwh, reading_company, facility_group`) from Ekran 1 monthly, for K3/K7 across many periods cheaply.
- [ ] Failing tests:
  - `test_hourly_stats_per_meter` (avg/max/min/std/cv/zero ratio exact on a 48-hour fixture)
  - `test_night_hours_and_share`
  - `test_capacity_factor_and_per_kw`
  - `test_consumption_uses_contract_power`
  - `test_region_join_and_missing_region` **[RF-5]**
  - `test_meter_key_eic_else_meter_id`
  - `test_cancel_raises`
- [ ] RED → implement → GREEN → commit `v0.1.49 T2: feature builder`

### Task 3: Checks

**Files:** Create `src/lum_app/risk/checks.py`. Test `tests/test_risk_checks.py` (DuckDB on in-memory Arrow tables; no Parquet needed).

**Interfaces:**
- `FINDING_COLUMNS`: `kind, meter, period, check, score, triggered, reason, peer_group`.
- `CHECKS = {'K1': …, 'K2': …, 'K3': …, 'K4': …, 'K7': …, 'K8': …}`, each `(title, function)`.
- Each function signature: `(engine, features: pa.Table, monthly: pa.Table, settings: RiskConfig) -> tuple[pa.Table, dict[str, int]]`. It returns the findings and skip counts.
- Rules (exact):
  - **K1 (production, source in solar):** triggered when `night_hours_positive ≥ night_min_hours` or `night_share ≥ night_min_share`. Score = min(1, night_share / (10 × night_min_share)). Reason: `"Gece {saatler} arası {n} saat veriş (aylık üretimin %{p})"`.
  - **K2:** robust z of `capacity_factor` (production) / `per_kw_avg` (consumption) within the peer group. Peer hierarchy: kurum×kaynak×bölge → kurum×kaynak → kaynak (consumption: kurum×bölge → kurum → tümü), first with ≥ `min_peers`. MAD = 0 → use mean absolute deviation; if still 0 → no finding. Triggered at |z| ≥ `peer_z`. Score = min(1, |z| / (2 × peer_z)). Reason names the group and its median.
  - **K3:** from `monthly`. Compares with the previous month and with the same month a year earlier when present. Needs `prev ≥ jump_floor_kwh` or `cur ≥ jump_floor_kwh`. Triggered when ratio ≥ 1 + `jump_up_ratio` or ≤ 1 − `jump_down_ratio`. Score from log ratio capped at 1. Reason: `"Önceki aya göre %+412"` / `"Geçen yılın aynı ayına göre %−83"`.
  - **K4:** within `facility_group` with ≥ `min_group_meters` meters. Robust z of per_kw_avg. Triggered at |z| ≥ `group_z`.
  - **K7:** per reading company and kind. Meter count and facility-group count vs the previous month. Triggered at |Δ| ≥ `count_jump_min` or |Δ|/prev ≥ `count_jump_ratio`. Finding rows have `meter = '<kurum>'` and `check = 'K7'`. The reason lists the counts. The facility list ignores K7; it feeds "Kurum bulguları".
  - **K8:** `zero_hour_ratio` (production solar: computed on day hours only) ≥ max(`zero_ratio_min`, peer group `zero_ratio_percentile`).
  - Meters with `hours < min_hours` are skipped by K2, K4, K8 (count in skip dict) **[RF-1]**.
- [ ] Failing tests, one or more per rule:
  - `test_k1_night_solar`
  - `test_k1_ignores_non_solar`
  - `test_k2_peer_fallback_and_reason` **[RF-2]**
  - `test_k2_mad_zero_no_division`
  - `test_k3_floor_prevents_infinite_jump` **[RF-3]**
  - `test_k3_yoy`
  - `test_k4_group_min_meters`
  - `test_k7_company_counts`
  - `test_k8_zero_ratio`
  - `test_min_hours_skip` **[RF-1]**
- [ ] RED → implement → GREEN → commit `v0.1.49 T3: checks`

### Task 4: Scoring, outputs, Excel

**Files:** Create `src/lum_app/risk/scoring.py`, `src/lum_app/risk/report.py` (Excel). Test `tests/test_risk_scoring.py`.

**Interfaces:**
- `facility_risk(findings, features, settings) -> pa.Table`:
  - One row per (kind, meter).
  - Per check, the facility score = max score over periods.
  - `risk = round(100 × Σ w·s / Σ w)` over checks K1–K4, K8.
  - Other columns:
    - `level` (Düşük/Orta/Yüksek/Çok Yüksek by `levels`)
    - `triggered_checks` ("K1, K2")
    - `anomaly_months` (count of months with any trigger)
    - `months`
    - `anomaly_ratio`
    - `reasons` (the top three reasons, joined by " · ")
    - descriptors from the latest period (vkn, group_no, reading company, source, region)
- `group_summary(risk) -> pa.Table`: VKN, Grup No, tesis sayısı, ortalama risk, yüksek riskli tesis sayısı (risk > levels[1]), tetiklenen tesis sayısı.
- `company_findings(findings) -> pa.Table`: K7 rows.
- `write_excel(path, *, summary: dict, risk, hourly_points, groups, companies) -> None`. Sheets: Genel Özet, Tesis Risk Listesi, Saatlik Anomaliler, VKN-Grup Analizi. `hourly_points` = K1 night hours with supply, capped at 100 000 rows with a note. Header row bold and frozen; column widths set. Uses openpyxl write-only.
- [ ] Failing tests:
  - `test_risk_weighted_and_levels`
  - `test_reasons_top_three`
  - `test_group_summary_counts`
  - `test_excel_sheets_and_headers` (open with openpyxl, check sheet names and first rows)
  - `test_excel_hourly_cap_note`
- [ ] RED → implement → GREEN → commit `v0.1.49 T4: scoring and Excel`

### Task 5: Run orchestration + Risk page

**Files:**
- Create `src/lum_app/risk/run.py`, `src/lum_app/desktop/screens/risk.py`.
- Modify `src/lum_app/desktop/main_window.py` (nav "8  Risk Analizi" after Analiz).
- Tests: `tests/test_risk_run.py`, `tests/test_risk_page_qt.py`.

**Interfaces:**
- `RiskRun(result_id, kinds, periods, done_periods, status: 'tamam'|'kısmi'|'iptal', settings dict, started_at, finished_at, skips)`.
- `run_risk(kinds, periods, *, context, cancel, stop_flag: threading.Event, progress: Callable[[str, int, int], None]) -> RiskRun`.
  - Per period: features → append to `features.parquet` part.
  - The stop flag is checked between periods.
  - After features: checks, then scoring.
  - Writes `risk/<id>/{features,findings,risk,groups,companies}.parquet` + `run.json`.
- `list_runs(cache) -> list[RiskRun]`, `load_run(cache, result_id)`.
- Page:
  - Controls: period range (from `periods_with_data`), kind (Üretim/Tüketim/İkisi), the checks list with weight spin boxes, Ayarlar… (thresholds dialog for this run), Çalıştır, İptal, Güvenli durdur, Excel'e aktar, Önceki sonuçlar ▾.
  - Tabs: Tesis risk listesi (sortable, filter box), VKN-Grup özeti, Kurum bulguları, Bulgular (all findings).
  - A selected facility shows its reasons and a 12-month line chart (ChartView).
- [ ] Failing tests:
  - `test_run_writes_all_outputs`
  - `test_safe_stop_keeps_done_periods` **[RF-4]**
  - `test_cancel_marks_run_cancelled`
  - `test_page_runs_and_lists_facilities`
  - `test_page_reason_pane_and_chart`
  - `test_page_excel_export`
  - `test_page_reopens_previous_result`
  - `test_main_window_has_risk_page`
- [ ] RED → implement → GREEN (full suite) → commit `v0.1.49 T5: risk run and page`

### Task 6: Diagnose, docs, version

**Files:**
- Create `scripts/diagnose_risk.py` (read-only), `GUNCELLEME_v0.1.49.md`.
- Modify `CHANGELOG.md`, `README.md`, version 0.1.49.
- Test `tests/test_diagnose_risk.py`.

**Interfaces:** `summarize(layout, config, period, *, run) -> list[str]`. It reports:
- `sourceType` distinct values with counts, with the configured solar values marked;
- power column coverage (null / 0 share) per kind;
- region/city coverage via Ekran 2 for the period;
- hours-per-meter distribution (share below `min_hours`);
- peer group sizes (how many meters fall back to wider groups);
- with `--run`, a one-period feature + checks dry run with trigger counts per check and seconds (results to local cache only).
- [ ] Failing test: `test_diagnose_risk_readonly_and_sections`.
- [ ] RED → implement → GREEN → full suite → commit `v0.1.49 T6: diagnose, docs, version`

## Final checks

- `grep -rn "requests\.\|ApiClient" src/lum_app/risk scripts/diagnose_risk.py` → no matches.
- Clean `origin/main` + ZIP: full suite green.
- Self-review stated to the user.

## Not in v0.1.49 (v0.1.50)

- K5 usulsüzlük karşılaştırma.
- K6 Isolation Forest (scikit-learn).
- Excel sheets 5–6.
- Success indicators.
- Risk result as a BI table.
