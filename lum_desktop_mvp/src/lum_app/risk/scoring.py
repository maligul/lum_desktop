"""Facility risk score, VKN-group summary and company findings (v0.1.49, spec §5/§7).

risk = round(100 × Σ w·s / Σ w) over the checks that apply to the facility
(K1 only for solar production); s = the check's highest score over the
analysed months; levels from ``settings.levels`` (0–30 Düşük, 31–60 Orta,
61–80 Yüksek, 81–100 Çok Yüksek by default). K7 is a company finding and does
not enter the facility score.
"""
from __future__ import annotations

import pyarrow as pa

from lum_app.config import RiskConfig
from lum_app.risk.checks import _literal, _query, _solar

FACILITY_CHECKS = ('K1', 'K2', 'K3', 'K4', 'K8')
RISK_COLUMNS = (
    'kind', 'meter', 'meter_key', 'facility_class', 'vkn', 'group_no', 'reading_company', 'reading_company_name',
    'source_type', 'region', 'city', 'power_kw', 'risk', 'level', 'triggered_checks', 'anomaly_months',
    'months', 'anomaly_ratio', 'reasons', 's_K1', 's_K2', 's_K3', 's_K4', 's_K8',
)


def _weight(settings: RiskConfig, check: str) -> float:
    return float(settings.weights.get(check, 0.0))


def facility_risk(engine, findings: pa.Table, features: pa.Table, settings: RiskConfig) -> pa.Table:
    low, mid, high = settings.levels
    pivots = ', '.join(f"max(score) FILTER (WHERE \"check\" = '{c}') AS s_{c}" for c in FACILITY_CHECKS)
    weighted = ' + '.join(
        f'{_weight(settings, c)} * coalesce(s.s_{c}, 0)' + (' * solar' if c == 'K1' else '')
        for c in FACILITY_CHECKS)
    total = ' + '.join(f'{_weight(settings, c)}' + (' * solar' if c == 'K1' else '')
                       for c in FACILITY_CHECKS)
    sql = f'''
WITH latest AS (
  SELECT kind, meter, arg_max(meter_key, period) AS meter_key,
         arg_max(facility_class, period) AS facility_class, arg_max(vkn, period) AS vkn,
         arg_max(group_no, period) AS group_no, arg_max(reading_company, period) AS reading_company,
         arg_max(reading_company_name, period) AS reading_company_name,
         arg_max(source_type, period) AS source_type, arg_max(region, period) AS region,
         arg_max(city, period) AS city, arg_max(power_kw, period) AS power_kw,
         count(DISTINCT period) AS months,
         CASE WHEN kind = 'production' AND lower(trim(arg_max(source_type, period)))
              IN ({_solar(settings)}) THEN 1.0 ELSE 0.0 END AS solar
  FROM features GROUP BY kind, meter),
f AS (SELECT * FROM findings WHERE "check" IN ({', '.join(_literal(c) for c in FACILITY_CHECKS)})
      AND NOT ("check" = 'K1' AND kind <> 'production')),
s AS (SELECT kind, meter, {pivots}, count(DISTINCT period) AS anomaly_months,
             string_agg(DISTINCT "check", ', ' ORDER BY "check") AS triggered_checks,
             array_to_string(list_slice(list("check" || ': ' || reason ORDER BY score DESC, period DESC),
                                        1, 3), ' · ') AS reasons
      FROM f GROUP BY kind, meter),
scored AS (
  SELECT l.*, s.anomaly_months, s.triggered_checks, s.reasons,
         {', '.join(f's.s_{c}' for c in FACILITY_CHECKS)},
         CASE WHEN ({total}) > 0 THEN CAST(round(100 * ({weighted}) / ({total})) AS INTEGER)
              ELSE 0 END AS risk
  FROM latest l LEFT JOIN s USING (kind, meter))
SELECT kind, meter, meter_key, facility_class, vkn, group_no, reading_company, reading_company_name,
       source_type,
       region, city, power_kw, risk,
       CASE WHEN risk <= {low} THEN 'Düşük' WHEN risk <= {mid} THEN 'Orta'
            WHEN risk <= {high} THEN 'Yüksek' ELSE 'Çok Yüksek' END AS level,
       coalesce(triggered_checks, '') AS triggered_checks, coalesce(anomaly_months, 0) AS anomaly_months,
       months, coalesce(anomaly_months, 0) * 1.0 / greatest(months, 1) AS anomaly_ratio,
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
