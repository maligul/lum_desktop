"""v0.1.49 T4: facility risk, group summary, company findings, Excel."""
import openpyxl
import pyarrow as pa
import pytest
from test_risk_checks import features

from lum_app.config import RiskConfig
from lum_app.risk.checks import FINDING_COLUMNS
from lum_app.risk.report import write_excel
from lum_app.risk.scoring import (
    COMPARISON_COLUMNS,
    RISK_COLUMNS,
    company_findings,
    facility_risk,
    group_summary,
    irregularity_comparison,
)
from lum_app.storage.query import QueryEngine


def findings(rows):
    full = [{'kind': 'production', 'period': '2026-11', 'triggered': True, 'peer_group': None, **r}
            for r in rows]
    return pa.table({c: [r.get(c) for r in full] for c in FINDING_COLUMNS},
                    schema=pa.schema([(c, pa.float64() if c == 'score' else
                                       pa.bool_() if c == 'triggered' else pa.string())
                                      for c in FINDING_COLUMNS]))


@pytest.fixture
def engine():
    return QueryEngine(threads=1)


FEATS = features([
    {'meter': 'a', 'vkn': '1', 'group_no': '1', 'facility_group': '1|1'},
    {'meter': 'a', 'period': '2026-10', 'vkn': '1', 'group_no': '1', 'facility_group': '1|1'},
    {'meter': 'b', 'vkn': '1', 'group_no': '1', 'facility_group': '1|1', 'source_type': 'Rüzgar'},
    {'meter': 'c', 'kind': 'consumption', 'vkn': '2', 'group_no': '5', 'facility_group': '2|5',
     'source_type': None}])
FINDS = findings([
    {'meter': 'a', 'check': 'K1', 'score': 1.0, 'reason': 'gece'},
    {'meter': 'a', 'check': 'K2', 'score': 0.5, 'reason': 'akran'},
    {'meter': 'a', 'period': '2026-10', 'check': 'K2', 'score': 0.9, 'reason': 'akran eski'},
    {'meter': 'a', 'check': 'K8', 'score': 0.2, 'reason': 'sıfır'},
    {'meter': 'b', 'check': 'K3', 'score': 0.4, 'reason': 'sıçrama'},
    {'meter': 'c', 'kind': 'consumption', 'check': 'K4', 'score': 1.0, 'reason': 'grup'},
    {'meter': '10', 'check': 'K7', 'score': 0.6, 'reason': 'Sayaç sayısı 100 → 160 (%+60)'}])


def _by_meter(table):
    return {(r['kind'], r['meter']): r for r in table.to_pylist()}


def test_risk_weighted_and_levels(engine):
    risk = facility_risk(engine, FINDS, FEATS, RiskConfig())
    assert tuple(risk.column_names) == RISK_COLUMNS
    rows = _by_meter(risk)
    # a (solar): K1 3×1.0 + K2 2×0.9 (max over months) + K8 1×0.2 = 5.0 of 10 → 50
    assert rows[('production', 'a')]['risk'] == 50 and rows[('production', 'a')]['level'] == 'Orta'
    # b (wind, K1 not applicable): K3 2×0.4 = 0.8 of 7 → 11
    assert rows[('production', 'b')]['risk'] == 11 and rows[('production', 'b')]['level'] == 'Düşük'
    # c (consumption): K4 2×1.0 of 7 → 29
    assert rows[('consumption', 'c')]['risk'] == 29
    assert rows[('production', 'a')]['triggered_checks'] == 'K1, K2, K8'
    assert (rows[('production', 'a')]['anomaly_months'], rows[('production', 'a')]['months']) == (2, 2)
    assert [r['meter'] for r in risk.to_pylist()][0] == 'a'          # sorted by risk


def test_reasons_top_three(engine):
    rows = _by_meter(facility_risk(engine, FINDS, FEATS, RiskConfig()))
    assert rows[('production', 'a')]['reasons'] == 'K1: gece · K2: akran eski · K2: akran'


def test_group_summary_counts(engine):
    risk = facility_risk(engine, FINDS, FEATS, RiskConfig(levels=[10, 20, 80]))
    groups = {(r['vkn'], r['group_no']): r for r in group_summary(engine, risk, RiskConfig(levels=[10, 20, 80])).to_pylist()}
    one = groups[('1', '1')]
    assert (one['facilities'], one['high_risk'], one['flagged']) == (2, 1, 2)
    assert one['avg_risk'] == pytest.approx((50 + 11) / 2)


def test_company_findings(engine):
    rows = company_findings(engine, FINDS).to_pylist()
    assert [(r['company'], r['reason']) for r in rows] == [('10', 'Sayaç sayısı 100 → 160 (%+60)')]


