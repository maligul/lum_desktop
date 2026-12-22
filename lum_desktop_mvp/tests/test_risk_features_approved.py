"""v0.1.50 T5: risk features from approved hourly data (Ekran 5), power and descriptors from LÜM."""
import threading

import pytest

from lum_app.risk.features import FEATURE_COLUMNS
from lum_app.risk.features_approved import build_period_features_approved
from lum_app.risk.run import RiskContext, load_table, run_risk
from lum_app.storage import catalog as catalog_module
from lum_app.storage.catalog import RunCatalog
from lum_app.storage.query import QueryCancel
from test_risk_features import A, C, _run, _ts, env as base_env  # noqa: F401

X = '40Z000000000099X'


@pytest.fixture
def env(base_env):
    layout = base_env['layout']
    hourly = []
    for hour in range(24):
        hourly.append({'meterId': 1, 'meterEic': A, 'effectiveDate': _ts(1, hour),
                       'lossesSupply': 0.004 if 8 <= hour <= 16 else 0.0, 'lossesWithdrawal': 0.001})
        hourly.append({'meterId': 3, 'meterEic': C, 'effectiveDate': _ts(1, hour),
                       'lossesSupply': 0.0, 'lossesWithdrawal': 0.010})
        hourly.append({'meterId': 9, 'meterEic': X, 'effectiveDate': _ts(1, hour),
                       'lossesSupply': 0.5, 'lossesWithdrawal': 0.5})
    _run(layout, 'approved_meter_hourly_other', 'meter_hourly', hourly)     # the current Ekran 5 group
    _run(layout, 'monthly_summary', 'consumption', [
        {'meterId': 3, 'eic': C, 'meterReadingCompanyId': 20, 'taxNo': '0999999999', 'groupNo': 4,
         'facilityContractPower': 50.0, 'withdrawal': 240.0},
        {'meterId': 1, 'eic': A, 'meterReadingCompanyId': 10, 'taxNo': '0123456789', 'groupNo': 1,
         'facilityContractPower': 8.0, 'withdrawal': 24.0}])
    catalog_module.reset_manifest_cache()
    from lum_app.storage.dictionary_proposals import PROPOSALS, proposal_for
    tables = {group: {'meter_hourly': {column: proposal_for(group, 'meter_hourly', column)
                                       for column in PROPOSALS[group]['meter_hourly']}}
              for group in ('approved_meter_hourly', 'approved_meter_hourly_other')}
    snapshot = {'entries': {**base_env['snapshot']['entries'], **tables}}
    return {**base_env, 'run_catalog': RunCatalog(layout), 'snapshot': snapshot}


def _rows(table):
    return {r['meter']: r for r in table.to_pylist()}


def test_approved_values_converted_to_kwh(env):
    table = build_period_features_approved('production', '2026-11', cancel=QueryCancel(), **env)
    assert tuple(table.column_names) == FEATURE_COLUMNS
    a = _rows(table)[A]
    assert (a['hours'], a['total_kwh'], a['max_kwh']) == (24, pytest.approx(36.0), pytest.approx(4.0))
    assert (a['meter_key'], a['facility_class']) == ('eic', 'çatı')


def test_power_and_descriptors_from_lum_by_eic(env):
    a = _rows(build_period_features_approved('production', '2026-11', cancel=QueryCancel(), **env))[A]
    assert (a['power_kw'], a['source_type'], a['reading_company'], a['vkn']) == (10.0, 'Güneş', '10', '0123456789')
    assert a['capacity_factor'] == pytest.approx(36.0 / (10.0 * 24))
    assert (a['region'], a['city']) == ('Ege', 'İzmir')


def test_meter_in_both_kinds(env):
    production = _rows(build_period_features_approved('production', '2026-11', cancel=QueryCancel(), **env))
    consumption = _rows(build_period_features_approved('consumption', '2026-11', cancel=QueryCancel(), **env))
    assert A in production and A in consumption and C in consumption and C not in production
    assert consumption[A]['total_kwh'] == pytest.approx(24.0) and consumption[A]['power_kw'] == 8.0
    assert consumption[C]['per_kw_avg'] == pytest.approx(10.0 / 50.0)


def test_meters_without_lum_row_dropped_and_counted(env):
    table = build_period_features_approved('production', '2026-11', cancel=QueryCancel(), **env)
    assert X not in _rows(table)
    assert table.schema.metadata[b'lum_unmatched'] == b'1'


def test_run_records_source(env, tmp_path):
    run = run_risk(('production',), ('2026-11',), context=RiskContext(**env), cache_dir=tmp_path,
                   cancel=QueryCancel(), stop_flag=threading.Event(), progress=lambda *a: None,
                   mirror=None, source='approved', scope='land')
    assert (run.source, run.scope) == ('approved', 'roof')                 # approved forces rooftop
    assert {r['meter'] for r in load_table(tmp_path, run.result_id, 'risk').to_pylist()} == {A}
    assert run.skips.get('onaylı_lümde_yok', {}).get('production') == 1


def test_legacy_group_used_when_current_has_no_run(base_env):
    from lum_app.storage.dictionary_proposals import PROPOSALS, proposal_for
    layout = base_env['layout']
    _run(layout, 'approved_meter_hourly', 'meter_hourly', [
        {'meterId': 1, 'meterEic': A, 'effectiveDate': _ts(1, 10), 'lossesSupply': 0.002,
         'lossesWithdrawal': 0.0}])
    catalog_module.reset_manifest_cache()
    tables = {'approved_meter_hourly': {'meter_hourly': {
        c: proposal_for('approved_meter_hourly', 'meter_hourly', c)
        for c in PROPOSALS['approved_meter_hourly']['meter_hourly']}}}
    env = {**base_env, 'run_catalog': RunCatalog(layout),
           'snapshot': {'entries': {**base_env['snapshot']['entries'], **tables}}}
    a = _rows(build_period_features_approved('production', '2026-11', cancel=QueryCancel(), **env))[A]
    assert a['total_kwh'] == pytest.approx(2.0)


def test_approved_over_power(env):
    """Ekran 5 is raw (not clipped): hours above the LÜM installed power are counted."""
    hourly = []
    for hour in range(24):
        supply = 0.012 if hour == 12 else 0.010 if hour == 13 else 0.004 if 8 <= hour <= 16 else 0.0
        hourly.append({'meterId': 1, 'meterEic': A, 'effectiveDate': _ts(1, hour),
                       'lossesSupply': supply, 'lossesWithdrawal': 0.001})
    _run(env['layout'], 'approved_meter_hourly_other', 'meter_hourly', hourly)
    catalog_module.reset_manifest_cache()
    a = _rows(build_period_features_approved('production', '2026-11', cancel=QueryCancel(),
                                             **{**env, 'run_catalog': RunCatalog(env['layout'])}))[A]
    assert (a['over_power_hours'], a['cap_hours']) == (1, 1)
    assert a['over_power_kwh'] == pytest.approx(2.0)
