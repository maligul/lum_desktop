"""Meter-month feature table for the risk analysis (v0.1.49, spec §5).

One row per (kind, meter, period) from Ekran 4 hourly data. Power falls back
to Ekran 1 monthly; region and city come from Ekran 2 of the same period.
Columns are found through the column dictionary bindings (common fields);
only the measure and power column names come from ``[risk]`` settings.
"""
from __future__ import annotations

from contextlib import nullcontext
from typing import Mapping

import pyarrow as pa

from lum_app.analysis.formula import local_time_sql
from lum_app.analysis.sources import build_source, resolve_run_ids
from lum_app.analysis.spec import SourceSpec
from lum_app.analysis.workspace.planner import _parts
from lum_app.errors import LumError, QueryCancelledError
from lum_app.storage.column_discovery import fields_from_manifests
from lum_app.storage.match_check import key_expression
from lum_app.storage.query import QueryCancel, quote_identifier
from lum_app.storage.run_use import run_read_lease

FEATURE_COLUMNS = (
    'kind', 'meter', 'meter_key', 'facility_class', 'period', 'vkn', 'group_no', 'facility_group', 'reading_company',
    'reading_company_name', 'source_type', 'region', 'city', 'power_kw', 'hours', 'total_kwh',
    'avg_kwh', 'max_kwh', 'min_kwh', 'std_kwh', 'cv', 'zero_hour_ratio', 'mean_abs_change',
    'night_hours_positive', 'night_share', 'capacity_factor', 'per_kw_avg', 'peak_to_power',
    'mom_ratio',     # v0.1.51: Ekran 1 month / previous month (filled by add_mom_ratio)
    # v0.1.52: hours above the power / exactly at it (LÜM is clipped at the power, Ekran 5 is raw)
    'over_power_hours', 'over_power_kwh', 'cap_hours',
    # v0.1.53 K10: solar plant vs land plants of its company, per day and hour (filled by add_baseline)
    'baseline_level', 'baseline_corr', 'baseline_ref', 'baseline_scope',
    # v0.1.54: 21 distribution regions (OSB / BÖLGE MÜDÜRLÜĞÜ under the ED of their city); land level
    'distribution_region', 'baseline_land_level',
)
KINDS = ('production', 'consumption')
_INTEGER = ('hours', 'night_hours_positive', 'over_power_hours', 'cap_hours', 'baseline_ref')
_TEXT = ('kind', 'meter', 'meter_key', 'facility_class', 'period', 'vkn', 'group_no', 'facility_group',
         'reading_company', 'reading_company_name', 'source_type', 'region', 'city', 'baseline_scope',
         'distribution_region')
# Final review (v0.1.51): one schema for every month. Without Ekran 2 a month's `city` came out
# of DuckDB as an untyped NULL (int32), which cannot be combined with a month that has cities.
FEATURE_SCHEMA = pa.schema([(c, pa.string() if c in _TEXT else pa.int64() if c in _INTEGER else pa.float64())
                            for c in FEATURE_COLUMNS])


# 22.12 real data: the class follows the value (40Z EIC → çatı, otherwise tesisat no → arazi), like the
# scope filter; the binding that produced the key (uniqueId bound to `eic` without the rule) must not decide.
CLASS_SQL = "CASE WHEN regexp_full_match(upper(f.meter), '40[A-Z][0-9A-Z-]{13}') THEN 'çatı' ELSE 'arazi' END"


def power_aggregates(settings) -> str:
    """SQL aggregates over hourly rows with value ``v`` and the meter's power ``pw`` (kW → kWh/h)."""
    over = f'pw > 0 AND v > pw * (1 + {float(settings.power_over_tolerance)})'
    cap = f'pw > 0 AND v > 0 AND abs(v - pw) <= pw * {float(settings.power_cap_tolerance)}'
    return (f'count(*) FILTER (WHERE {over}) AS over_power_hours, '
            f'coalesce(sum(v - pw) FILTER (WHERE {over}), 0) AS over_power_kwh, '
            f'count(*) FILTER (WHERE {cap}) AS cap_hours')


def typed_features(table: pa.Table) -> pa.Table:
    """The feature table in FEATURE_SCHEMA (metadata kept)."""
    metadata = table.schema.metadata
    for field in FEATURE_SCHEMA:                     # columns filled later (e.g. K10) start empty
        if field.name not in table.column_names:
            table = table.append_column(field.name, pa.nulls(table.num_rows, field.type))
    table = table.select(list(FEATURE_COLUMNS)).cast(FEATURE_SCHEMA)
    return table.replace_schema_metadata(metadata) if metadata else table


