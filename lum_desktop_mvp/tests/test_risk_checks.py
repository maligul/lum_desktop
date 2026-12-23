import math
"""v0.1.49 T3: risk checks on in-memory feature tables."""
import pyarrow as pa
import pytest

from lum_app.config import RiskConfig
from lum_app.risk.checks import CHECKS, FINDING_COLUMNS, run_checks
from lum_app.risk.features import FEATURE_COLUMNS
from lum_app.storage.query import QueryEngine

NUMERIC = {'power_kw', 'hours', 'total_kwh', 'avg_kwh', 'max_kwh', 'min_kwh', 'std_kwh', 'cv',
           'zero_hour_ratio', 'mean_abs_change', 'night_hours_positive', 'night_share',
           'capacity_factor', 'per_kw_avg', 'peak_to_power'}


def features(rows):
    base = {c: (0.0 if c in NUMERIC else None) for c in FEATURE_COLUMNS}
    base.update(kind='production', period='2026-11', meter_key='eic', facility_class='çatı', hours=720,
                source_type='Güneş', reading_company='10', region='TR1', city='İzmir')
    full = [{**base, **r} for r in rows]
    return pa.table({c: [r[c] for r in full] for c in FEATURE_COLUMNS})


def monthly(rows):
    return pa.table({'kind': [r.get('kind', 'production') for r in rows],
                     'meter': [r['meter'] for r in rows], 'period': [r['period'] for r in rows],
                     'total_kwh': [float(r.get('total', 0)) for r in rows],
                     'reading_company': [r.get('company', '10') for r in rows],
                     'facility_group': [r.get('group', 'g') for r in rows]})


EMPTY_MONTHLY = monthly([])


def _find(engine, check, feats, months=EMPTY_MONTHLY, **settings):
    table, skips = CHECKS[check][1](engine, feats, months, RiskConfig(**settings))
    assert tuple(table.column_names) == FINDING_COLUMNS
    return {r['meter']: r for r in table.to_pylist()}, skips


@pytest.fixture
def engine():
    return QueryEngine(threads=1)


def test_k1_night_solar(engine):
    found, _ = _find(engine, 'K1', features([
        {'meter': 'a', 'night_hours_positive': 41, 'night_share': 0.06},
        {'meter': 'b', 'night_hours_positive': 1, 'night_share': 0.001}]))
    assert set(found) == {'a'}
    assert found['a']['reason'] == 'Gece 22–05 arası 41 saat veriş (aylık üretimin %6.0)'
    assert found['a']['score'] == pytest.approx(1.0) and found['a']['triggered'] is True


def test_k1_score_at_threshold_is_half_like_other_checks(engine):
    found, _ = _find(engine, 'K1', features([{'meter': 'a', 'night_hours_positive': 3, 'night_share': 0.001}]))
    assert found['a']['score'] == pytest.approx(0.5 + 0.5 * 0.1)


def test_k1_ignores_non_solar(engine):
    found, _ = _find(engine, 'K1', features([
        {'meter': 'w', 'source_type': 'Rüzgar', 'night_hours_positive': 300, 'night_share': 0.4},
        {'meter': 'c', 'kind': 'consumption', 'night_hours_positive': 300, 'night_share': 0.4}]))
    assert found == {}


def _peer_rows(n, value, **extra):
    return [{'meter': f'p{i}', 'capacity_factor': value + 0.001 * (i % 5), 'per_kw_avg': value,
             **extra} for i in range(n)]


def test_k2_peer_fallback_and_reason(engine):
    """[RF-2] only 3 meters in İzmir → falls back to kurum × kaynak (12 meters)."""
    rows = (_peer_rows(9, 0.15, city='Bursa')
            + [{'meter': 'e1', 'capacity_factor': 0.15}, {'meter': 'e2', 'capacity_factor': 0.151},
               {'meter': 'x', 'capacity_factor': 0.60}])
    found, skips = _find(engine, 'K2', features(rows))
    assert set(found) == {'x'}
    assert found['x']['peer_group'] == 'kurum 10 · Güneş · çatı'
    assert 'Kapasite faktörü 0.600' in found['x']['reason'] and '12 tesis' in found['x']['reason']


def test_k2_mad_zero_no_division(engine):
    rows = [{'meter': f'p{i}', 'capacity_factor': 0.2} for i in range(12)]
    found, _ = _find(engine, 'K2', features(rows))
    assert found == {}
    rows.append({'meter': 'x', 'capacity_factor': 0.9})
    found, _ = _find(engine, 'K2', features(rows))
    assert set(found) == {'x'}                    # mean absolute deviation used instead of MAD 0


def test_min_hours_skip(engine):
    """[RF-1]"""
    rows = _peer_rows(12, 0.15) + [{'meter': 'short', 'capacity_factor': 5.0, 'hours': 30}]
    found, skips = _find(engine, 'K2', features(rows))
    assert 'short' not in found and skips['az_saat'] == 1


