"""K10 — Güneş baz profili (v0.1.53; user 23.12).

The reference for a solar plant is the land-type (arazi, tesisat no) solar plants of its meter-reading
company, **per day and hour** (cloudy days are in the reference, so they are not deviations):

    cf(meter, hour)           = hourly kWh ÷ power kW (capacity factor)
    ref(company, hour)        = median cf of the company's land plants at that hour
                                (national median of land plants when the company has fewer than
                                 ``k10_min_reference`` of them)
    baseline_level(meter)     = Σ kWh ÷ Σ (ref × power) over daylight hours (ref ≥ k10_min_reference_cf)
    baseline_corr(meter)      = correlation of the plant's cf with ref over the same hours

Every solar plant (rooftop and land) is compared, in both directions.
"""
from __future__ import annotations

import pyarrow as pa

from lum_app.config import RiskConfig
from lum_app.risk.checks import _literal, _query, _solar
from lum_app.risk.features import CLASS_SQL, _arrow, _lease, _meter, _null, _Source

BASELINE_COLUMNS = ('kind', 'meter', 'period', 'baseline_level', 'baseline_corr', 'baseline_ref',
                    'baseline_scope')
SUMMARY_COLUMNS = ('reading_company', 'reading_company_name', 'facility_class', 'reference', 'plants',
                   'deviating', 'deviating_share', 'below', 'above', 'shape', 'median_level')
NATIONAL = 'Türkiye geneli'
COMPANY = 'kurum'


def _empty() -> pa.Table:
    types = {'baseline_level': pa.float64(), 'baseline_corr': pa.float64(), 'baseline_ref': pa.int64()}
    return pa.table({c: pa.array([], types.get(c, pa.string())) for c in BASELINE_COLUMNS})


def solar_baseline(period: str, *, run_catalog, engine, config, snapshot, common_fields, layout,
                   settings: RiskConfig, cancel=None, lease: bool = True) -> pa.Table:
    hourly = _Source(('hourly_detail', 'production'), (period,), run_catalog, engine, config, snapshot,
                     common_fields)
    if not hourly.ok or hourly.hour_column() is None:
        return _empty()
    monthly = _Source(('monthly_summary', 'production'), (period,), run_catalog, engine, config, snapshot,
                      common_fields)
    meter, _ = _meter(hourly)
    value = hourly.column(settings.production_value)
    if value is None:
        return _empty()
    hour = hourly.hour_column()[0]
    company = hourly.key('reading_company')
    source = hourly.raw('source_type')
    power = hourly.column(settings.installed_power)
    monthly_power, monthly_source, monthly_join = 'NULL', 'NULL', ''
    if monthly.ok:
        m_meter, _ = _meter(monthly)
        m_power = monthly.column(settings.installed_power)
        m_source = monthly.raw('source_type')
        monthly_join = (f" LEFT JOIN (SELECT {m_meter} AS meter, max(TRY_CAST({_null(m_power)} AS DOUBLE)) AS power, "
                        f"any_value({_null(m_source)}) AS source FROM ({monthly.sql}) AS m GROUP BY 1) AS mp "
                        f"ON mp.meter = h.meter")
        monthly_power, monthly_source = 'mp.power', 'mp.source'
    minimum = int(settings.k10_min_reference)
    min_cf = float(settings.k10_min_reference_cf)
    sql = f'''
WITH h AS (SELECT {meter} AS meter, {hour} AS ts, TRY_CAST({value} AS DOUBLE) AS v,
                  TRY_CAST({_null(power)} AS DOUBLE) AS power, CAST({_null(company)} AS VARCHAR) AS company,
                  {_null(source)} AS source
           FROM ({hourly.sql}) AS src),
p AS (SELECT h.meter, h.ts, h.v, coalesce(h.power, {monthly_power}) AS pw, h.company,
             coalesce(h.source, {monthly_source}) AS source
      FROM h{monthly_join} WHERE h.meter IS NOT NULL AND h.v IS NOT NULL),
f AS (SELECT meter AS meter, ts, v, pw, company, v / pw AS cf,
             {CLASS_SQL.replace('f.meter', 'meter')} AS facility_class
      FROM p WHERE pw > 0 AND lower(trim(CAST(source AS VARCHAR))) IN ({_solar(settings)})),
land AS (SELECT * FROM f WHERE facility_class = 'arazi'),
company_land AS (SELECT company, count(DISTINCT meter) AS plants FROM land GROUP BY company),
national_land AS (SELECT count(DISTINCT meter) AS plants FROM land),
ref_company AS (SELECT company, ts, median(cf) AS ref FROM land GROUP BY company, ts),
ref_national AS (SELECT ts, median(cf) AS ref FROM land GROUP BY ts),
j AS (SELECT f.meter, f.v, f.pw, f.cf,
             CASE WHEN coalesce(cl.plants, 0) >= {minimum} THEN rc.ref ELSE rn.ref END AS ref,
             CASE WHEN coalesce(cl.plants, 0) >= {minimum} THEN '{COMPANY}' ELSE '{NATIONAL}' END AS scope,
             CASE WHEN coalesce(cl.plants, 0) >= {minimum} THEN cl.plants
                  ELSE (SELECT plants FROM national_land) END AS plants
      FROM f LEFT JOIN company_land cl ON cl.company = f.company
             LEFT JOIN ref_company rc ON rc.company = f.company AND rc.ts = f.ts
             LEFT JOIN ref_national rn ON rn.ts = f.ts)
SELECT 'production' AS kind, meter, {_literal(period)} AS period,
       CASE WHEN sum(ref * pw) > 0 THEN sum(v) / sum(ref * pw) END AS baseline_level,
       corr(cf, ref) AS baseline_corr, CAST(any_value(plants) AS BIGINT) AS baseline_ref,
       any_value(scope) AS baseline_scope
FROM j WHERE ref >= {min_cf} GROUP BY meter ORDER BY meter'''
    run_ids = tuple(dict.fromkeys(hourly.run_ids + monthly.run_ids))
    with _lease(layout, run_ids, lease):
        table = _arrow(engine, sql, cancel)
    return table.select(list(BASELINE_COLUMNS)).cast(_empty().schema)


