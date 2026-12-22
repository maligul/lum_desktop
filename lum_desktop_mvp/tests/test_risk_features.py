"""v0.1.49 T2: meter-month feature table from Ekran 4 (+ Ekran 1 power, Ekran 2 region)."""
import threading

import pytest

from lum_app.config import AppConfig
from lum_app.errors import QueryCancelledError
from lum_app.etl.run_store import RunStore
from lum_app.paths import RootLayout
from lum_app.risk.features import FEATURE_COLUMNS, build_period_features, monthly_totals
from lum_app.storage import catalog as catalog_module
from lum_app.storage.catalog import RunCatalog
from lum_app.storage.common_fields import DEFAULT_FIELDS
from lum_app.storage.dictionary_proposals import proposal_for
from lum_app.storage.query import QueryCancel, QueryEngine

FIELDS = {f.key: f for f in DEFAULT_FIELDS}
TABLES = [('hourly_detail', 'production'), ('hourly_detail', 'consumption'),
          ('monthly_summary', 'production'), ('monthly_summary', 'consumption'),
          ('approved_meter', 'approved_meter')]
A, C = '40Z000000000001A', '40Z000000000003C'


def _snapshot():
    entries = {}
    for group, dataset in TABLES:
        entries.setdefault(group, {})[dataset] = {
            column: proposal_for(group, dataset, column)
            for column in _columns(group, dataset)}
    return {'entries': entries}


def _columns(group, dataset):
    from lum_app.storage.dictionary_proposals import PROPOSALS
    return list(PROPOSALS[group][dataset])


def _run(layout, group, dataset, rows, period='2026-11'):
    store = RunStore(layout, group, period)
    store.commit_batch({dataset: [{'_lum_source_id': 's', **r} for r in rows]},
                       [{'dataset': dataset, 'source_id': 's', 'status': 'success'}], batch_name='b')
    store.finish()


def _ts(day, hour):
    return f'2026-11-{day:02d}T{hour:02d}:00:00+03:00'


def _common(meter_id, unique, source, power):
    return {'meterReadingCompanyId': 10, 'meterReadingCompany': 'Alfa', 'taxNo': '0123456789',
            'groupNo': 1, 'meterId': meter_id, 'uniqueId': unique, 'sourceType': source,
            'installedPower': power}


@pytest.fixture
def env(tmp_path):
    catalog_module.reset_manifest_cache()
    layout = RootLayout(tmp_path / 'root')
    layout.ensure()
    production = []
    for day in (1, 2):
        for hour in range(24):
            value_a = 5.0 if 6 <= hour <= 18 else (1.0 if (day, hour) == (1, 22) else 0.0)
            production.append({**_common(1, A, 'Güneş', 10.0), 'effectiveDate': _ts(day, hour),
                               'supply': value_a, 'withdrawal': 0.0})
            production.append({**_common(77, '1234567', 'Rüzgar', None), 'effectiveDate': _ts(day, hour),
                               'supply': 2.0, 'withdrawal': 0.0})
    _run(layout, 'hourly_detail', 'production', production)
    _run(layout, 'hourly_detail', 'consumption', [
        {'meterReadingCompanyId': 10, 'taxNo': '0123456789', 'groupNo': 2, 'eic': C,
         'facilityContractPower': 100.0, 'effectiveDate': _ts(1, h), 'withdrawal': 10.0}
        for h in range(24)])
    _run(layout, 'monthly_summary', 'production', [
        {**_common(1, A, 'Güneş', 10.0), 'supply': 131.0},
        {**_common(77, '1234567', 'Rüzgar', 20.0), 'supply': 96.0}])
    _run(layout, 'monthly_summary', 'production', [
        {**_common(1, A, 'Güneş', 10.0), 'supply': 40.0}], period='2026-10')
    _run(layout, 'approved_meter', 'approved_meter', [
        {'meterId': '1', 'meterEic': A, 'region': 'Ege', 'city.value': 'İzmir'}])
    return dict(run_catalog=RunCatalog(layout), engine=QueryEngine(threads=1), config=AppConfig(),
                snapshot=_snapshot(), common_fields=FIELDS, layout=layout)


def _rows(table):
    rows = table.to_pylist()
    return {r['meter']: r for r in rows}


