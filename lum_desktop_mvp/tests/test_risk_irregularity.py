"""v0.1.51 T3: K5 — behaviour change of irregular VKN-groups and similar unflagged meters."""
import pyarrow as pa
import pytest
from test_risk_features import A, _common, _run, env  # noqa: F401  (fixture)

from lum_app.config import RiskConfig
from lum_app.risk.checks import FINDING_COLUMNS
from lum_app.risk.features import FEATURE_COLUMNS
from lum_app.risk.irregularity import (
    IRREGULAR_COLUMNS,
    check_irregularity_similarity,
    irregular_meters,
)
from lum_app.storage.dictionary_proposals import PROPOSALS, proposal_for
from lum_app.storage.query import QueryEngine

NUMERIC = {'power_kw', 'hours', 'total_kwh', 'avg_kwh', 'max_kwh', 'min_kwh', 'std_kwh', 'cv',
           'zero_hour_ratio', 'mean_abs_change', 'night_hours_positive', 'night_share',
           'capacity_factor', 'per_kw_avg', 'peak_to_power', 'mom_ratio'}
BEFORE = ('2026-08', '2026-09', '2026-10')


def _table(rows):
    base = {c: (0.0 if c in NUMERIC else None) for c in FEATURE_COLUMNS}
    base.update(kind='production', meter_key='eic', facility_class='çatı', hours=720, source_type='Güneş',
                reading_company='10', cv=0.5, zero_hour_ratio=0.1, night_share=0.0)
    full = [{**base, **r} for r in rows]
    return pa.table({c: [r[c] for r in full] for c in FEATURE_COLUMNS})


def _meter_months(meter, before, during, **extra):
    """Three before months with `before` values, 2026-11 with `during` values."""
    rows = [{'meter': meter, 'period': p, **before, **extra} for p in BEFORE]
    return rows, [{'meter': meter, 'period': '2026-11', **during, **extra}]


def _population(n_irregular=6, extra=()):
    history, features, irregular = [], [], []
    for i in range(40):                                  # ordinary meters: a few % change
        drift = 1 + ((i % 7) - 3) * 0.01
        h, f = _meter_months(f'n{i:02d}', {'avg_kwh': 100.0, 'max_kwh': 500.0},
                             {'avg_kwh': 100.0 * drift, 'max_kwh': 500.0 * drift,
                              'zero_hour_ratio': 0.1 + (i % 3) * 0.002})
        history += h
        features += f
    for i in range(n_irregular):                         # irregular: output halves, night share rises
        h, f = _meter_months(f'u{i}', {'avg_kwh': 100.0, 'max_kwh': 500.0},
                             {'avg_kwh': 50.0 + i, 'max_kwh': 250.0, 'night_share': 0.05})
        history += h
        features += f
        irregular.append({'kind': 'production', 'meter': f'u{i}', 'period': '2026-11',
                          'vkn': f'11111111{i:02d}', 'group_no': '3', 'irregularity_type': 'Kaçak'})
    for meter, during in extra:
        h, f = _meter_months(meter, {'avg_kwh': 100.0, 'max_kwh': 500.0}, during)
        history += h
        features += f
    return _table(features), _table(history), _irregular(irregular)


def _irregular(rows):
    return pa.table({c: pa.array([r[c] for r in rows], pa.string()) for c in IRREGULAR_COLUMNS})


@pytest.fixture
def engine():
    return QueryEngine(threads=1)


def _k5(engine, features, history, irregular, **settings):
    findings, skips, info = check_irregularity_similarity(engine, features, history, irregular,
                                                          RiskConfig(**settings))
    assert tuple(findings.column_names) == FINDING_COLUMNS
    return {r['meter']: r for r in findings.to_pylist()}, skips, info


def test_similar_meter_found_with_reason(engine):
    features, history, irregular = _population(extra=[
        ('sim', {'avg_kwh': 52.0, 'max_kwh': 250.0, 'night_share': 0.05})])
    found, _skips, info = _k5(engine, features, history, irregular)
    assert set(found) == {'sim'}
    hit = found['sim']
    assert hit['check'] == 'K5' and hit['period'] == '2026-11' and 0.5 <= hit['score'] <= 1.0
    assert 'Usulsüz gruplara benzer değişim' in hit['reason'] and 'Kaçak' in hit['reason']
    assert 'ortalama saatlik %-48' in hit['reason']
    assert 'gece payı +5,0 puan' in hit['reason']
    assert info['signatures'] == {'production': 6}


def test_dissimilar_meter_not_found(engine):
    features, history, irregular = _population(extra=[
        ('up', {'avg_kwh': 200.0, 'max_kwh': 1000.0}),          # doubles instead of halving
        ('flat', {'avg_kwh': 100.0, 'max_kwh': 500.0})])        # no change at all
    found, _, _ = _k5(engine, features, history, irregular)
    assert found == {}