class _Source:
    def __init__(self, table, period_list, run_catalog, engine, config, snapshot, common_fields):
        self.table = table
        self.snapshot, self.common_fields = snapshot, common_fields
        spec = SourceSpec('dataset', table[0], table[1], tuple(period_list))
        try:
            self.run_ids = resolve_run_ids(spec, run_catalog)
            self.sql, _ = build_source(spec, run_catalog, engine, config)
        except LumError:
            self.run_ids, self.sql = (), None
        self.columns: dict[str, str] = {}
        for period in period_list:
            self.columns.update(fields_from_manifests(
                run_catalog.list_runs(group=table[0], period=period), table[1]))

    @property
    def ok(self) -> bool:
        return self.sql is not None

    def key(self, field_key: str) -> str | None:
        field = self.common_fields.get(field_key)
        parts = _parts(self.snapshot, self.table, field_key, self.common_fields)
        if field is None or len(parts) < len(field.parts):
            return None
        if any(column not in self.columns for _p, column, _r in parts):
            return None
        return key_expression(parts, self.columns)

    def column(self, name: str) -> str | None:
        return quote_identifier(name) if name in self.columns else None

    def raw(self, field_key: str) -> str | None:
        parts = _parts(self.snapshot, self.table, field_key, self.common_fields)
        if len(parts) == 1 and parts[0][1] in self.columns:
            return f'trim({quote_identifier(parts[0][1])})'
        return None

    def label(self, field_key: str) -> str | None:
        entries = self.snapshot.get('entries', {}).get(self.table[0], {}).get(self.table[1], {})
        for column, entry in entries.items():
            if entry.get('label_for') == field_key and column in self.columns:
                return quote_identifier(column)
        return None

    def hour_column(self) -> tuple[str, str] | None:
        for _p, column, _r in _parts(self.snapshot, self.table, 'hour', self.common_fields):
            if column in self.columns:
                return quote_identifier(column), self.columns[column]
        return None


def _null(expression: str | None) -> str:
    return expression if expression is not None else 'NULL'


def _literal(text) -> str:
    return "'" + str(text).replace("'", "''") + "'"


def _arrow(engine, sql: str, cancel: QueryCancel | None, tables: Mapping | None = None):
    if cancel is not None and cancel.cancelled:
        raise QueryCancelledError('Sorgu iptal edildi')
    with engine.connect() as connection:
        for name, table in (tables or {}).items():
            connection.register(name, table)
        if cancel is not None:
            cancel.attach(connection)
        try:
            result = connection.execute(sql)
            to_table = getattr(result, 'to_arrow_table', None) or result.fetch_arrow_table
            return to_table()
        except Exception as exc:
            if cancel is not None and cancel.cancelled:
                raise QueryCancelledError('Sorgu iptal edildi') from exc
            raise
        finally:
            if cancel is not None:
                cancel.detach()


def _empty(engine=None):
    return FEATURE_SCHEMA.empty_table()


def _meter(source: _Source) -> tuple[str, str]:
    """Meter key: EIC, else Sayaç ID, else the production uniqueId itself.

    23.12 (real data): a land plant carries only its tesisat no in uniqueId — Sayaç ID and EIC
    come empty — so without the last fallback its rows got a NULL key and were dropped.
    """
    eic, meter_id = source.key('eic'), source.key('meter_id')
    unique = source.column('uniqueId')
    unique_sql = f"NULLIF(trim(CAST({unique} AS VARCHAR)), '')" if unique else 'NULL'
    meter = f'coalesce({_null(eic)}, CAST({_null(meter_id)} AS VARCHAR), {unique_sql})'
    meter_key = (f"CASE WHEN {_null(eic)} IS NOT NULL THEN 'eic' "
                 f"WHEN {_null(meter_id)} IS NOT NULL THEN 'meter_id' "
                 f"WHEN {unique_sql} IS NOT NULL THEN 'unique_id' END")
    return meter, meter_key


def _lease(layout, run_ids, lease: bool):
    # Read-only diagnosis passes lease=False: a lease is a file in the shared root.
    return run_read_lease(layout, run_ids) if lease else nullcontext()


