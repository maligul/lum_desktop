"""v0.1.51 T4: K6 Isolation Forest over meter-month features."""
import sys

import numpy as np
import pyarrow as pa
import pytest

from lum_app.config import RiskConfig
from lum_app.risk.checks import FINDING_COLUMNS
from lum_app.risk.features import FEATURE_COLUMNS
from lum_app.risk.model import MODEL_STAT_COLUMNS, check_isolation_forest

NUMERIC = {'power_kw', 'hours', 'total_kwh', 'avg_kwh', 'max_kwh', 'min_kwh', 'std_kwh', 'cv',
           'zero_hour_ratio', 'mean_abs_change', 'night_hours_positive', 'night_share',
           'capacity_factor', 'per_kw_avg', 'peak_to_power', 'mom_ratio'}


def _rows(n, prefix, seed=1, **extra):
    rng = np.random.default_rng(seed)
    rows = []
    for i in range(n):
        rows.append({'meter': f'{prefix}{i:03d}', 'cv': float(rng.normal(1.2, 0.1)),
                     'zero_hour_ratio': float(rng.normal(0.05, 0.01)),
                     'night_share': float(abs(rng.normal(0.0, 0.0005))),
                     'capacity_factor': float(rng.normal(0.12, 0.01)),
                     'per_kw_avg': float(rng.normal(0.12, 0.01)),
                     'peak_to_power': float(rng.normal(0.8, 0.05)),
                     'mom_ratio': float(rng.normal(1.0, 0.05)), **extra})
    return rows


def _table(rows):
    base = {c: (0.0 if c in NUMERIC else None) for c in FEATURE_COLUMNS}
    base.update(kind='production', period='2026-11', meter_key='eic', facility_class='çatı', hours=720, total_kwh=100.0,
                source_type='Güneş', reading_company='10')
    full = [{**base, **r} for r in rows]
    return pa.table({c: [r[c] for r in full] for c in FEATURE_COLUMNS})


def _k6(features, **settings):
    findings, skips, stats = check_isolation_forest(features, RiskConfig(**settings))
    assert tuple(findings.column_names) == FINDING_COLUMNS
    assert tuple(stats.column_names) == MODEL_STAT_COLUMNS
    return {r['meter']: r for r in findings.to_pylist()}, skips, stats.to_pylist()


def test_outlier_found():
    pytest.importorskip('sklearn')
    rows = _rows(400, 'n') + [{**_rows(1, 'x')[0], 'meter': 'x', 'night_share': 0.2, 'zero_hour_ratio': 0.6}]
    found, _, stats = _k6(_table(rows))
    assert 'x' in found
    hit = found['x']
    assert hit['check'] == 'K6' and 0.5 <= hit['score'] <= 1.0
    assert hit['reason'].startswith('Model (Güneş · çatı, 401 tesis-ay): ')
    assert 'gece payı z=+' in hit['reason'] and 'sıfır saat z=+' in hit['reason']
    assert hit['peer_group'] == 'Güneş · çatı'
    assert 5 <= len(found) <= 12                                    # contamination 0.02 of 401
    assert stats[0]['model'] == 'Güneş · çatı' and stats[0]['rows'] == 401
    assert stats[0]['triggered'] == len(found)


def test_small_group_falls_back():
    """[RF-4] 20 biomass plants → scored by the production × arazi model, named in the reason."""
    pytest.importorskip('sklearn')
    rows = (_rows(300, 'a', facility_class='arazi')
            + _rows(19, 'b', seed=2, facility_class='arazi', source_type='Biyokütle')
            + [{**_rows(1, 'bx')[0], 'meter': 'bx', 'facility_class': 'arazi', 'source_type': 'Biyokütle',
                'capacity_factor': 0.9, 'peak_to_power': 3.0}])
    found, _, stats = _k6(_table(rows))
    assert 'bx' in found
    assert found['bx']['peer_group'] == 'Üretim · arazi (genel)'
    assert found['bx']['reason'].startswith('Model (Üretim · arazi (genel), 320 tesis-ay): ')
    models = {s['model']: s for s in stats}
    assert models['Güneş · arazi']['rows'] == 300
    assert models['Üretim · arazi (genel)']['fallback_rows'] == 20


def test_null_features_never_filled():
    """[RF-5] a row without a model feature is scored by a model without that feature (v0.1.52.post1),
    never by filling the value with 0."""
    pytest.importorskip('sklearn')
    rows = _rows(300, 'n') + [{**_rows(1, 'z')[0], 'meter': 'z', 'capacity_factor': None}]
    found, skips, stats = _k6(_table(rows))
    assert 'z' not in found and skips.get('eksik_değişken', 0) == 0
    reduced = {s['model']: s for s in stats}['Güneş · çatı (kapasite faktörü olmadan)']
    assert reduced['fallback_rows'] == 1 and 'capacity_factor' not in reduced['features']