def test_irregular_meter_never_scored(engine):
    """[RF-3] an irregular meter is a positive, never a 'similar unflagged' meter."""
    features, history, irregular = _population()
    found, _, _ = _k5(engine, features, history, irregular)
    assert not any(m.startswith('u') for m in found)


def test_signature_needs_before_months(engine):
    """[RF-1] an irregular meter without before-months gives no signature (not a zero change)."""
    features, history, irregular = _population(extra=[
        ('sim', {'avg_kwh': 52.0, 'max_kwh': 250.0, 'night_share': 0.05})])
    lonely = _table([{'meter': 'new', 'period': '2026-11', 'avg_kwh': 100.0, 'max_kwh': 500.0}])
    features = pa.concat_tables([features, lonely])
    irregular = pa.concat_tables([irregular, _irregular([
        {'kind': 'production', 'meter': 'new', 'period': '2026-11', 'vkn': '2', 'group_no': '1',
         'irregularity_type': 'Kaçak'}])])
    _, skips, info = _k5(engine, features, history, irregular)
    assert skips['öncesi_yok'] == 1 and info['signatures'] == {'production': 6}


def test_too_few_signatures_no_scores(engine):
    """[RF-2] fewer than k5_min_signatures → 'yetersiz örnek', no findings."""
    features, history, irregular = _population(n_irregular=3, extra=[
        ('sim', {'avg_kwh': 52.0, 'max_kwh': 250.0, 'night_share': 0.05})])
    found, skips, info = _k5(engine, features, history, irregular)
    assert found == {} and skips['yetersiz_örnek'] == {'production': 3}
    assert info['signatures'] == {'production': 3}


def test_no_history_no_findings(engine):
    features, _, irregular = _population()
    found, _skips, info = _k5(engine, features, features.schema.empty_table(), irregular)
    assert found == {} and info['signatures'] == {}


# ------------------------------------------------------------------ Ekran 1 Usulsüzlük → meters

def _with_irregularity(env, rows, period='2026-11'):
    env['snapshot']['entries'].setdefault('monthly_summary', {})['irregularity'] = {
        c: proposal_for('monthly_summary', 'irregularity', c)
        for c in PROPOSALS['monthly_summary']['irregularity']}
    _run(env['layout'], 'monthly_summary', 'irregularity', rows, period=period)


def test_irregular_meters_from_groups(env):
    pool = _table([{'meter': A, 'period': '2026-11', 'facility_group': '0123456789|1'},
                   {'meter': '77', 'period': '2026-10', 'facility_group': '0123456789|1',
                    'facility_class': 'arazi', 'meter_key': 'meter_id'},
                   {'meter': 'other', 'period': '2026-11', 'facility_group': '0123456789|2'},
                   {'kind': 'consumption', 'meter': 'C9', 'period': '2026-11', 'facility_group': '9|9'}])
    _with_irregularity(env, [
        {'meterReadingCompanyId': 10, 'taxNo': '0123456789', 'groupNo': 1, 'irregularityType': 'Kaçak'},
        {'meterReadingCompanyId': 10, 'taxNo': '5', 'groupNo': 5, 'meterEic': 'C9',
         'irregularityType': 'Usulsüz'},
        {'meterReadingCompanyId': 10, 'taxNo': '4', 'groupNo': 4, 'irregularityType': 'Kaçak'}])
    table, stats = irregular_meters(('2026-11',), pool, **env)
    assert tuple(table.column_names) == IRREGULAR_COLUMNS
    rows = {(r['kind'], r['meter']): r for r in table.to_pylist()}
    assert set(rows) == {('production', A), ('production', '77'), ('consumption', 'C9')}
    assert rows[('production', A)]['irregularity_type'] == 'Kaçak'
    assert rows[('production', '77')]['period'] == '2026-11'          # group membership from any month
    assert rows[('consumption', 'C9')]['vkn'] == '0000000005'      # VKN key is zero-padded
    assert stats == {'records': 3, 'groups_without_meter': 1}


def test_irregular_meters_without_data(env):
    table, stats = irregular_meters(('2026-11',), _table([]), **env)
    assert table.num_rows == 0 and tuple(table.column_names) == IRREGULAR_COLUMNS
    assert stats == {'records': 0, 'groups_without_meter': 0}


def test_pool_tolerates_null_typed_columns(engine):
    """Final review: a month without Ekran 2 gives a null-typed `city`; history with cities must still join."""
    from lum_app.risk.irregularity import combine
    features, history, irregular = _population(extra=[
        ('sim', {'avg_kwh': 52.0, 'max_kwh': 250.0, 'night_share': 0.05})])
    features = features.set_column(features.schema.get_field_index('city'), 'city',
                                   pa.nulls(features.num_rows))                   # type: null
    history = history.set_column(history.schema.get_field_index('city'), 'city',
                                 pa.array(['İzmir'] * history.num_rows))
    pool = combine(features, history)
    assert pool.num_rows == features.num_rows + history.num_rows
    assert pool.schema.field('city').type == pa.string()
    found, _skips, _info = _k5(engine, features, history, irregular)
    assert set(found) == {'sim'}