def test_schema(env):
    table = build_period_features('production', '2026-11', cancel=QueryCancel(), **env)
    assert tuple(table.column_names) == FEATURE_COLUMNS


def test_hourly_stats_per_meter(env):
    rows = _rows(build_period_features('production', '2026-11', cancel=QueryCancel(), **env))
    a = rows[A]
    assert (a['hours'], a['total_kwh'], a['max_kwh'], a['min_kwh']) == (48, 131.0, 5.0, 0.0)
    assert a['avg_kwh'] == pytest.approx(131 / 48)
    assert a['cv'] == pytest.approx(a['std_kwh'] / a['avg_kwh'])
    assert a['zero_hour_ratio'] == pytest.approx(8 / 34)          # solar: day hours only
    b = rows['77']
    assert (b['std_kwh'], b['zero_hour_ratio']) == (0.0, 0.0)
    # 21.12: no window function (it held every hourly row in memory); filled in v0.1.50 if needed
    assert b['mean_abs_change'] is None


def test_night_hours_and_share(env):
    a = _rows(build_period_features('production', '2026-11', cancel=QueryCancel(), **env))[A]
    assert a['night_hours_positive'] == 1
    assert a['night_share'] == pytest.approx(1 / 131)


def test_capacity_factor_and_per_kw(env):
    rows = _rows(build_period_features('production', '2026-11', cancel=QueryCancel(), **env))
    assert rows[A]['capacity_factor'] == pytest.approx(131 / (10 * 48))
    assert rows[A]['per_kw_avg'] == pytest.approx(131 / 48 / 10)
    assert rows['77']['power_kw'] == 20.0                            # from Ekran 1 monthly
    assert rows['77']['capacity_factor'] == pytest.approx(0.1)


def test_consumption_uses_contract_power(env):
    c = _rows(build_period_features('consumption', '2026-11', cancel=QueryCancel(), **env))[C]
    assert (c['power_kw'], c['per_kw_avg'], c['peak_to_power'], c['source_type']) == (100.0, 0.1, 0.1, None)


def test_region_join_and_missing_region(env):
    """[RF-5]"""
    rows = _rows(build_period_features('production', '2026-11', cancel=QueryCancel(), **env))
    assert (rows[A]['region'], rows[A]['city']) == ('Ege', 'İzmir')
    assert rows['77']['region'] is None and rows['77']['hours'] == 48


def test_meter_key_eic_else_meter_id(env):
    rows = _rows(build_period_features('production', '2026-11', cancel=QueryCancel(), **env))
    assert rows[A]['meter_key'] == 'eic' and rows['77']['meter_key'] == 'meter_id'
    assert (rows[A]['reading_company'], rows[A]['reading_company_name']) == ('10', 'Alfa')
    assert (rows[A]['vkn'], rows[A]['group_no'], rows[A]['facility_group']) == (
        '0123456789', '1', '0123456789|1')
    assert rows[A]['source_type'] == 'Güneş'


def test_monthly_totals(env):
    table = monthly_totals('production', ('2026-10', '2026-11'), **env)
    rows = sorted((r['meter'], r['period'], r['total_kwh']) for r in table.to_pylist())
    assert rows == [(A, '2026-10', 40.0), (A, '2026-11', 131.0), ('77', '2026-11', 96.0)]


def test_cancel_raises(env):
    cancel = QueryCancel()
    cancel.cancel()
    with pytest.raises(QueryCancelledError):
        build_period_features('production', '2026-11', cancel=cancel, **env)


def test_monthly_totals_skips_unfetched_months(env):
    table = monthly_totals('production', ('2025-11', '2026-10', '2026-11'), **env)
    assert table.num_rows == 3 and table.schema.field('kind').type == 'string'
    empty = monthly_totals('consumption', ('2025-01',), **env)
    assert empty.num_rows == 0 and empty.schema.field('meter').type == 'string'


def test_latest_per_source_does_not_materialize_the_month(tmp_path):
    """21.12: the CTE was materialized → a whole hourly month (all columns) held in memory."""
    import duckdb
    from lum_app.storage.query import QueryEngine
    path = tmp_path / 'h.parquet'
    duckdb.sql(f"COPY (SELECT 's' AS _lum_source_id, TIMESTAMP '2026-12-01' AS _lum_extracted_at, "
               f"1 AS v) TO '{path}'")
    engine = QueryEngine(threads=1)
    sql = engine.latest_per_source(f"SELECT * FROM read_parquet('{path}')")
    with engine.connect() as connection:
        plan = '\n'.join(row[1] for row in connection.execute(f'EXPLAIN SELECT sum(v) FROM ({sql})').fetchall())
        assert connection.execute(f'SELECT sum(v) FROM ({sql})').fetchone()[0] == 1
    assert 'CTE_SCAN' not in plan.upper()