def build_period_features(kind: str, period: str, *, run_catalog, engine, config, snapshot,
                          common_fields: Mapping, layout, cancel: QueryCancel, lease: bool = True):
    if kind not in KINDS:
        raise ValueError(f'Bilinmeyen tür: {kind}')
    if cancel.cancelled:
        raise QueryCancelledError('Sorgu iptal edildi')
    risk = config.risk
    args = (run_catalog, engine, config, snapshot, common_fields)
    hourly = _Source(('hourly_detail', kind), (period,), *args)
    if not hourly.ok:
        return _empty(engine)
    monthly = _Source(('monthly_summary', kind), (period,), *args)
    approved = _Source(('approved_meter', 'approved_meter'), (period,), *args)
    value_name = risk.production_value if kind == 'production' else risk.consumption_value
    power_name = risk.installed_power if kind == 'production' else risk.contract_power
    value = hourly.column(value_name)
    hour = hourly.hour_column()
    if value is None or hour is None:
        raise LumError(f'Ekran 4 {kind}: değer sütunu ({value_name}) veya saat bağı bulunamadı')
    meter, meter_key = _meter(hourly)
    time = local_time_sql(hour[0], hour[1])
    night = ', '.join(str(int(h)) for h in risk.night_hours)
    solar = ', '.join(_literal(str(v).strip().lower()) for v in risk.solar_source_types) or "''"
    facility_group = hourly.key('facility_group')
    hourly_power = hourly.column(power_name)
    # Source type as written in the data ('Güneş'), not the normalized join key.
    source_raw = hourly.raw('source_type') if kind == 'production' else None

    rows = f'''SELECT {meter} AS meter, {meter_key} AS meter_key,
        {_null(hourly.key('vkn'))} AS vkn, {_null(facility_group)} AS facility_group,
        CAST({_null(hourly.key('reading_company'))} AS VARCHAR) AS reading_company,
        CAST({_null(hourly.label('reading_company'))} AS VARCHAR) AS reading_company_name,
        CAST({_null(source_raw)} AS VARCHAR) AS source_raw,
        TRY_CAST({_null(hourly_power)} AS DOUBLE) AS power,
        TRY_CAST({value} AS DOUBLE) AS v, hour({time}) AS hh
      FROM ({hourly.sql}) AS src'''

    monthly_join = ''
    power_expr = 'f.power'
    monthly_power = 'SELECT NULL::VARCHAR AS meter, NULL::DOUBLE AS power WHERE false'
    if monthly.ok:
        m_meter, _ = _meter(monthly)
        m_power = monthly.column(power_name)
        if m_power is not None:
            monthly_power = (f'SELECT {m_meter} AS meter, max(TRY_CAST({m_power} AS DOUBLE)) AS power '
                             f'FROM ({monthly.sql}) AS m GROUP BY 1')
            monthly_join = ' LEFT JOIN mp ON mp.meter = f.meter'
            power_expr = 'coalesce(f.power, mp.power)'

    region_join = ''
    region_expr = city_expr = 'NULL'
    if approved.ok:
        region_col = approved.column('region')            # informational only (22.12: always TR1)
        city_col = approved.column(risk.city_column) if risk.city_column else None
        a_eic, a_meter = approved.key('eic'), approved.key('meter_id')
        if region_col or city_col:
            joins = []
            for alias, key in (('ae', a_eic), ('am', a_meter)):
                if key is None:
                    continue
                region_join += (
                    f' LEFT JOIN (SELECT CAST({key} AS VARCHAR) AS k, '
                    f'min(CAST({_null(region_col)} AS VARCHAR)) AS region, '
                    f'min(CAST({_null(city_col)} AS VARCHAR)) AS city '
                    f'FROM ({approved.sql}) AS a WHERE {key} IS NOT NULL GROUP BY 1) AS {alias} '
                    f'ON {alias}.k = f.meter')
                joins.append(alias)
            if joins:
                region_expr = f'coalesce({", ".join(a + ".region" for a in joins)})'
                city_expr = f'coalesce({", ".join(a + ".city" for a in joins)})'

    sql = f'''
WITH h AS ({rows}),
-- No window function here: a lag() over ~66 M hourly rows a month must sort and hold
-- them all in memory (21.12: diagnose did not finish in 2 h). Plain hash aggregation only.
mp AS ({monthly_power}),
d AS (SELECT h.*, coalesce(h.power, mp.power) AS pw
      FROM h LEFT JOIN mp ON mp.meter = h.meter WHERE h.meter IS NOT NULL AND h.v IS NOT NULL),
f AS (
  SELECT meter, any_value(meter_key) AS meter_key, any_value(vkn) AS vkn,
         any_value(facility_group) AS facility_group, any_value(reading_company) AS reading_company,
         any_value(reading_company_name) AS reading_company_name,
         any_value(source_raw) AS source_type, max(power) AS power,
         count(*) AS hours, sum(v) AS total_kwh, avg(v) AS avg_kwh, max(v) AS max_kwh,
         min(v) AS min_kwh, coalesce(stddev_samp(v), 0) AS std_kwh,
         avg(CASE WHEN v = 0 THEN 1.0 ELSE 0.0 END) AS zero_all,
         avg(CASE WHEN hh NOT IN ({night}) THEN (CASE WHEN v = 0 THEN 1.0 ELSE 0.0 END) END) AS zero_day,
         CAST(NULL AS DOUBLE) AS mean_abs_change,
         count(*) FILTER (WHERE hh IN ({night}) AND v > 0) AS night_hours_positive,
         sum(CASE WHEN hh IN ({night}) THEN v ELSE 0 END) AS night_kwh,
         {power_aggregates(risk)}
  FROM d GROUP BY meter)
SELECT {_literal(kind)} AS kind, f.meter, f.meter_key,
       {CLASS_SQL if kind == 'production' else 'CAST(NULL AS VARCHAR)'}
           AS facility_class,
       {_literal(period)} AS period, f.vkn,
       NULLIF(split_part(f.facility_group, '|', 2), '') AS group_no, f.facility_group,
       f.reading_company, f.reading_company_name, f.source_type,
       {region_expr} AS region, {city_expr} AS city,
       {power_expr} AS power_kw, f.hours, f.total_kwh, f.avg_kwh, f.max_kwh, f.min_kwh, f.std_kwh,
       CASE WHEN f.avg_kwh <> 0 THEN f.std_kwh / f.avg_kwh END AS cv,
       CASE WHEN lower(f.source_type) IN ({solar}) THEN f.zero_day ELSE f.zero_all END
           AS zero_hour_ratio,
       f.mean_abs_change, f.night_hours_positive,
       CASE WHEN f.total_kwh > 0 THEN f.night_kwh / f.total_kwh ELSE 0 END AS night_share,
       CASE WHEN {power_expr} > 0 THEN f.total_kwh / ({power_expr} * f.hours) END AS capacity_factor,
       CASE WHEN {power_expr} > 0 THEN f.avg_kwh / {power_expr} END AS per_kw_avg,
       CASE WHEN {power_expr} > 0 THEN f.max_kwh / {power_expr} END AS peak_to_power,
       CAST(NULL AS DOUBLE) AS mom_ratio,
       f.over_power_hours, f.over_power_kwh, f.cap_hours
FROM f{monthly_join}{region_join}
ORDER BY f.meter'''
    run_ids = tuple(dict.fromkeys(hourly.run_ids + monthly.run_ids + approved.run_ids))
    with _lease(layout, run_ids, lease):
        return typed_features(_arrow(engine, sql, cancel))