def test_mostly_missing_feature_dropped():
    """A feature missing in most rows (e.g. mom_ratio with one fetched month) is left out."""
    pytest.importorskip('sklearn')
    rows = [{**r, 'mom_ratio': None} for r in _rows(300, 'n')]
    _found, skips, stats = _k6(_table(rows))
    assert skips.get('eksik_değişken', 0) == 0
    assert 'mom_ratio' not in stats[0]['features'] and 'cv' in stats[0]['features']


def test_too_small_everywhere():
    pytest.importorskip('sklearn')
    found, skips, stats = _k6(_table(_rows(30, 'n')))
    assert found == {} and skips['küçük_grup'] == 30 and stats == []


def test_reproducible():
    pytest.importorskip('sklearn')
    rows = _rows(300, 'n') + [{**_rows(1, 'x')[0], 'meter': 'x', 'night_share': 0.2}]
    first, _, _ = _k6(_table(rows))
    second, _, _ = _k6(_table(rows))
    assert first == second


def test_without_sklearn_message(monkeypatch):
    monkeypatch.setitem(sys.modules, 'sklearn', None)
    monkeypatch.setitem(sys.modules, 'sklearn.ensemble', None)
    found, skips, stats = _k6(_table(_rows(300, 'n')))
    assert found == {} and stats == []
    assert skips['mesaj'] == 'Isolation Forest kullanılamıyor (scikit-learn yok)'


def test_missing_detail_names_feature():
    """Rows with no usable feature at all stay unscored and are spelled out per class/feature."""
    pytest.importorskip('sklearn')
    empty = {f: None for f in ('cv', 'zero_hour_ratio', 'night_share', 'capacity_factor', 'per_kw_avg',
                               'peak_to_power', 'mom_ratio')}
    rows = _rows(300, 'n') + [{**r, 'facility_class': 'arazi', **empty} for r in _rows(150, 'a', seed=3)]
    rows += [{**r, 'facility_class': 'arazi'} for r in _rows(160, 'b', seed=4)]
    _, skips, _ = _k6(_table(rows))
    assert skips['eksik_değişken'] == 150
    assert skips['eksik_ayrıntı']['Üretim · arazi'].startswith('150 (cv 150, zero_hour_ratio 150')


def test_rows_missing_optional_feature_use_reduced_model():
    """22.12: 11 896 rows (new meters without a previous month) were skipped. They are now scored
    by a model built without the missing feature — still never filled with a value."""
    pytest.importorskip('sklearn')
    rows = _rows(300, 'n') + [{**r, 'mom_ratio': None} for r in _rows(40, 'm', seed=5)]
    rows += [{**_rows(1, 'mx')[0], 'meter': 'mx', 'mom_ratio': None, 'night_share': 0.3}]
    found, skips, stats = _k6(_table(rows))
    assert skips.get('eksik_değişken', 0) == 0
    assert 'mx' in found
    assert found['mx']['peer_group'] == 'Güneş · çatı (önceki aya oran olmadan)'
    models = {s['model']: s for s in stats}
    reduced = models['Güneş · çatı (önceki aya oran olmadan)']
    assert reduced['rows'] == 341 and reduced['fallback_rows'] == 41 and 'mom_ratio' not in reduced['features']


def test_zero_month_left_to_k8():
    """22.12 real data: every all-zero meter (cv empty) was flagged by K6 too (789/789) — K8 owns them."""
    pytest.importorskip('sklearn')
    rows = _rows(300, 'n') + [{**r, 'total_kwh': 0.0, 'cv': None} for r in _rows(20, 'z', seed=6)]
    found, skips, stats = _k6(_table(rows))
    assert not any(m.startswith('z') for m in found)
    assert skips['sıfır_ay'] == 20
    assert not any('olmadan' in s['model'] for s in stats)


def test_broad_reduced_model_fitted_once():
    """22.12: the same broad reduced model was fitted once per small source group (3 times, 204 s)."""
    pytest.importorskip('sklearn')
    rows = _rows(300, 'n')
    for source in ('Rüzgar', 'Biyokütle', 'Doğal Gaz'):
        rows += [{**r, 'source_type': source, 'mom_ratio': None} for r in _rows(5, source[:2], seed=7)]
    _, _, stats = _k6(_table(rows))
    reduced = [s for s in stats if s['model'] == 'Üretim · çatı (genel) (önceki aya oran olmadan)']
    assert len(reduced) == 1 and reduced[0]['fallback_rows'] == 15