def baseline_summary(engine, features: pa.Table, settings: RiskConfig) -> pa.Table:
    """Reading company × class: how many solar plants deviate from the reference, and which way."""
    threshold = float(settings.k10_min_deviation)
    correlation = float(settings.k10_min_correlation)
    if features is None or 'baseline_level' not in features.column_names:
        return pa.table({c: pa.array([], pa.string()) for c in SUMMARY_COLUMNS})
    sql = f'''
WITH b AS (SELECT * FROM features WHERE kind = 'production' AND baseline_level IS NOT NULL),
d AS (SELECT *, abs(baseline_level - 1) >= {threshold} AS level_off,
             coalesce(baseline_corr < {correlation}, false) AS shape_off FROM b)
SELECT reading_company, any_value(reading_company_name) AS reading_company_name, facility_class,
       CASE WHEN any_value(baseline_scope) = '{COMPANY}'
            THEN '{COMPANY} (' || any_value(baseline_ref) || ' arazi)' ELSE '{NATIONAL}' END AS reference,
       count(DISTINCT meter) AS plants,
       count(DISTINCT meter) FILTER (WHERE level_off OR shape_off) AS deviating,
       round(count(DISTINCT meter) FILTER (WHERE level_off OR shape_off) / count(DISTINCT meter), 3)
           AS deviating_share,
       count(DISTINCT meter) FILTER (WHERE baseline_level <= 1 - {threshold}) AS below,
       count(DISTINCT meter) FILTER (WHERE baseline_level >= 1 + {threshold}) AS above,
       count(DISTINCT meter) FILTER (WHERE shape_off) AS shape,
       round(median(baseline_level), 3) AS median_level
FROM d GROUP BY reading_company, facility_class ORDER BY deviating DESC, reading_company, facility_class'''
    return _query(engine, {'features': features}, sql).select(list(SUMMARY_COLUMNS))