def test_excel_sheets_and_headers(engine, tmp_path):
    risk = facility_risk(engine, FINDS, FEATS, RiskConfig())
    points = pa.table({'meter': ['a'], 'time': ['2026-11-01 22:00'], 'kwh': [1.0]})
    path = tmp_path / 'risk.xlsx'
    write_excel(path, summary={'Dönemler': '2026-10 … 2026-11'}, risk=risk, hourly_points=points,
                groups=group_summary(engine, risk, RiskConfig()), companies=company_findings(engine, FINDS))
    book = openpyxl.load_workbook(path)
    assert book.sheetnames == ['Genel Özet', 'Tesis Risk Listesi', 'Saatlik Anomaliler', 'VKN-Grup Analizi',
                               'Kurum Bulguları', 'Usulsüzlük Karşılaştırması', 'Model İstatistikleri',
                               'Güneş Baz Profili']
    header = [c.value for c in book['Tesis Risk Listesi'][1]]
    assert header[:5] == ['Tür', 'Tesis', 'Anahtar', 'Tesis Sınıfı', 'VKN'] and 'Risk Skoru' in header
    assert book['Genel Özet']['A2'].value == 'Dönemler'


def test_excel_hourly_cap_note(engine, tmp_path, monkeypatch):
    from lum_app.risk import report
    monkeypatch.setattr(report, 'HOURLY_LIMIT', 2)
    risk = facility_risk(engine, FINDS, FEATS, RiskConfig())
    points = pa.table({'meter': ['a'] * 5, 'time': ['t'] * 5, 'kwh': [1.0] * 5})
    path = tmp_path / 'risk.xlsx'
    write_excel(path, summary={}, risk=risk, hourly_points=points,
                groups=group_summary(engine, risk, RiskConfig()), companies=company_findings(engine, FINDS))
    sheet = openpyxl.load_workbook(path)['Saatlik Anomaliler']
    values = [row[0].value for row in sheet.iter_rows()]
    assert values[-1] == 'İlk 2 satır yazıldı (toplam 5).' and len(values) == 4


# ------------------------------------------------------------------ v0.1.51 T5

def test_k5_k6_weight_only_when_active(engine):
    """K5/K6 enter a facility's score only for kinds where they actually ran (no dilution otherwise)."""
    finds = pa.concat_tables([FINDS, findings([{'meter': 'b', 'check': 'K6', 'score': 1.0, 'reason': 'model'}])])
    rows = _by_meter(facility_risk(engine, finds, FEATS, RiskConfig()))
    assert rows[('production', 'b')]['risk'] == 11                      # K6 not active → ignored
    rows = _by_meter(facility_risk(engine, finds, FEATS, RiskConfig(), active={'K6': {'production'}}))
    # b (wind): K3 2×0.4 + K6 2×1.0 = 2.8 of 9 → 31
    assert rows[('production', 'b')]['risk'] == 31 and rows[('production', 'b')]['s_K6'] == 1.0
    assert 'K6' in rows[('production', 'b')]['triggered_checks']
    assert rows[('consumption', 'c')]['risk'] == 29                    # consumption: K6 did not run


def _risk_rows(values):
    """values: list of (meter, risk, triggered)."""
    return pa.table({'kind': ['production'] * len(values), 'meter': [v[0] for v in values],
                     'vkn': ['1'] * len(values), 'group_no': ['1'] * len(values),
                     'risk': [v[1] for v in values],
                     'level': ['Çok Yüksek' if v[1] > 80 else 'Yüksek' if v[1] > 60 else 'Düşük' for v in values],
                     'triggered_checks': [v[2] for v in values], 'reasons': [''] * len(values),
                     's_K6': [1.0 if 'K6' in v[2] else None for v in values]})


def test_comparison_numbers(engine):
    risk = _risk_rows([('u1', 90, 'K1, K6'), ('u2', 70, 'K2'), ('u3', 10, '')]
                      + [(f'n{i}', 85 if i < 2 else 65 if i < 4 else 5, 'K2' if i < 6 else '')
                         for i in range(17)])
    irregular = pa.table({'kind': ['production'] * 4, 'meter': ['u1', 'u2', 'u3', 'gone'],
                          'period': ['2026-11'] * 4, 'vkn': ['1'] * 4, 'group_no': ['1'] * 4,
                          'irregularity_type': ['Kaçak', 'Kaçak', 'Usulsüz', 'Kaçak']})
    summary, rows = irregularity_comparison(engine, risk, irregular, RiskConfig())
    p = summary['production']
    assert p['facilities'] == 20 and p['irregular'] == 3
    assert p['irregular_flagged'] == 2 and p['irregular_flagged_k6'] == 1
    assert p['avg_risk_irregular'] == pytest.approx(170 / 3)
    assert p['avg_risk_other'] == pytest.approx((85 * 2 + 65 * 2 + 5 * 13) / 17)
    assert p['flagged_without_record'] == 6
    assert p['high_facilities'] == 6 and p['high_irregular'] == 2      # Yüksek + Çok Yüksek
    assert p['capture_top_5'] == pytest.approx(1 / 3)                  # top 1 of 20 = u1
    assert p['capture_top_10'] == pytest.approx(1 / 3)                 # top 2: u1, n0 (85)
    assert p['capture_top_1'] == pytest.approx(1 / 3)                  # at least one facility
    assert tuple(rows.column_names) == COMPARISON_COLUMNS
    listed = {r['meter']: r for r in rows.to_pylist()}
    assert set(listed) == {'u1', 'u2', 'u3'} and listed['u1']['rank'] == 1
    assert listed['u3']['irregularity_type'] == 'Usulsüz'


