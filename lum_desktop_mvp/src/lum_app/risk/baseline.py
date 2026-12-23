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
from lum_app.risk.features import CLASS_SQL, _lease, _meter, _null, _Source

BASELINE_COLUMNS = ('kind', 'meter', 'period', 'baseline_level', 'baseline_corr', 'baseline_ref',
                    'baseline_scope', 'baseline_land_level')
SUMMARY_COLUMNS = ('distribution_region', 'facility_class', 'reference', 'plants', 'deviating',
                   'deviating_share', 'below', 'above', 'shape', 'median_level', 'land_level')
NATIONAL = 'Türkiye geneli'
REGION = 'bölge'
COMPANY = REGION


def _empty() -> pa.Table:
    types = {'baseline_level': pa.float64(), 'baseline_corr': pa.float64(), 'baseline_ref': pa.int64(),
             'baseline_land_level': pa.float64()}
    return pa.table({c: pa.array([], types.get(c, pa.string())) for c in BASELINE_COLUMNS})


def solar_baseline(period: str, *, run_catalog, engine, config, snapshot, common_fields, layout,
                   settings: RiskConfig, cancel=None, lease: bool = True, regions: pa.Table | None = None
                   ) -> pa.Table:
    """K10 inputs per solar meter. ``regions`` (meter, distribution_region) groups the references by
    the 21 distribution regions; without it the reading company is the group."""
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
    if regions is None or not regions.num_rows:
        regions = pa.table({'meter': pa.array([], pa.string()), 'distribution_region': pa.array([], pa.string())})
    minimum = int(settings.k10_min_reference)
    min_cf = float(settings.k10_min_reference_cf)
    # 23.12 real data: rooftop LÜM supply is the net grid injection after self-consumption (median level
    # 0,37 against land plants) → a plant is compared with its own class; 'land' keeps the old reference.
    own_class = "'arazi'" if settings.k10_roof_reference == 'land' else 'f.facility_class'
    sql = f'''
WITH h AS (SELECT {meter} AS meter, {hour} AS ts, TRY_CAST({value} AS DOUBLE) AS v,
                  TRY_CAST({_null(power)} AS DOUBLE) AS power, CAST({_null(company)} AS VARCHAR) AS company,
                  {_null(source)} AS source
           FROM ({hourly.sql}) AS src),
p AS (SELECT h.meter, h.ts, h.v, coalesce(h.power, {monthly_power}) AS pw,
             coalesce(rg.distribution_region, h.company) AS grp, coalesce(h.source, {monthly_source}) AS source
      FROM h{monthly_join} LEFT JOIN (SELECT DISTINCT meter, distribution_region FROM regions) AS rg
             ON rg.meter = h.meter
      WHERE h.meter IS NOT NULL AND h.v IS NOT NULL),
f AS (SELECT meter, ts, v, pw, grp, v / pw AS cf, {CLASS_SQL.replace('f.meter', 'meter')} AS facility_class
      FROM p WHERE pw > 0 AND lower(trim(CAST(source AS VARCHAR))) IN ({_solar(settings)})),
plants AS (SELECT grp, facility_class, count(DISTINCT meter) AS n FROM f GROUP BY 1, 2),
plants_nat AS (SELECT facility_class, count(DISTINCT meter) AS n FROM f GROUP BY 1),
ref AS (SELECT grp, facility_class, ts, median(cf) AS ref FROM f GROUP BY 1, 2, 3),
ref_nat AS (SELECT facility_class, ts, median(cf) AS ref FROM f GROUP BY 1, 2),
j AS (SELECT f.meter, f.v, f.pw, f.cf, {own_class} AS ref_class,
             coalesce(own_p.n, 0) >= {minimum} AS own_local, coalesce(land_p.n, 0) >= {minimum} AS land_local,
             own_p.n AS own_n, own_nat.n AS own_nat_n, own_r.ref AS own_ref, own_rn.ref AS own_ref_nat,
             land_r.ref AS land_ref, land_rn.ref AS land_ref_nat, land_nat.n AS land_nat_n
      FROM f
      LEFT JOIN plants own_p ON own_p.grp = f.grp AND own_p.facility_class = {own_class}
      LEFT JOIN plants_nat own_nat ON own_nat.facility_class = {own_class}
      LEFT JOIN ref own_r ON own_r.grp = f.grp AND own_r.facility_class = {own_class} AND own_r.ts = f.ts
      LEFT JOIN ref_nat own_rn ON own_rn.facility_class = {own_class} AND own_rn.ts = f.ts
      LEFT JOIN plants land_p ON land_p.grp = f.grp AND land_p.facility_class = 'arazi'
      LEFT JOIN plants_nat land_nat ON land_nat.facility_class = 'arazi'
      LEFT JOIN ref land_r ON land_r.grp = f.grp AND land_r.facility_class = 'arazi' AND land_r.ts = f.ts
      LEFT JOIN ref_nat land_rn ON land_rn.facility_class = 'arazi' AND land_rn.ts = f.ts),
k AS (SELECT *, CASE WHEN own_local THEN own_ref WHEN own_nat_n >= {minimum} THEN own_ref_nat END AS r,
             CASE WHEN land_local THEN land_ref WHEN land_nat_n >= {minimum} THEN land_ref_nat END AS lr
      FROM j)
SELECT 'production' AS kind, meter, {_literal(period)} AS period,
       CASE WHEN sum(r * pw) FILTER (WHERE r >= {min_cf}) > 0
            THEN sum(v) FILTER (WHERE r >= {min_cf}) / sum(r * pw) FILTER (WHERE r >= {min_cf}) END
           AS baseline_level,
       corr(cf, r) FILTER (WHERE r >= {min_cf}) AS baseline_corr,
       CAST(any_value(CASE WHEN own_local THEN own_n ELSE own_nat_n END) AS BIGINT) AS baseline_ref,
       any_value(CASE WHEN own_local THEN '{REGION}' ELSE '{NATIONAL}' END) || ' · ' || any_value(ref_class)
           AS baseline_scope,
       CASE WHEN sum(lr * pw) FILTER (WHERE lr >= {min_cf}) > 0
            THEN sum(v) FILTER (WHERE lr >= {min_cf}) / sum(lr * pw) FILTER (WHERE lr >= {min_cf}) END
           AS baseline_land_level
FROM k GROUP BY meter HAVING baseline_level IS NOT NULL ORDER BY meter'''
    run_ids = tuple(dict.fromkeys(hourly.run_ids + monthly.run_ids))
    with _lease(layout, run_ids, lease):
        table = _query_with(engine, sql, regions, cancel)
    return table.select(list(BASELINE_COLUMNS)).cast(_empty().schema)