def test_facility_class_column(env):
    rows = _rows(build_period_features('production', '2026-11', cancel=QueryCancel(), **env))
    assert (rows[A]['facility_class'], rows['77']['facility_class']) == ('çatı', 'arazi')
    c = _rows(build_period_features('consumption', '2026-11', cancel=QueryCancel(), **env))[C]
    assert c['facility_class'] is None


# ------------------------------------------------------------------ v0.1.52 T2

def test_over_and_cap_hours(env):
    """Hours above the power (over) and exactly at it (cap = trace of LÜM clipping)."""
    production = []
    for day in (1, 2):
        for hour in range(24):
            value_a = 5.0 if 6 <= hour <= 18 else 0.0
            if day == 1 and hour in (11, 12, 13):
                value_a = 10.0                                   # at the 10 kW ceiling
            if (day, hour) == (2, 12):
                value_a = 12.0                                   # 2 kWh above
            if (day, hour) == (2, 13):
                value_a = 10.1                                   # 1 %: neither over nor cap
            production.append({**_common(1, A, 'Güneş', 10.0), 'effectiveDate': _ts(day, hour),
                               'supply': value_a, 'withdrawal': 0.0})
            production.append({**_common(77, '1234567', 'Rüzgar', None), 'effectiveDate': _ts(day, hour),
                               'supply': 2.0, 'withdrawal': 0.0})
    _run(env['layout'], 'hourly_detail', 'production', production)
    catalog_module.reset_manifest_cache()
    rows = _rows(build_period_features('production', '2026-11', cancel=QueryCancel(), **env))
    a = rows[A]
    assert (a['over_power_hours'], a['cap_hours']) == (1, 3)
    assert a['over_power_kwh'] == pytest.approx(2.0)
    assert (rows['77']['over_power_hours'], rows['77']['cap_hours']) == (0, 0)   # power 20 from Ekran 1
    c = _rows(build_period_features('consumption', '2026-11', cancel=QueryCancel(), **env))[C]
    assert (c['over_power_hours'], c['over_power_kwh'], c['cap_hours']) == (0, 0.0, 0)


def test_class_from_value_pattern_not_binding(env):
    """22.12 real data: uniqueId bound to `eic` without the rule → every plant looked 'çatı'.
    The class follows the value (40Z EIC pattern), as the scope filter does."""
    entry = env['snapshot']['entries']['hourly_detail']['production']['uniqueId']
    entry['bindings'] = [{'field': 'eic', 'part': 0, 'rule': ''}]       # no EIC rule
    rows = _rows(build_period_features('production', '2026-11', cancel=QueryCancel(), **env))
    assert rows[A]['facility_class'] == 'çatı'
    assert rows['1234567']['facility_class'] == 'arazi'


def test_land_plant_keyed_by_installation_no(env):
    """23.12: a land plant has only a tesisat no in uniqueId (Sayaç ID and EIC empty) — it was dropped
    because the meter key came out NULL. It is keyed by the tesisat no and classed 'arazi'."""
    production = []
    for hour in range(24):
        value = 3.0 if 8 <= hour <= 16 else 0.0
        production.append({**_common(1, A, 'Güneş', 10.0), 'effectiveDate': _ts(1, hour),
                           'supply': value, 'withdrawal': 0.0})
        production.append({**_common(None, 'TN-998877', 'Güneş', 50.0), 'effectiveDate': _ts(1, hour),
                           'supply': value * 4, 'withdrawal': 0.0})
    _run(env['layout'], 'hourly_detail', 'production', production)
    catalog_module.reset_manifest_cache()
    rows = _rows(build_period_features('production', '2026-11', cancel=QueryCancel(), **env))
    assert 'TN-998877' in rows
    land = rows['TN-998877']
    assert land['facility_class'] == 'arazi' and land['meter_key'] == 'unique_id'
    assert land['power_kw'] == 50.0 and land['hours'] == 24
