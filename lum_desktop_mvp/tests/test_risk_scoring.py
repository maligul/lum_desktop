"""v0.1.49 T4: facility risk, group summary, company findings, Excel."""
import openpyxl
import pyarrow as pa
import pytest

from lum_app.config import RiskConfig
from lum_app.risk.checks import FINDING_COLUMNS
from lum_app.risk.report import write_excel
from lum_app.risk.scoring import RISK_COLUMNS, company_findings, facility_risk, group_summary
from lum_app.storage.query import QueryEngine
from test_risk_checks import features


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
                               'Kurum Bulguları']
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