def _query_with(engine, sql: str, regions: pa.Table, cancel):
    """Run ``sql`` with the ``regions`` Arrow table registered (cancellable)."""
    from lum_app.errors import QueryCancelledError
    with engine.connect() as connection:
        connection.register('regions', regions)
        if cancel is not None:
            if cancel.cancelled:
                raise QueryCancelledError('Sorgu iptal edildi')
            cancel.attach(connection)
        try:
            result = connection.execute(sql)
            to_table = getattr(result, 'to_arrow_table', None) or result.fetch_arrow_table
            return to_table()
        finally:
            if cancel is not None:
                cancel.detach()


def baseline_summary(engine, features: pa.Table, settings: RiskConfig) -> pa.Table:
    """Distribution region × class: how many solar plants deviate from their reference, which way,
    and the class's level against the region's land plants (rooftop ÷ land)."""
    threshold = float(settings.k10_min_deviation)
    correlation = float(settings.k10_min_correlation)
    if features is None or 'baseline_level' not in features.column_names:
        return pa.table({c: pa.array([], pa.string()) for c in SUMMARY_COLUMNS})
    land = 'baseline_land_level' if 'baseline_land_level' in features.column_names else 'NULL'
    region = ('coalesce(distribution_region, reading_company_name, reading_company)'
              if 'distribution_region' in features.column_names else 'coalesce(reading_company_name, reading_company)')
    sql = f'''
WITH b AS (SELECT *, {region} AS grp FROM features WHERE kind = 'production' AND baseline_level IS NOT NULL),
d AS (SELECT *, abs(baseline_level - 1) >= {threshold} AS level_off,
             coalesce(baseline_corr < {correlation}, false) AS shape_off FROM b)
SELECT grp AS distribution_region, facility_class,
       any_value(baseline_scope) || ' (' || any_value(baseline_ref) || ' santral)' AS reference,
       count(DISTINCT meter) AS plants,
       count(DISTINCT meter) FILTER (WHERE level_off OR shape_off) AS deviating,
       round(count(DISTINCT meter) FILTER (WHERE level_off OR shape_off) / count(DISTINCT meter), 3)
           AS deviating_share,
       count(DISTINCT meter) FILTER (WHERE baseline_level <= 1 - {threshold}) AS below,
       count(DISTINCT meter) FILTER (WHERE baseline_level >= 1 + {threshold}) AS above,
       count(DISTINCT meter) FILTER (WHERE shape_off) AS shape,
       round(median(baseline_level), 3) AS median_level,
       round(median({land}), 3) AS land_level
FROM d GROUP BY grp, facility_class ORDER BY grp, facility_class'''
    return _query(engine, {'features': features}, sql).select(list(SUMMARY_COLUMNS))
