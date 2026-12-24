"""Facility risk score, VKN-group summary and company findings (v0.1.49, spec §5/§7).

risk = round(100 × Σ w·s / Σ w) over the checks that apply to the facility
(K1 only for solar production; K5/K6 only for the kinds where they actually ran,
passed as ``active``, so a check that could not run does not dilute the score);
s = the check's highest score over the analysed months; levels from ``settings.levels`` (0–30 Düşük, 31–60 Orta,
61–80 Yüksek, 81–100 Çok Yüksek by default). K7 is a company finding and does
not enter the facility score.
"""
from __future__ import annotations

import pyarrow as pa

from lum_app.config import RiskConfig
from lum_app.risk.checks import _literal, _query, _solar

FACILITY_CHECKS = ('K1', 'K2', 'K3', 'K4', 'K5', 'K6', 'K8', 'K9', 'K10')
OPTIONAL_CHECKS = ('K5', 'K6')      # v0.1.51: count only where they ran
RISK_COLUMNS = (
    'kind', 'meter', 'meter_key', 'facility_class', 'vkn', 'group_no', 'reading_company', 'reading_company_name',
    'distribution_region', 'source_type', 'region', 'city', 'power_kw', 'risk', 'level', 'triggered_checks', 'anomaly_months',
    'anomaly_periods', 'months', 'anomaly_ratio', 'reasons', 's_K1', 's_K2', 's_K3', 's_K4', 's_K5', 's_K6', 's_K8', 's_K9', 's_K10',
)
COMPARISON_COLUMNS = ('kind', 'meter', 'vkn', 'group_no', 'irregularity_type', 'irregular_periods', 'risk',
                      'level', 'rank', 'triggered_checks', 'reasons')


def _weight(settings: RiskConfig, check: str) -> float:
    return float(settings.weights.get(check, 0.0))


def _applies(check: str, active: dict) -> str:
    if check == 'K1':
        return ' * solar'
    if check == 'K10':                # solar production with a baseline value (v0.1.53)
        return ' * solar * has_baseline'
    if check == 'K9':                 # v0.1.52: only meters with a known power
        return ' * has_power'
    if check in OPTIONAL_CHECKS:
        kinds = sorted(active.get(check, ()))
        if not kinds:
            return ' * 0'
        return f" * (CASE WHEN kind IN ({', '.join(_literal(k) for k in kinds)}) THEN 1 ELSE 0 END)"
    return ''


def facility_risk(engine, findings: pa.Table, features: pa.Table, settings: RiskConfig,
                  active: dict | None = None) -> pa.Table:
    """``active``: {'K5': {'production', …}, 'K6': {…}} — kinds where the optional checks ran."""
    active = active or {}
    low, mid, high = settings.levels
    pivots = ', '.join(f"max(score) FILTER (WHERE \"check\" = '{c}') AS s_{c}" for c in FACILITY_CHECKS)
    weighted = ' + '.join(f'{_weight(settings, c)} * coalesce(s.s_{c}, 0){_applies(c, active)}'
                          for c in FACILITY_CHECKS)
    total = ' + '.join(f'{_weight(settings, c)}{_applies(c, active)}' for c in FACILITY_CHECKS)
    sql = f'''
WITH latest AS (
  SELECT kind, meter, arg_max(meter_key, period) AS meter_key,
         arg_max(facility_class, period) AS facility_class, arg_max(vkn, period) AS vkn,
         arg_max(group_no, period) AS group_no, arg_max(reading_company, period) AS reading_company,
         arg_max(reading_company_name, period) AS reading_company_name,
         {"arg_max(distribution_region, period)" if 'distribution_region' in features.column_names
          else 'CAST(NULL AS VARCHAR)'} AS distribution_region,
         arg_max(source_type, period) AS source_type, arg_max(region, period) AS region,
         arg_max(city, period) AS city, arg_max(power_kw, period) AS power_kw,
         count(DISTINCT period) AS months,
         CASE WHEN kind = 'production' AND lower(trim(arg_max(source_type, period)))
              IN ({_solar(settings)}) THEN 1.0 ELSE 0.0 END AS solar,
         CASE WHEN max(power_kw) > 0 THEN 1.0 ELSE 0.0 END AS has_power,
         {"CASE WHEN max(baseline_level) IS NOT NULL THEN 1.0 ELSE 0.0 END"
          if 'baseline_level' in features.column_names else '0.0'} AS has_baseline
  FROM features GROUP BY kind, meter),
f AS (SELECT * FROM findings WHERE "check" IN ({', '.join(_literal(c) for c in FACILITY_CHECKS)})
      AND NOT ("check" = 'K1' AND kind <> 'production')),
s AS (SELECT kind, meter, {pivots}, count(DISTINCT period) AS anomaly_months,
             string_agg(DISTINCT "check", ', ' ORDER BY "check") AS triggered_checks,
             array_to_string(list_slice(list("check" || ': ' || reason ORDER BY score DESC, period DESC),
                                        1, 3), ' · ') AS reasons
      FROM f GROUP BY kind, meter),
-- 23.12: which month each check fired in ("K6: 2026-11 · K10: 2026-10, 2026-11")
pc AS (SELECT kind, meter, "check", string_agg(DISTINCT period, ', ' ORDER BY period) AS periods
       FROM f GROUP BY kind, meter, "check"),
p AS (SELECT kind, meter,
             string_agg("check" || ': ' || periods, ' · '
                        ORDER BY TRY_CAST(substr("check", 2) AS INTEGER)) AS anomaly_periods
      FROM pc GROUP BY kind, meter),
scored AS (
  SELECT l.*, s.anomaly_months, s.triggered_checks, s.reasons, p.anomaly_periods,
         {', '.join(f's.s_{c}' for c in FACILITY_CHECKS)},
         CASE WHEN ({total}) > 0 THEN CAST(round(100 * ({weighted}) / ({total})) AS INTEGER)
              ELSE 0 END AS risk
  FROM latest l LEFT JOIN s USING (kind, meter) LEFT JOIN p USING (kind, meter))
SELECT kind, meter, meter_key, facility_class, vkn, group_no, reading_company, reading_company_name,
       distribution_region,
       source_type,
       region, city, power_kw, risk,
       CASE WHEN risk <= {low} THEN 'Düşük' WHEN risk <= {mid} THEN 'Orta'
            WHEN risk <= {high} THEN 'Yüksek' ELSE 'Çok Yüksek' END AS level,
       coalesce(triggered_checks, '') AS triggered_checks, coalesce(anomaly_months, 0) AS anomaly_months,
       coalesce(anomaly_periods, '') AS anomaly_periods, months, coalesce(anomaly_months, 0) * 1.0 / greatest(months, 1) AS anomaly_ratio,
       coalesce(reasons, '') AS reasons, {', '.join(f's_{c}' for c in FACILITY_CHECKS)}
FROM scored ORDER BY risk DESC, kind, meter'''
    return _query(engine, {'features': features, 'findings': findings}, sql)


