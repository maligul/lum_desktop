"""v0.1.53 T2: K10 solar baseline — land (arazi) plants of the reading company, per day and hour."""
import pyarrow as pa
import pytest
from test_risk_features import _run, _ts, env  # noqa: F401

from lum_app.config import RiskConfig
from lum_app.risk.baseline import BASELINE_COLUMNS, baseline_summary, solar_baseline
from lum_app.risk.checks import CHECKS, FINDING_COLUMNS
from lum_app.risk.features import add_baseline, build_period_features
from lum_app.storage import catalog as catalog_module
from lum_app.storage.query import QueryCancel

PROFILE = {8: 0.1, 9: 0.3, 10: 0.5, 11: 0.7, 12: 0.8, 13: 0.7, 14: 0.5, 15: 0.3, 16: 0.1}


def _plant(meter_id, unique, company, profile, factor=1.0, power=10.0):
    rows = []
    for day in (1, 2):
        for hour in range(24):
            rows.append({'meterReadingCompanyId': company, 'meterReadingCompany': f'Kurum {company}',
                         'taxNo': '1', 'groupNo': 1, 'meterId': meter_id, 'uniqueId': unique,
                         'sourceType': 'Güneş', 'installedPower': power, 'effectiveDate': _ts(day, hour),
                         'supply': power * factor * profile.get(hour, 0.0), 'withdrawal': 0.0})
    return rows


SHIFTED = {hour + 3: value for hour, value in PROFILE.items()}


def _write(env):
    rows = []
    for i in range(5):                                            # company 30: five land plants
        rows += _plant(None, f'TN-{i}', 30, {h: v * (1 + 0.01 * i) for h, v in PROFILE.items()})
    rows += _plant(None, 'TN-40', 40, PROFILE)                    # company 40: one land plant only
    rows += _plant(2, '40Z000000000002B', 30, PROFILE, factor=0.5)        # half the reference
    rows += _plant(3, '40Z000000000003C', 30, SHIFTED)                    # wrong shape
    rows += _plant(4, '40Z000000000004D', 40, PROFILE)                    # normal, national reference
    _run(env['layout'], 'hourly_detail', 'production', rows)
    catalog_module.reset_manifest_cache()


LAND = {'k10_roof_reference': 'land'}          # v0.1.53 behaviour: every plant against land plants


def _baseline(env, **settings):
    settings = {**LAND, **settings}
    table = solar_baseline('2026-11', settings=RiskConfig(**settings), cancel=QueryCancel(), lease=False, **env)
    assert tuple(table.column_names) == BASELINE_COLUMNS
    return {r['meter']: r for r in table.to_pylist()}


def test_baseline_level_and_corr(env):
    _write(env)
    rows = _baseline(env)
    half = rows['40Z000000000002B']
    assert half['baseline_level'] == pytest.approx(0.5, abs=0.02)
    assert half['baseline_corr'] == pytest.approx(1.0, abs=0.01)
    assert half['baseline_scope'] == 'bölge · arazi' and half['baseline_ref'] == 5
    assert rows['40Z000000000003C']['baseline_corr'] < 0.5


def test_company_without_enough_land_uses_national(env):
    _write(env)
    normal = _baseline(env)['40Z000000000004D']
    assert normal['baseline_scope'] == 'Türkiye geneli · arazi' and normal['baseline_ref'] == 6
    assert normal['baseline_level'] == pytest.approx(1.0, abs=0.05)


def _features(env, **settings):
    settings = {**LAND, **settings}
    features = build_period_features('production', '2026-11', cancel=QueryCancel(), **env)
    return add_baseline(env['engine'], features, solar_baseline(
        '2026-11', settings=RiskConfig(**settings), cancel=QueryCancel(), lease=False, **env))


def test_k10_both_directions(env):
    _write(env)
    table, _ = CHECKS['K10'][1](env['engine'], _features(env), None, RiskConfig(**LAND))
    assert tuple(table.column_names) == FINDING_COLUMNS
    found = {r['meter']: r for r in table.to_pylist()}
    assert set(found) == {'40Z000000000002B', '40Z000000000003C'}
    half = found['40Z000000000002B']
    assert half['deviation'] == pytest.approx(-0.5, abs=0.02) and half['score'] == pytest.approx(0.83, abs=0.03)
    # 23.12 user: kW başına (kapasite faktörü) karşılaştırma — the reason says so
    assert half['reason'].startswith('Bölge arazi profiline göre (5 santral): kW başına üretim %-51')     # reference median is 1,02 × profile
    assert 'biçim benzerliği' in found['40Z000000000003C']['reason']


def test_k10_above_reference_too(env):
    _write(env)
    rows = _plant(5, '40Z000000000005E', 30, PROFILE, factor=1.6)
    _run(env['layout'], 'hourly_detail', 'production', rows, period='2026-11')
    catalog_module.reset_manifest_cache()
    found = {r['meter'] for r in CHECKS['K10'][1](env['engine'], _features(env), None,
                                                  RiskConfig(**LAND))[0].to_pylist()}
    assert '40Z000000000005E' in found


def test_k10_only_solar(env):
    _write(env)
    features = _features(env)
    wind = features.set_column(features.schema.get_field_index('source_type'), 'source_type',
                               pa.array(['Rüzgar'] * features.num_rows))
    assert CHECKS['K10'][1](env['engine'], wind, None, RiskConfig())[0].num_rows == 0