def test_k3_floor_prevents_infinite_jump(engine):
    """[RF-3]"""
    months = monthly([{'meter': 'a', 'period': '2026-10', 'total': 0},
                      {'meter': 'a', 'period': '2026-11', 'total': 50000},
                      {'meter': 'b', 'period': '2026-10', 'total': 10},
                      {'meter': 'b', 'period': '2026-11', 'total': 900},
                      {'meter': 'c', 'period': '2026-10', 'total': 10000},
                      {'meter': 'c', 'period': '2026-11', 'total': 51200}])
    found, _ = _find(engine, 'K3', features([{'meter': 'a'}, {'meter': 'b'}, {'meter': 'c'}]), months)
    assert set(found) == {'c'}
    assert found['c']['reason'] == 'Önceki aya göre %+412 (10.000 → 51.200 kWh)'


def test_k3_yoy(engine):
    months = monthly([{'meter': 'a', 'period': '2025-11', 'total': 40000},
                      {'meter': 'a', 'period': '2026-10', 'total': 6500},
                      {'meter': 'a', 'period': '2026-11', 'total': 6800}])
    found, _ = _find(engine, 'K3', features([{'meter': 'a'}]), months)
    assert found['a']['reason'] == 'Geçen yılın aynı ayına göre %-83 (40.000 → 6.800 kWh)'


def test_k4_group_min_meters(engine):
    rows = [{'meter': f'g{i}', 'facility_group': 'v|1', 'per_kw_avg': 0.1 + 0.001 * i} for i in range(5)]
    rows += [{'meter': 'odd', 'facility_group': 'v|1', 'per_kw_avg': 0.5},
             {'meter': 's1', 'facility_group': 'v|2', 'per_kw_avg': 0.1},
             {'meter': 's2', 'facility_group': 'v|2', 'per_kw_avg': 0.9}]
    found, _ = _find(engine, 'K4', features(rows))
    assert set(found) == {'odd'}
    assert found['odd']['peer_group'] == 'VKN-grup v|1'


def test_k7_company_counts(engine):
    months = monthly([{'meter': f'm{i}', 'period': '2026-10', 'company': '10'} for i in range(100)]
                     + [{'meter': f'm{i}', 'period': '2026-11', 'company': '10'} for i in range(160)]
                     + [{'meter': f'k{i}', 'period': p, 'company': '20'} for i in range(3)
                        for p in ('2026-10', '2026-11')]
                     + [{'meter': 'k9', 'period': '2026-11', 'company': '20'}])
    found, _ = _find(engine, 'K7', features([{'meter': 'x'}]), months)
    assert set(found) == {'10'}
    assert found['10']['reason'].startswith('Sayaç sayısı 100 → 160 (%+60)')


def test_k8_zero_ratio(engine):
    rows = [{'meter': f'p{i}', 'zero_hour_ratio': 0.05 + 0.01 * i} for i in range(20)]
    rows.append({'meter': 'dead', 'zero_hour_ratio': 0.8})
    found, _ = _find(engine, 'K8', features(rows))
    assert set(found) == {'dead'}
    assert 'Sıfır saat oranı %80' in found['dead']['reason']


def test_run_checks_all(engine):
    rows = _peer_rows(12, 0.15) + [{'meter': 'x', 'capacity_factor': 0.6, 'night_hours_positive': 10,
                                    'night_share': 0.02}]
    table, skips = run_checks(engine, features(rows), EMPTY_MONTHLY, RiskConfig())
    assert sorted({(r['meter'], r['check']) for r in table.to_pylist()}) == [('x', 'K1'), ('x', 'K2')]
    assert set(skips) == set(CHECKS)


def test_peer_groups_split_by_class(engine):
    """A land (tesisat no) meter is never compared with rooftop (40Z) meters."""
    roof = [{'meter': f'r{i}', 'capacity_factor': 0.12 + 0.001 * (i % 5)} for i in range(12)]
    land = [{'meter': f'l{i}', 'facility_class': 'arazi', 'meter_key': 'meter_id',
             'capacity_factor': 0.22 + 0.001 * (i % 5)} for i in range(12)]
    found, _ = _find(engine, 'K2', features(roof + land))
    assert found == {}                           # mixed together, land meters would look like outliers


def test_peer_levels_use_city_not_region(engine):
    """22.12: Ekran 2 `region` is 'TR1' everywhere; the geographic peer level is the city."""
    rows = (_peer_rows(6, 0.15, region='A') + _peer_rows(6, 0.15, region='B')
            + [{'meter': 'x', 'capacity_factor': 0.60, 'region': 'C'}])
    rows = [{**r, 'meter': f"{r['meter']}{r['region']}"} if r['meter'] != 'x' else r for r in rows]
    found, _ = _find(engine, 'K2', features(rows))
    assert found['x']['peer_group'] == 'kurum 10 · Güneş · çatı · İzmir'
    assert '13 tesis' in found['x']['reason']