def group_summary(engine, risk: pa.Table, settings: RiskConfig) -> pa.Table:
    sql = f'''
SELECT kind, vkn, group_no, count(*) AS facilities, avg(risk) AS avg_risk, max(risk) AS max_risk,
       count(*) FILTER (WHERE risk > {settings.levels[1]}) AS high_risk,
       count(*) FILTER (WHERE triggered_checks <> '') AS flagged
FROM risk WHERE vkn IS NOT NULL GROUP BY kind, vkn, group_no
ORDER BY avg_risk DESC, high_risk DESC, vkn, group_no'''
    return _query(engine, {'risk': risk}, sql)


def company_findings(engine, findings: pa.Table) -> pa.Table:
    sql = '''SELECT kind, meter AS company, period, score, reason FROM findings
             WHERE "check" = 'K7' ORDER BY score DESC, period DESC, company'''
    return _query(engine, {'findings': findings}, sql)


def irregularity_comparison(engine, risk: pa.Table, irregular, settings: RiskConfig) -> tuple[dict, pa.Table]:
    """Ister §9/§16: how the risk score relates to the recorded irregularities, per kind.

    Returns ({kind: numbers}, one row per irregular facility found in the risk list).
    """
    empty = pa.table({c: pa.array([], pa.int64() if c in ('risk', 'rank') else pa.string())
                      for c in COMPARISON_COLUMNS})
    if irregular is None or not irregular.num_rows or risk is None or not risk.num_rows:
        return {}, empty
    high = settings.levels[1]
    sql = '''
WITH irr AS (SELECT kind, meter, any_value(vkn) AS vkn, any_value(group_no) AS group_no,
                    string_agg(DISTINCT irregularity_type, ', ') AS irregularity_type,
                    string_agg(DISTINCT period, ', ' ORDER BY period) AS irregular_periods
             FROM irregular GROUP BY kind, meter),
ranked AS (SELECT r.*, row_number() OVER (PARTITION BY r.kind ORDER BY r.risk DESC, r.meter) AS rank,
                  count(*) OVER (PARTITION BY r.kind) AS n,
                  i.meter IS NOT NULL AS is_irregular, i.vkn AS i_vkn, i.group_no AS i_group,
                  i.irregularity_type, i.irregular_periods
           FROM risk r LEFT JOIN irr i USING (kind, meter))
SELECT kind, meter, coalesce(vkn, i_vkn) AS vkn, coalesce(group_no, i_group) AS group_no,
       irregularity_type, irregular_periods, risk, level, rank, n, is_irregular,
       triggered_checks <> '' AS flagged, s_K6 IS NOT NULL AS flagged_k6, triggered_checks, reasons
FROM ranked ORDER BY kind, rank'''
    tables = {'risk': risk, 'irregular': irregular}
    if 's_K6' not in risk.column_names:
        tables['risk'] = risk.append_column('s_K6', pa.array([None] * risk.num_rows, pa.float64()))
    rows = _query(engine, tables, sql).to_pylist()
    summary: dict = {}
    for kind in sorted({r['kind'] for r in rows}):
        part = [r for r in rows if r['kind'] == kind]
        bad = [r for r in part if r['is_irregular']]
        if not bad:
            continue
        other = [r for r in part if not r['is_irregular']]
        n = len(part)
        numbers = {
            'facilities': n, 'irregular': len(bad),
            'irregular_flagged': sum(1 for r in bad if r['flagged']),
            'irregular_flagged_k6': sum(1 for r in bad if r['flagged_k6']),
            'avg_risk_irregular': sum(r['risk'] for r in bad) / len(bad),
            'avg_risk_other': (sum(r['risk'] for r in other) / len(other)) if other else None,
            'flagged_without_record': sum(1 for r in other if r['flagged']),
            'high_facilities': sum(1 for r in part if r['risk'] > high),
            'high_irregular': sum(1 for r in bad if r['risk'] > high),
        }
        for share in (1, 5, 10):
            top = max(1, -(-n * share // 100))
            numbers[f'capture_top_{share}'] = sum(1 for r in bad if r['rank'] <= top) / len(bad)
        summary[kind] = numbers
    listed = [r for r in rows if r['is_irregular']]
    if not listed:
        return summary, empty
    table = pa.table({c: [r[c] for r in listed] for c in COMPARISON_COLUMNS})
    return summary, table.cast(empty.schema)