def monthly_totals(kind: str, periods, *, run_catalog, engine, config, snapshot,
                   common_fields: Mapping, layout, cancel: QueryCancel | None = None, lease: bool = True):
    """(kind, meter, period, total_kwh, reading_company, facility_group) from Ekran 1 monthly."""
    risk = config.risk
    # Only months that were fetched: the source builder rejects a set with a missing month.
    periods = tuple(p for p in periods
                    if run_catalog.list_runs(group='monthly_summary', period=p))
    source = _Source(('monthly_summary', kind), periods, run_catalog, engine, config, snapshot,
                     common_fields)
    value = source.column(risk.production_value if kind == 'production' else risk.consumption_value)
    period = source.key('period_month')
    if not periods or not source.ok or value is None or period is None:
        return _arrow(engine, "SELECT NULL::VARCHAR AS kind, NULL::VARCHAR AS meter, "
                              "NULL::VARCHAR AS period, NULL::DOUBLE AS total_kwh, "
                              "NULL::VARCHAR AS reading_company, NULL::VARCHAR AS facility_group "
                              "WHERE false", None)
    meter, _ = _meter(source)
    sql = (f'SELECT {_literal(kind)} AS kind, {meter} AS meter, CAST({period} AS VARCHAR) AS period, '
           f'sum(TRY_CAST({value} AS DOUBLE)) AS total_kwh, '
           f"min(CAST({_null(source.key('reading_company'))} AS VARCHAR)) AS reading_company, "
           f"min(CAST({_null(source.key('facility_group'))} AS VARCHAR)) AS facility_group "
           f'FROM ({source.sql}) AS m WHERE {meter} IS NOT NULL GROUP BY 1, 2, 3 ORDER BY 2, 3')
    with _lease(layout, source.run_ids, lease):
        return _arrow(engine, sql, cancel)