# ------------------------------------------------------------------ v0.1.52 K9

def _power_rows(**extra):
    return features([{'meter': 'p', 'power_kw': 10.0, 'peak_to_power': 1.4, **extra}])


def test_k9_over(engine):
    found, _ = _find(engine, 'K9', _power_rows(over_power_hours=4, over_power_kwh=12.0))
    hit = found['p']
    assert hit['score'] == pytest.approx(0.5 + 0.5 * math.log10(4 / 3))
    assert hit['reason'] == 'Kurulu gücün (10 kW) üstünde 4 saat, fazla 12 kWh, en yüksek saat gücün 1,40 katı'


def test_k9_cap(engine):
    found, _ = _find(engine, 'K9', _power_rows(cap_hours=100, over_power_hours=0))
    assert found['p']['score'] == pytest.approx(1.0)
    assert found['p']['reason'] == ("100 saat tam kurulu güçte (tavan): LÜM'de kırpılmış olabilir, "
                                    'onaylı sayaçla (Ekran 5) karşılaştırın')
    consumption = features([{'meter': 'k', 'kind': 'consumption', 'power_kw': 50.0, 'peak_to_power': 1.1,
                             'over_power_hours': 30, 'over_power_kwh': 80.0, 'source_type': None}])
    found, _ = _find(engine, 'K9', consumption)
    assert found['k']['reason'].startswith('Sözleşme gücünün (50 kW) üstünde 30 saat')
    assert found['k']['score'] == pytest.approx(1.0)


def test_k9_quiet_without_power(engine):
    rows = features([{'meter': 'n', 'power_kw': None, 'over_power_hours': 50, 'cap_hours': 50},
                     {'meter': 'q', 'power_kw': 10.0, 'over_power_hours': 2, 'cap_hours': 9}])
    found, _ = _find(engine, 'K9', rows)
    assert found == {}


def test_k9_cap_only_for_production(engine):
    """22.12: LÜM consumption is not clipped (same as Ekran 5), so 'at the ceiling' means nothing there;
    over-power consumption hours are real findings."""
    rows = features([{'meter': 'k', 'kind': 'consumption', 'power_kw': 50.0, 'peak_to_power': 1.0,
                      'cap_hours': 200, 'over_power_hours': 0, 'source_type': None}])
    found, _ = _find(engine, 'K9', rows)
    assert found == {}


def test_k9_unit_suspect_note(engine):
    """22.12: 104 consumption meters with peak ÷ power ≥ 100 carried ~1 TWh — say it may be a unit error."""
    rows = features([{'meter': 'u', 'kind': 'consumption', 'power_kw': 250.0, 'peak_to_power': 433.9,
                      'over_power_hours': 712, 'over_power_kwh': 7.0e7, 'source_type': None}])
    found, _ = _find(engine, 'K9', rows)
    assert found['u']['reason'].endswith('katı (oran çok yüksek: birim ya da güç kaydı hatası olabilir)')


# ------------------------------------------------------------------ v0.1.53 T1

def test_findings_carry_deviation(engine):
    rows = _peer_rows(12, 0.15) + [{'meter': 'x', 'capacity_factor': 0.18}]
    found, _ = _find(engine, 'K2', features(rows))
    assert found['x']['deviation'] == pytest.approx(0.18 / 0.152 - 1, abs=0.005)   # ≈ +18 %
    found, _ = _find(engine, 'K9', _power_rows(over_power_hours=4, over_power_kwh=12.0))
    assert found['p']['deviation'] == pytest.approx(0.4)
    found, _ = _find(engine, 'K8', features([{'meter': f'z{i}', 'zero_hour_ratio': 0.9} for i in range(3)]))
    assert all(r['deviation'] is None for r in found.values())


def test_k2_min_deviation_filters(engine):
    """23.12 user: 'akran sapmasında %15 ya da %30 gibi oranlarla süzebilmek'."""
    rows = _peer_rows(12, 0.15) + [{'meter': 'x', 'capacity_factor': 0.18}]
    assert 'x' in _find(engine, 'K2', features(rows), k2_min_deviation=0.15)[0]
    assert 'x' not in _find(engine, 'K2', features(rows), k2_min_deviation=0.30)[0]


def test_k4_min_deviation_filters(engine):
    rows = [{'meter': f'g{i}', 'facility_group': 'v|1', 'per_kw_avg': 0.100 + 0.001 * i} for i in range(5)]
    rows += [{'meter': 'odd', 'facility_group': 'v|1', 'per_kw_avg': 0.125}]
    assert 'odd' in _find(engine, 'K4', features(rows))[0]
    found = _find(engine, 'K4', features(rows), k4_min_deviation=0.15)[0]
    assert found['odd']['deviation'] == pytest.approx(0.125 / 0.1025 - 1, abs=0.01)   # ≈ +22 %
    assert 'odd' not in _find(engine, 'K4', features(rows), k4_min_deviation=0.30)[0]
