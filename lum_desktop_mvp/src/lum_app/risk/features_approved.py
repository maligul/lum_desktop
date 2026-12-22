"""Meter-month features from approved hourly data (Ekran 5) — v0.1.50, 21.12 request.

A separate builder; the LÜM (Ekran 4) path in ``features.py`` is unchanged.
  * values: kayıplı veriş (production) / kayıplı çekiş (consumption), MWh × 1000 → kWh,
    so every check and threshold stays in kWh;
  * a meter (EIC) belongs to a kind when it has a row in Ekran 1 monthly of that kind
    and period; power, VKN, group, company, source type come from that LÜM row;
  * meters without a LÜM row are dropped and counted (schema metadata 'lum_unmatched');
  * region / city from Ekran 2 as in the LÜM path; facility class is always 'çatı'
    (approved data exists only for 40Z meters).
"""
from __future__ import annotations

from typing import Mapping

from lum_app.analysis.formula import local_time_sql
from lum_app.errors import LumError, QueryCancelledError
from lum_app.risk.features import (
    KINDS,
    _arrow,
    _empty,
    _lease,
    _literal,
    _null,
    _Source,
    power_aggregates,
    typed_features,
)
from lum_app.storage.query import QueryCancel

# Ekran 5 writes to approved_meter_hourly_other; approved_meter_hourly is the older group (kept as a
# fallback for periods fetched before the change).
APPROVED_TABLES = (('approved_meter_hourly_other', 'meter_hourly'), ('approved_meter_hourly', 'meter_hourly'))
VALUE_COLUMNS = {'production': 'lossesSupply', 'consumption': 'lossesWithdrawal'}