def add_mom_ratio(engine, features: pa.Table, monthly: pa.Table) -> pa.Table:
    """Fill ``mom_ratio`` = Ekran 1 total of the month / total of the previous month.

    NULL when either month is missing from ``monthly`` or the previous total is not positive.
    """
    if features is None or not features.num_rows:
        return features
    from lum_app.risk.checks import _query
    others = ', '.join(f'f.{quote_identifier(c)}' for c in FEATURE_COLUMNS if c != 'mom_ratio')
    sql = f'''
WITH m AS (SELECT kind, meter, period, sum(total_kwh) AS total FROM monthly GROUP BY 1, 2, 3)
SELECT {others},
       CASE WHEN p.total > 0 THEN c.total / p.total END AS mom_ratio
FROM features f
LEFT JOIN m c ON c.kind = f.kind AND c.meter = f.meter AND c.period = f.period
LEFT JOIN m p ON p.kind = f.kind AND p.meter = f.meter
             AND p.period = strftime(strptime(f.period || '-01', '%Y-%m-%d') - INTERVAL 1 MONTH, '%Y-%m')
ORDER BY f.kind, f.period, f.meter'''
    table = _query(engine, {'features': features, 'monthly': monthly}, sql)
    return typed_features(table)


def add_baseline(engine, features: pa.Table, baseline: pa.Table) -> pa.Table:
    """Fill the K10 columns from ``solar_baseline`` rows (kind, meter, period)."""
    if features is None or not features.num_rows or baseline is None or not baseline.num_rows:
        return features
    from lum_app.risk.checks import _query
    filled = ('baseline_level', 'baseline_corr', 'baseline_ref', 'baseline_scope', 'baseline_land_level')
    others = ', '.join(f'f.{quote_identifier(c)}' for c in FEATURE_COLUMNS if c not in filled)
    sql = (f'SELECT {others}, b.baseline_level, b.baseline_corr, b.baseline_ref, b.baseline_scope, '
           'b.baseline_land_level '
           'FROM features f LEFT JOIN baseline b ON b.kind = f.kind AND b.meter = f.meter AND b.period = f.period '
           'ORDER BY f.kind, f.period, f.meter')
    return typed_features(_query(engine, {'features': features.select(
        [c for c in FEATURE_COLUMNS if c not in filled]), 'baseline': baseline}, sql))


def night_points(period: str, meters, *, run_catalog, engine, config, snapshot, common_fields: Mapping,
                 layout, cancel: QueryCancel | None = None):
    """Night hours with output for the given production meters (Excel 'Saatlik Anomaliler')."""
    meters = sorted({str(m) for m in meters})
    empty_sql = ("SELECT NULL::VARCHAR AS meter, NULL::VARCHAR AS period, NULL::VARCHAR AS time, "
                 "NULL::DOUBLE AS kwh WHERE false")
    hourly = _Source(('hourly_detail', 'production'), (period,), run_catalog, engine, config, snapshot,
                     common_fields)
    value = hourly.column(config.risk.production_value) if hourly.ok else None
    hour = hourly.hour_column() if hourly.ok else None
    if not meters or value is None or hour is None:
        return _arrow(engine, empty_sql, None)
    meter, _ = _meter(hourly)
    time = local_time_sql(hour[0], hour[1])
    night = ', '.join(str(int(h)) for h in config.risk.night_hours)
    # v0.1.55.post1: thousands of meters in an IN (...) list took minutes per month
    # (DuckDB 1.5: 3000 literals over 30M rows = 64 s); a semi-join on a registered table = 0.2 s.
    wanted = pa.table({'meter': pa.array(meters, pa.string())})
    sql = (f'SELECT {meter} AS meter, {_literal(period)} AS period, '
           f"strftime({time}, '%Y-%m-%d %H:%M') AS time, TRY_CAST({value} AS DOUBLE) AS kwh "
           f'FROM ({hourly.sql}) AS src WHERE {meter} IN (SELECT meter FROM risk_wanted_meters) AND hour({time}) IN ({night}) '
           f'AND TRY_CAST({value} AS DOUBLE) > 0 ORDER BY 1, 3')
    with run_read_lease(layout, hourly.run_ids):
        return _arrow(engine, sql, cancel, {'risk_wanted_meters': wanted})
