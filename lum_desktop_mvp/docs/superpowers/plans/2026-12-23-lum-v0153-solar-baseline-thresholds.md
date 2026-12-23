# LÜM v0.1.53 — Güneş baz profili (K10), ayarlanabilir eşikler, sapma filtresi

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. Checkbox steps.

**Goal:**
1. Compare every solar plant hour by hour with the land-type (arazi) solar plants of its meter-reading company. Flag plants above or below that reference, and summarise by company.
2. Let the user set the thresholds.
3. Let the user filter results by deviation percentage without re-running.

**Approved (23.12, user):**
1. The baseline is computed per **day and hour**, so cloudy days are part of the reference and not counted as deviation.
2. Deviations in **both directions** are flagged.
3. Both mechanisms are wanted: thresholds in *Ayarlar…* (re-run) and an instant deviation filter on the lists.

**Facts:**
- Arazi plants carry a tesisat no and enter the analysis since post4.
- Hourly data is deduplicated per meter since post5.
- Ekran 4 production is in kWh and power in kW, so kWh/kW per hour = capacity factor.

## Global Constraints

- Same as v0.1.52: no EPYS calls, no writes to the share, Turkish UI.
- Re-scoring (`rescore`) stays valid: K10 is a feature-based check like the others.

## Tasks

### T1 Deviation value in findings + new thresholds

**`FINDING_COLUMNS` gains `deviation`**, a signed fraction (−0.35 means 35 % below the reference):

| Check | deviation |
|---|---|
| K2 | value ÷ peer median − 1 |
| K4 | value ÷ group median − 1 |
| K9 | peak ÷ power − 1 |
| K10 | level − 1 |
| others | NULL |

**New settings (both defaults 0 = off, so current behaviour is unchanged):**
- `k2_min_deviation`: a K2 finding needs |deviation| ≥ this value in addition to the z threshold.
- `k4_min_deviation`: the same for K4.

**Tests:** `test_k2_min_deviation_filters`, `test_k4_min_deviation_filters`, `test_findings_carry_deviation`.

### T2 K10 Güneş baz profili

New module `risk/baseline.py`:

```
solar_baseline(period, *, run_catalog, engine, config, snapshot, common_fields, layout, settings,
               cancel, lease) -> pa.Table
```

It returns one row per solar meter and period: `kind, meter, period, baseline_level, baseline_corr, baseline_ref, baseline_scope`.

1. **Hourly capacity factor:** for every solar plant, `cf = v ÷ power`. Power is the hourly power, else the Ekran 1 power.
2. **Reference:**
   - For each (reading company, hour stamp), take the median cf of the **arazi** solar plants of that company. A company needs at least `k10_min_reference` = 5 such plants.
   - Otherwise use the national median of arazi plants at that hour stamp. `baseline_scope` is set to "Türkiye geneli".
   - The reference never includes the plant itself, but medians over 5+ plants make the effect negligible. Leave-one-out is not done.
3. **Hours used:** only daylight hours where the reference cf ≥ `k10_min_reference_cf` = 0.05.
4. **Per plant:**
   - `baseline_level` = Σ v ÷ Σ (reference cf × power), the production relative to the reference.
   - `baseline_corr` = correlation of the plant's hourly cf with the reference cf, the shape similarity.
5. **Features:** `FEATURE_COLUMNS` gains `baseline_level`, `baseline_corr` and `baseline_ref` (filled by `add_baseline`, like `mom_ratio`), plus `baseline_scope` as text.

**K10 check** (solar production only, like K1):
- **Level test:** |level − 1| ≥ `k10_min_deviation` = 0.30. Score = min(1, 0.5 × |d| ÷ threshold), so 0.5 at the threshold and 1.0 at twice the threshold.
- **Shape test:** `baseline_corr` < `k10_min_correlation` = 0.70. Score = 0.5 + 0.5 × (0.70 − corr) ÷ 0.70.
- **Final score:** the higher of the two scores.
- **Reason, example:** "Kurum baz profiline göre (arazi 23 santral) seviye %-42, saatlik biçim benzerliği 0,61".
- **Weight:** K10 = 2, scored only for solar production.

**Kurum özeti** (`baseline_summary(features) -> pa.Table`): reading company × class, with plants, deviating count and share, median level, and plants below/above. This becomes an Excel sheet "Güneş Baz Profili" and a page tab.

**Tests:**
- `test_baseline_level_and_corr`: a plant at half the reference → level 0.5; same shape → corr ≈ 1
- `test_company_without_enough_land_uses_national`
- `test_k10_both_directions`
- `test_k10_only_solar`
- `test_baseline_summary_by_company`

### T3 Settings dialog + result filter

**Settings dialog:**
- Gains `k2_min_deviation`, `k4_min_deviation`, `power_over_tolerance`, `k9_over_hours`, `k9_cap_hours`, `k10_min_deviation`, `k10_min_correlation`, `k10_min_reference`, `k5_similarity_min`, `k5_min_signatures`, `if_contamination` and `if_min_rows`.
- Fractions are shown as %.

**Filter row** above the risk list and the findings tab: "Kontrol: [Tümü/K2/K4/K9/K10] · En az sapma: [ %]". The filter is instant:
- **Findings tab:** keeps findings with |deviation| ≥ x. When the check is Tümü, findings without a deviation are kept.
- **Risk list:** keeps facilities that have such a finding.
- **Older results** without a deviation column: the filter is disabled, with a tooltip.

**Tests:** `test_dialog_has_new_fields_percent`, `test_filter_findings_and_risk_by_deviation`.

### T4 Run, diagnose, docs, version

- **`run_risk`:** calls `solar_baseline` per period for production, plus a progress line. It writes the `baseline_summary` output.
- **`diagnose_risk --run`:**
  - reference counts per company (companies with ≥5 arazi plants, national fallback count)
  - K10 count with the level / shape split and seconds
- **Docs:** guide `GUNCELLEME_v0.1.53.md`, CHANGELOG, README; version 0.1.53.

**Tests:** `test_run_writes_baseline_summary`, `test_diagnose_k10_lines`.