def build_period_features_approved(kind: str, period: str, *, run_catalog, engine, config, snapshot,
                                   common_fields: Mapping, layout, cancel: QueryCancel,
                                   lease: bool = True):
    if kind not in KINDS:
        raise ValueError(f'Bilinmeyen tür: {kind}')
    if cancel.cancelled:
        raise QueryCancelledError('Sorgu iptal edildi')
    risk = config.risk
    args = (run_catalog, engine, config, snapshot, common_fields)
    hourly = next((src for src in (_Source(t, (period,), *args) for t in APPROVED_TABLES) if src.ok),
                  None) or _Source(APPROVED_TABLES[0], (period,), *args)
    monthly = _Source(('monthly_summary', kind), (period,), *args)
    if not hourly.ok or not monthly.ok:
        return _empty(engine)
    approved = _Source(('approved_meter', 'approved_meter'), (period,), *args)
    value = hourly.column(VALUE_COLUMNS[kind])
    hour = hourly.hour_column()
    eic = hourly.key('eic')
    m_eic = monthly.key('eic')
    if value is None or hour is None or eic is None:
        raise LumError(f'Ekran 5 onaylı saatlik: {VALUE_COLUMNS[kind]}, saat veya EIC bağı bulunamadı')
    if m_eic is None:
        raise LumError(f'Ekran 1 aylık {kind}: EIC bağı bulunamadı')
    other = _Source(('monthly_summary', 'consumption' if kind == 'production' else 'production'),
                    (period,), *args)
    other_eic = other.key('eic') if other.ok else None
    # "not in LÜM" = in neither kind's monthly data (a consumption EIC is not missing from production)
    elsewhere = (f'SELECT {other_eic} AS meter FROM ({other.sql}) AS o WHERE {other_eic} IS NOT NULL'
                 if other_eic is not None else 'SELECT NULL::VARCHAR AS meter WHERE false')
    time = local_time_sql(hour[0], hour[1])
    night = ', '.join(str(int(h)) for h in risk.night_hours)
    solar = ', '.join(_literal(str(v).strip().lower()) for v in risk.solar_source_types) or "''"
    power_name = risk.installed_power if kind == 'production' else risk.contract_power
    source_raw = monthly.raw('source_type') if kind == 'production' else None

    lum = f'''SELECT {m_eic} AS meter,
        max(TRY_CAST({_null(monthly.column(power_name))} AS DOUBLE)) AS power,
        min({_null(monthly.key('vkn'))}) AS vkn, min({_null(monthly.key('facility_group'))}) AS facility_group,
        min(CAST({_null(monthly.key('reading_company'))} AS VARCHAR)) AS reading_company,
        min(CAST({_null(monthly.label('reading_company'))} AS VARCHAR)) AS reading_company_name,
        min(CAST({_null(source_raw)} AS VARCHAR)) AS source_type
      FROM ({monthly.sql}) AS m WHERE {m_eic} IS NOT NULL GROUP BY 1'''

    region_join, region_expr, city_expr = '', 'NULL', 'NULL'
    if approved.ok:
        region_col = approved.column('region')            # informational only (22.12: always TR1)
        city_col = approved.column(risk.city_column) if risk.city_column else None
        a_eic = approved.key('eic')
        if a_eic is not None and (region_col or city_col):
            region_join = (f' LEFT JOIN (SELECT CAST({a_eic} AS VARCHAR) AS k, '
                           f'min(CAST({_null(region_col)} AS VARCHAR)) AS region, '
                           f'min(CAST({_null(city_col)} AS VARCHAR)) AS city '
                           f'FROM ({approved.sql}) AS a WHERE {a_eic} IS NOT NULL GROUP BY 1) AS ae '
                           f'ON ae.k = f.meter')
            region_expr, city_expr = 'ae.region', 'ae.city'

    sql = f'''
WITH h AS (SELECT CAST({eic} AS VARCHAR) AS meter, TRY_CAST({value} AS DOUBLE) * 1000 AS v,
                  hour({time}) AS hh
           FROM ({hourly.sql}) AS src),
l AS ({lum}),
d AS (SELECT h.*, l.power AS pw FROM h LEFT JOIN l USING (meter)
      WHERE h.meter IS NOT NULL AND h.v IS NOT NULL),
a AS (
  SELECT meter, count(*) AS hours, sum(v) AS total_kwh, avg(v) AS avg_kwh, max(v) AS max_kwh,
         min(v) AS min_kwh, coalesce(stddev_samp(v), 0) AS std_kwh,
         avg(CASE WHEN v = 0 THEN 1.0 ELSE 0.0 END) AS zero_all,
         avg(CASE WHEN hh NOT IN ({night}) THEN (CASE WHEN v = 0 THEN 1.0 ELSE 0.0 END) END) AS zero_day,
         count(*) FILTER (WHERE hh IN ({night}) AND v > 0) AS night_hours_positive,
         sum(CASE WHEN hh IN ({night}) THEN v ELSE 0 END) AS night_kwh,
         {power_aggregates(risk)}
  FROM d GROUP BY meter),
f AS (SELECT a.*, l.power, l.vkn, l.facility_group, l.reading_company, l.reading_company_name,
             l.source_type FROM a JOIN l USING (meter)),
unmatched AS (SELECT count(*) AS n FROM a WHERE meter NOT IN (SELECT meter FROM l)
               AND meter NOT IN ({elsewhere}))
SELECT {_literal(kind)} AS kind, f.meter, 'eic' AS meter_key, 'çatı' AS facility_class,
       {_literal(period)} AS period, f.vkn,
       NULLIF(split_part(f.facility_group, '|', 2), '') AS group_no, f.facility_group,
       f.reading_company, f.reading_company_name, f.source_type,
       {region_expr} AS region, {city_expr} AS city,
       f.power AS power_kw, f.hours, f.total_kwh, f.avg_kwh, f.max_kwh, f.min_kwh, f.std_kwh,
       CASE WHEN f.avg_kwh <> 0 THEN f.std_kwh / f.avg_kwh END AS cv,
       CASE WHEN lower(f.source_type) IN ({solar}) THEN f.zero_day ELSE f.zero_all END AS zero_hour_ratio,
       CAST(NULL AS DOUBLE) AS mean_abs_change, f.night_hours_positive,
       CASE WHEN f.total_kwh > 0 THEN f.night_kwh / f.total_kwh ELSE 0 END AS night_share,
       CASE WHEN f.power > 0 THEN f.total_kwh / (f.power * f.hours) END AS capacity_factor,
       CASE WHEN f.power > 0 THEN f.avg_kwh / f.power END AS per_kw_avg,
       CASE WHEN f.power > 0 THEN f.max_kwh / f.power END AS peak_to_power,
       CAST(NULL AS DOUBLE) AS mom_ratio,
       f.over_power_hours, f.over_power_kwh, f.cap_hours,
       (SELECT n FROM unmatched) AS _unmatched
FROM f{region_join}
ORDER BY f.meter'''
    run_ids = tuple(dict.fromkeys(hourly.run_ids + monthly.run_ids + approved.run_ids + other.run_ids))
    with _lease(layout, run_ids, lease):
        table = _arrow(engine, sql, cancel)
        if table.num_rows:
            unmatched = int(table.column('_unmatched')[0].as_py() or 0)
        else:
            # no matched meter: count the approved EICs that have no LÜM row on their own
            count_sql = (f'WITH h AS (SELECT DISTINCT CAST({eic} AS VARCHAR) AS meter FROM ({hourly.sql}) AS src '
                         f'WHERE {eic} IS NOT NULL), l AS ({lum}) '
                         'SELECT count(*) AS n FROM h WHERE meter NOT IN (SELECT meter FROM l) '
                         f'AND meter NOT IN ({elsewhere})')
            unmatched = int(_arrow(engine, count_sql, cancel).column('n')[0].as_py() or 0)
    table = typed_features(table)
    metadata = dict(table.schema.metadata or {})
    metadata[b'lum_unmatched'] = str(unmatched).encode()
    return table.replace_schema_metadata(metadata)
