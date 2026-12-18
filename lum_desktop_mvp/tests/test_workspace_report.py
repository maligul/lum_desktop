"""v0.1.47 T2: report model."""
import json

from lum_app.analysis.workspace.fields import Field
from lum_app.analysis.workspace.report import (
    Calc, Dim, FieldRef, Filter, ReportSpec, Value, ValueFilter, default_label,
)

PROD = ('monthly_summary', 'production')
SUPPLY = FieldRef(PROD, 'supply')
COMPANY = FieldRef(None, 'reading_company')


def _spec(**changes):
    base = dict(periods=('2026-11',), rows=(Dim(COMPANY),), columns=(),
                values=(Value(SUPPLY, 'sum', 'Üretim'),), filters=(), value_filters=(), calcs=())
    base.update(changes)
    return ReportSpec(**base)


def test_round_trip_json():
    spec = _spec(columns=(Dim(FieldRef(None, 'period_month'), 'year'),),
                 filters=(Filter(FieldRef(PROD, 'city'), 'in', ('Ankara', 'İzmir')),),
                 value_filters=(ValueFilter('Üretim', 'gt', ('10',)),),
                 calcs=(Calc('Fark', '[Üretim] - 1', 'summary', None),
                        Calc('Net', '[supply] * 2', 'row', PROD)),
                 values=(Value(SUPPLY, 'sum', 'Üretim', 'MWh'),))
    text = json.dumps(spec.to_dict(), ensure_ascii=False)
    assert ReportSpec.from_dict(json.loads(text)) == spec
    assert json.loads(text)['schema'] == 1


def test_validate_messages():
    assert _spec().validate() == []
    assert _spec(periods=()).validate() == ['En az bir dönem seçin.']
    assert _spec(values=()).validate() == ['Değerler rafına en az bir ölçü ekleyin.']
    assert _spec(rows=(Dim(COMPANY), Dim(COMPANY))).validate() == [
        "'reading_company' rafa iki kez eklenmiş."]
    two = (Dim(FieldRef(None, 'period_month')), Dim(FieldRef(None, 'hour')))
    assert _spec(columns=two).validate() == ['Sütunlar rafında en fazla bir alan olabilir.']
    assert _spec(values=(Value(SUPPLY, 'sum', 'A'), Value(SUPPLY, 'max', 'A'))).validate() == [
        "'A' adı iki değerde kullanılmış."]
    assert _spec(calcs=(Calc('Üretim', '1', 'summary', None),)).validate() == [
        "'Üretim' hesaplanan alan adı bir değerle aynı."]
    assert _spec(calcs=(Calc('X', '1', 'row', None),)).validate() == [
        "'X' satır düzeyi hesaplanan alan için tablo seçilmeli."]
    assert _spec(filters=(Filter(SUPPLY, 'like', ()),)).validate() == [
        "Bilinmeyen filtre işlemi: like"]


def test_default_label():
    field = Field(PROD, 'supply', 'Üretim', 'measure')
    assert default_label(Value(SUPPLY, 'sum'), field, 'Ekran 1 · Aylık Üretim') == \
        'Σ Üretim (Ekran 1 · Aylık Üretim)'
    assert default_label(Value(SUPPLY, 'distinct_count'), field, 'T') == '#≠ Üretim (T)'