def test_baseline_summary_by_region(env):
    _write(env)
    summary = {(r['distribution_region'], r['facility_class']): r
               for r in baseline_summary(env['engine'], _features(env), RiskConfig(**LAND)).to_pylist()}
    roof = summary[('Kurum 30', 'çatı')]
    assert (roof['plants'], roof['deviating'], roof['below'], roof['above']) == (2, 2, 1, 0)
    assert roof['reference'] == 'bölge · arazi (5 santral)'
    assert summary[('Kurum 40', 'çatı')]['reference'].startswith('Türkiye geneli · arazi')


# ------------------------------------------------------------------ v0.1.54: same-class reference

def _write_self_consumption(env):
    """Company 30: five land plants, six rooftop plants injecting 35 % (self-consumption), one at 10 %."""
    rows = []
    for i in range(5):
        rows += _plant(None, f'TN-{i}', 30, PROFILE)
    for i in range(6):
        rows += _plant(10 + i, f'40Z0000000000{10 + i}R', 30, {h: v * (1 + 0.01 * i) for h, v in PROFILE.items()},
                       factor=0.35)
    rows += _plant(30, '40Z000000000030L', 30, PROFILE, factor=0.10)
    _run(env['layout'], 'hourly_detail', 'production', rows)
    catalog_module.reset_manifest_cache()


def test_k10_same_class_reference(env):
    """23.12 real data: rooftop is net of self-consumption — compared with rooftop, not land."""
    _write_self_consumption(env)
    table, _ = CHECKS['K10'][1](env['engine'], _features(env, k10_roof_reference='roof'), None, RiskConfig())
    found = {r['meter']: r for r in table.to_pylist()}
    ours = {m for m in found if m.startswith('40Z0000000000') and m.endswith(('R', 'L'))}
    assert ours == {'40Z000000000030L'}            # only the plant far below its class (fixture A is flat)
    assert found['40Z000000000030L']['reason'].startswith('Bölge çatı profiline göre (7 santral): kW başına üretim')


def test_land_level_ratio_in_summary(env):
    _write_self_consumption(env)
    features = _features(env, k10_roof_reference='roof')
    rows = {r['meter']: r for r in features.to_pylist()}
    assert rows['40Z000000000010R']['baseline_land_level'] == pytest.approx(0.35, abs=0.02)
    summary = {(r['distribution_region'], r['facility_class']): r
               for r in baseline_summary(env['engine'], features, RiskConfig()).to_pylist()}
    assert summary[('Kurum 30', 'çatı')]['land_level'] == pytest.approx(0.35, abs=0.03)
    assert summary[('Kurum 30', 'arazi')]['land_level'] == pytest.approx(1.0, abs=0.02)


def test_k10_land_reference_setting(env):
    _write_self_consumption(env)
    table, _ = CHECKS['K10'][1](env['engine'], _features(env, k10_roof_reference='land'), None, RiskConfig())
    assert table.num_rows == 7                                    # every rooftop plant is "below land"


def test_regions_group_the_reference(env):
    """With the distribution-region table, an OSB's plants share their ED's reference."""
    _write(env)
    regions = pa.table({'meter': [f'TN-{i}' for i in range(5)] + ['TN-40', '40Z000000000004D'],
                        'distribution_region': ['ED-A'] * 7})
    rows = {r['meter']: r for r in solar_baseline(
        '2026-11', settings=RiskConfig(**LAND), cancel=QueryCancel(), lease=False, regions=regions,
        **env).to_pylist()}
    assert rows['40Z000000000004D']['baseline_scope'] == 'bölge · arazi'     # 6 land plants in ED-A
    assert rows['40Z000000000004D']['baseline_ref'] == 6


def test_run_writes_baseline_summary(env, tmp_path):
    import threading

    from test_risk_run import _context

    from lum_app.risk.run import list_runs, load_table, run_risk
    _write(env)
    from dataclasses import replace
    run = run_risk(('production',), ('2026-11',), context=_context(env), cache_dir=tmp_path,
                   cancel=QueryCancel(), stop_flag=threading.Event(), progress=lambda *a: None,
                   settings=replace(env['config'].risk, k10_roof_reference='land'))
    assert run.status == 'tamam' and 'bölge' in run.skips
    findings = load_table(tmp_path, run.result_id, 'findings').to_pylist()
    assert {f['meter'] for f in findings if f['check'] == 'K10'} >= {'40Z000000000003C'}   # wrong shape
    summary = load_table(tmp_path, run.result_id, 'baseline_summary').to_pylist()
    assert any(r['distribution_region'] == 'Kurum 30' for r in summary)
    assert list_runs(tmp_path)[0].status == 'tamam'


def test_default_reference_is_land():
    """23.12 user: rooftop vs the land profile is the design; rooftop vs rooftop is the option."""
    assert RiskConfig().k10_roof_reference == 'land'


def test_capacity_factor_example_not_flagged(env):
    """User's example: land 1000 kW → 500 kWh, nearby 100 kW → 45 kWh at the same hour: reasonable."""
    rows = []
    for i in range(5):
        rows += _plant(None, f'TN-{i}', 30, PROFILE, power=1000.0)
    rows += _plant(9, '40Z000000000009X', 30, PROFILE, factor=0.9, power=100.0)
    _run(env['layout'], 'hourly_detail', 'production', rows)
    catalog_module.reset_manifest_cache()
    level = _baseline(env)['40Z000000000009X']['baseline_level']
    assert level == pytest.approx(0.9, abs=0.01)
    found = {r['meter'] for r in CHECKS['K10'][1](env['engine'], _features(env), None, RiskConfig())[0].to_pylist()}
    assert '40Z000000000009X' not in found
