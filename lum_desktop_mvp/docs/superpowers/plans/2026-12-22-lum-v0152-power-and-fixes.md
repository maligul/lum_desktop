# LÜM v0.1.52 — Güç sınırı kontrolü (K9), gerçek veri düzeltmeleri, yeniden skorlama

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. Checkbox steps.

**Goal:** act on the 22.12 real-data diagnose of v0.1.51 and the user's power rule.

**Spec:** `docs/superpowers/specs/2026-12-21-lum-risk-analysis-design.md`, plus the user's 22.12 message:
- A plant cannot produce above its installed power, and cannot consume above its contract power.
- LÜM data (Ekran 4 / Ekran 1) comes from the approved meters (Ekran 5) and is **clipped at the power** in EPYS. Ekran 5 holds the raw values.
- The kW-normalised profiling (capacity factor) must be taken into account in the scores.

**Real-data facts (22.12, 2026-11):**
- Ekran 1 / 4 / 5 are fetched for 2026-05 … 2026-11 (hourly data starts 2026-05). There are 150–250 irregularity records per month.
- `irregular_meters` took 572 s and the coverage section about 24 s per month. Ekran 1 *Usulsüzlük* is not in `MIRROR_TABLES` (`monthly_summary` mirrors only the kinds), so it is read over SMB.
- K6 skipped 11 896 rows as `eksik_değişken`. No production *arazi* model appeared (2 357 production rows unaccounted), and the cause cannot be seen from the report.

## Global Constraints

- Same as v0.1.51: no EPYS calls, no writes to the share, Turkish UI, LÜM path unchanged except for the added columns.
- Units: Ekran 4 hourly values are kWh, Ekran 5 values are MWh ×1000 → kWh, and power is kW. One hour at P kW gives at most P kWh.

## Tasks

### T1 Real-data fixes
- `MIRROR_TABLES` / `APPROVED_MIRROR_TABLES` also mirror `('monthly_summary', 'irregularity')`.
- K6 skips gain `eksik_ayrıntı = {model class label: "N (feature n, …)"}` for each kind × class that lost rows. This makes visible which feature emptied a class.

**Tests:** `test_mirror_includes_irregularity`, `test_missing_detail_names_feature`.

### T2 Power columns and K9 "Güç sınırı"
- **New feature columns** (both builders), counted per hour against the meter's power `P` (production: installed; consumption: contract):
  - `over_power_hours`: hours with `v > P·(1 + power_over_tolerance)`
  - `over_power_kwh`: Σ(v − P) over those hours
  - `cap_hours`: hours with `v > 0` and `|v − P| ≤ P·power_cap_tolerance`, i.e. sitting exactly at the ceiling, which is the trace of LÜM clipping
- **Settings:** `power_over_tolerance = 0.02`, `power_cap_tolerance = 0.005`, `k9_over_hours = 3`, `k9_cap_hours = 10`, weight `K9 = 2`.
- **K9 scoring:** score = max(s_over, s_cap), where s = 0.5 at the hour threshold and 1.0 at 10× (log scale).
- **Reasons:**
  - over: "Kurulu gücün (10 kW) üstünde 4 saat, fazla 12 kWh, en yüksek saat gücün 1,40 katı"
  - cap: "12 saat tam kurulu güçte (tavan): LÜM'de kırpılmış olabilir, onaylı sayaçla (Ekran 5) karşılaştırın"
  - consumption uses "sözleşme gücü".
- **Meaning of a finding by source:**
  - Ekran 5 (raw): over-power hours are direct evidence.
  - LÜM: over-power hours mean clipping did not happen or the power differs, and ceiling hours mean clipping did happen (the raw value was higher).

**Tests:** `test_over_and_cap_hours` (LÜM), `test_approved_over_power` (Ekran 5), `test_k9_over`, `test_k9_cap`, `test_k9_quiet_without_power`, config defaults/validation, scoring includes K9.

### T3 Re-score a saved result with new weights
- `rescore(cache_dir, result_id, settings, engine) -> RiskRun` recomputes risk, groups and comparison from the saved findings and features. There is no feature rebuild.
- `run.json` keeps `active` (the kinds where K5/K6 ran) so re-scoring treats them the same way.
- **Page:** "Ağırlıklarla yeniden skorla" button for the shown result.

**Tests:** `test_rescore_changes_risk_not_findings`, `test_page_rescore_button`.

### T4 Diagnose, docs, version
- `diagnose_risk.py --run` adds:
  - **K9** count with the over / cap split
  - a **power distribution line** per kind: meters with ≥1 over hour and with ≥1 cap hour
  - the K6 `eksik_ayrıntı`
- Guide `GUNCELLEME_v0.1.52.md` (includes how to use the weights), CHANGELOG, README; version 0.1.52.
- The baseline profile moves to v0.1.53.
