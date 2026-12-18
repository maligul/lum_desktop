"""v0.1.48 T1: saved reports (personal + shared) and pruning of stale fields."""
import json

import pytest

from lum_app.analysis.templates import TemplateError
from lum_app.analysis.workspace.fields import FieldCatalog
from lum_app.analysis.workspace.report import Calc, Dim, FieldRef, Filter, ReportSpec, Value, ValueFilter
from lum_app.analysis.workspace.saved import ReportStore, prune_spec
from lum_app.paths import RootLayout
from lum_app.storage.common_fields import DEFAULT_FIELDS

PROD = ('monthly_summary', 'production')
SPEC = ReportSpec(periods=('2026-11',), rows=(Dim(FieldRef(None, 'meter_id')),),
                  values=(Value(FieldRef(PROD, 'supply'), 'sum', 'Üretim'),))
CHART = {'kind': 'bar', 'view': 'chart'}


@pytest.fixture
def layout(tmp_path):
    layout = RootLayout(tmp_path / 'root')
    layout.ensure()
    return layout


def test_save_list_load_personal_and_shared(layout, tmp_path):
    store = ReportStore(tmp_path / 'cache', layout, user='ali')
    store.save('Kurum özeti', SPEC, CHART, shared=False)
    store.save('Kurum özeti', SPEC, {}, shared=True)
    assert [(r.name, r.shared, r.owner) for r in store.list()] == [
        ('Kurum özeti', False, 'ali'), ('Kurum özeti', True, 'ali')]
    assert store.load('Kurum özeti', shared=False) == (SPEC, CHART)
    assert (layout.root / 'shared' / 'reports').is_dir()
    assert (tmp_path / 'cache' / 'reports').is_dir()
    store.delete('Kurum özeti', shared=True)
    assert [r.shared for r in store.list()] == [False]


def test_shared_report_of_other_owner_refused(layout, tmp_path):
    """[RF-1]"""
    ReportStore(tmp_path / 'c1', layout, user='ayse').save('Ortak', SPEC, {}, shared=True)
    other = ReportStore(tmp_path / 'c2', layout, user='ali')
    with pytest.raises(TemplateError, match='ayse kullanıcısına ait'):
        other.save('Ortak', SPEC, CHART, shared=True)
    with pytest.raises(TemplateError, match='yalnız sahibi'):
        other.delete('Ortak', shared=True)
    assert other.load('Ortak', shared=True) == (SPEC, {})


def test_shared_needs_reachable_root(tmp_path):
    store = ReportStore(tmp_path / 'cache', RootLayout(tmp_path / 'missing'), user='ali')
    with pytest.raises(TemplateError, match='Ortak klasöre erişilemiyor'):
        store.save('X', SPEC, {}, shared=True)
    assert not (tmp_path / 'missing').exists()


def test_load_unknown_schema_ignored(layout, tmp_path):
    store = ReportStore(tmp_path / 'cache', layout, user='ali')
    store.save('A', SPEC, {}, shared=False)
    path = next((tmp_path / 'cache' / 'reports').glob('*.json'))
    doc = json.loads(path.read_text(encoding='utf-8'))
    doc['schema_version'] = 99
    path.write_text(json.dumps(doc), encoding='utf-8')
    assert store.list() == []
    with pytest.raises(TemplateError, match='bulunamadı'):
        store.load('A', shared=False)


def test_prune_spec_drops_missing_fields():
    """[RF-2]"""
    fields = {f.key: f for f in DEFAULT_FIELDS}
    snapshot = {'entries': {'monthly_summary': {'production': {
        'meterId': {'display_name': 'Sayaç', 'bindings': [{'field': 'meter_id', 'part': 0, 'rule': ''}]}}}}}
    catalog = FieldCatalog.build(snapshot, fields, {PROD: {'meterId': 'BIGINT', 'supply': 'DOUBLE'}})
    spec = ReportSpec(
        periods=('2026-11',),
        rows=(Dim(FieldRef(None, 'meter_id')), Dim(FieldRef(None, 'gone_field'))),
        values=(Value(FieldRef(PROD, 'supply'), 'sum', 'Üretim'),
                Value(FieldRef(PROD, 'oldColumn'), 'sum', 'Eski'),
                Value(FieldRef(PROD, 'Çift'), 'sum', 'Çift')),
        filters=(Filter(FieldRef(PROD, 'oldColumn'), 'eq', ('1',)),),
        value_filters=(ValueFilter('Eski', 'empty'),),
        calcs=(Calc('Çift', '[supply] * 2', 'row', PROD),))
    pruned, messages = prune_spec(spec, catalog, fields)
    assert pruned.rows == (Dim(FieldRef(None, 'meter_id')),)
    assert [v.label for v in pruned.values] == ['Üretim', 'Çift']
    assert pruned.filters == () and pruned.value_filters == ()
    assert messages == ["'gone_field' artık yok; raftan çıkarıldı",
                        "'oldColumn' artık yok; raftan çıkarıldı"]
