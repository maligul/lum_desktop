"""v0.1.54 T1: OSB / BÖLGE MÜDÜRLÜĞÜ / other small reading companies under the 21 distribution regions."""
import pyarrow as pa
import pytest

from lum_app.config import RiskConfig
from lum_app.risk.checks import CHECKS
from lum_app.risk.features import FEATURE_COLUMNS, typed_features
from lum_app.risk.regions import add_distribution_region
from lum_app.storage.query import QueryEngine

AKDENIZ = 'AKDENİZ ELEKTRİK DAĞITIM A.Ş.(ED)'
GDZ = 'GDZ ELEKTRİK DAĞITIM A.Ş.(ED)'
NUMERIC = {'power_kw', 'hours', 'total_kwh', 'avg_kwh', 'max_kwh', 'capacity_factor', 'per_kw_avg'}


def _features(rows):
    base = {c: (0.0 if c in NUMERIC else None) for c in FEATURE_COLUMNS}
    base.update(kind='production', period='2026-11', facility_class='çatı', hours=720, source_type='Güneş')
    full = [{**base, **r} for r in rows]
    return typed_features(pa.table({c: [r.get(c) for r in full] for c in FEATURE_COLUMNS}))


@pytest.fixture
def engine():
    return QueryEngine(threads=1)


def _rows():
    return [
        {'meter': 'e1', 'reading_company': '1', 'reading_company_name': AKDENIZ, 'city': 'BURDUR'},
        {'meter': 'e2', 'reading_company': '1', 'reading_company_name': AKDENIZ, 'city': 'BURDUR'},
        {'meter': 'e3', 'reading_company': '9', 'reading_company_name': 'BAŞKA ELEKTRİK (ED)', 'city': 'BURDUR'},
        {'meter': 'g1', 'reading_company': '2', 'reading_company_name': GDZ, 'city': 'İZMİR'},
        {'meter': 'o1', 'reading_company': '5', 'reading_company_name': 'BURDUR OSB', 'city': ' Burdur'},
        {'meter': 'b1', 'reading_company': '6', 'reading_company_name': '3. BÖLGE MÜDÜRLÜĞÜ', 'city': 'İZMİR'},
        {'meter': 'o2', 'reading_company': '7', 'reading_company_name': 'İZMİR ATATÜRK OSB', 'city': None},
        {'meter': 'o3', 'reading_company': '8', 'reading_company_name': 'XYZ OSB', 'city': None},
    ]


def test_region_mapping_city_and_name(engine):
    features, info = add_distribution_region(engine, _features(_rows()))
    region = {r['meter']: r['distribution_region'] for r in features.to_pylist()}
    assert region['e1'] == AKDENIZ and region['e3'] == 'BAŞKA ELEKTRİK (ED)'      # an ED stays itself
    assert region['o1'] == AKDENIZ            # Burdur → most frequent ED in Burdur
    assert region['b1'] == GDZ                # transmission user in İzmir
    assert region['o2'] == GDZ                # no city: the city in its name
    assert region['o3'] == 'XYZ OSB'          # unmapped: stays itself
    assert info['ed'] == 3 and info['mapped'] == {'OSB': 2, 'BÖLGE MÜDÜRLÜĞÜ': 1, 'diğer': 0}
    assert info['unmapped'] == ['XYZ OSB']
    assert info['regions'] == 4                                   # 3 EDs + XYZ OSB


def test_k2_peers_by_region(engine):
    """An OSB's plants join their distribution region's peer group (10 peers needed)."""
    rows = [{'meter': f'e{i}', 'reading_company': '1', 'reading_company_name': AKDENIZ, 'city': 'BURDUR',
             'capacity_factor': 0.15 + 0.001 * (i % 5)} for i in range(6)]
    rows += [{'meter': f'o{i}', 'reading_company': '5', 'reading_company_name': 'BURDUR OSB', 'city': 'BURDUR',
              'capacity_factor': 0.15 + 0.001 * (i % 5)} for i in range(5)]
    rows.append({'meter': 'x', 'reading_company': '5', 'reading_company_name': 'BURDUR OSB', 'city': 'BURDUR',
                 'capacity_factor': 0.6})
    features, _ = add_distribution_region(engine, _features(rows))
    table, _ = CHECKS['K2'][1](engine, features, None, RiskConfig())
    found = {r['meter']: r for r in table.to_pylist()}
    assert found['x']['peer_group'] == f'bölge {AKDENIZ} · Güneş · çatı · BURDUR'
    assert '12 tesis' in found['x']['reason']