def test_comparison_without_irregularity(engine):
    risk = _risk_rows([('a', 50, 'K2')])
    summary, rows = irregularity_comparison(engine, risk, None, RiskConfig())
    assert summary == {} and rows.num_rows == 0


def test_excel_has_six_sheets(engine, tmp_path):
    risk = facility_risk(engine, FINDS, FEATS, RiskConfig())
    irregular = pa.table({'kind': ['production'], 'meter': ['a'], 'period': ['2026-11'], 'vkn': ['1'],
                          'group_no': ['1'], 'irregularity_type': ['Kaçak']})
    summary, rows = irregularity_comparison(engine, risk, irregular, RiskConfig())
    stats = pa.table({'model': ['Güneş · çatı'], 'kind': ['production'], 'rows': [300], 'fallback_rows': [0],
                      'triggered': [6], 'features': ['cv, night_share']})
    path = tmp_path / 'risk.xlsx'
    write_excel(path, summary={}, risk=risk, hourly_points=pa.table({'meter': ['a'], 'kwh': [1.0]}),
                groups=group_summary(engine, risk, RiskConfig()), companies=company_findings(engine, FINDS),
                comparison=rows, comparison_summary=summary, model_stats=stats,
                check_counts={'K1': 1, 'K6': 6}, model_notes={'K5': 'yetersiz_örnek: production=3'})
    book = openpyxl.load_workbook(path)
    assert book.sheetnames[-3:] == ['Usulsüzlük Karşılaştırması', 'Model İstatistikleri', 'Güneş Baz Profili']
    compare = [[c.value for c in row] for row in book['Usulsüzlük Karşılaştırması'].iter_rows()]
    flat = [v for row in compare for v in row if v is not None]
    assert 'Usulsüz tesis' in flat and 'İlk %5 içinde yakalama' in flat and 'a' in flat
    model = [v for row in book['Model İstatistikleri'].iter_rows() for v in (c.value for c in row) if v]
    assert 'Güneş · çatı' in model and 'K6 Isolation Forest' in model and 'yetersiz_örnek: production=3' in model


def test_k9_counts_only_with_power(engine):
    finds = pa.concat_tables([FINDS, findings([{'meter': 'b', 'check': 'K9', 'score': 1.0, 'reason': 'güç'}])])
    rows = _by_meter(facility_risk(engine, finds, FEATS, RiskConfig()))
    assert rows[('production', 'b')]['risk'] == 11                     # no power → K9 not applicable
    powered = pa.table({**{c: FEATS.column(c) for c in FEATS.column_names},
                        'power_kw': pa.array([10.0] * FEATS.num_rows)})
    rows = _by_meter(facility_risk(engine, finds, powered, RiskConfig()))
    # b (wind): K3 2×0.4 + K9 2×1.0 = 2.8 of 9 → 31
    assert rows[('production', 'b')]['risk'] == 31 and rows[('production', 'b')]['s_K9'] == 1.0


def test_k10_counts_only_with_baseline(engine):
    finds = pa.concat_tables([FINDS, findings([{'meter': 'a', 'check': 'K10', 'score': 1.0, 'reason': 'baz'}])])
    assert _by_meter(facility_risk(engine, finds, FEATS, RiskConfig()))[('production', 'a')]['risk'] == 50
    with_base = pa.table({**{c: FEATS.column(c) for c in FEATS.column_names},
                          'baseline_level': pa.array([0.5] * FEATS.num_rows)})
    row = _by_meter(facility_risk(engine, finds, with_base, RiskConfig()))[('production', 'a')]
    # a (solar): K1 3 + K2 1.8 + K8 0.2 + K10 2×1.0 = 7.0 of 12 → 58
    assert row['risk'] == 58 and row['s_K10'] == 1.0


def test_anomaly_periods_per_check(engine):
    """23.12: the risk list says which month each check fired in."""
    rows = _by_meter(facility_risk(engine, FINDS, FEATS, RiskConfig()))
    assert rows[('production', 'a')]['anomaly_periods'] == 'K1: 2026-11 · K2: 2026-10, 2026-11 · K8: 2026-11'
    assert rows[('consumption', 'c')]['anomaly_periods'] == 'K4: 2026-11'
