"""v0.1.46: read-only data model diagnosis."""
import importlib.util
from pathlib import Path
import sys

from lum_app.paths import RootLayout
from lum_app.storage.column_dictionary import ColumnDictionaryStore

_SPEC = importlib.util.spec_from_file_location(
    'diagnose_data_model', Path(__file__).resolve().parents[1] / 'scripts' / 'diagnose_data_model.py')
module = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = module
_SPEC.loader.exec_module(module)


def test_summary_reports_bindings_gaps_and_proposal_diff(tmp_path):
    layout = RootLayout(tmp_path / 'root')
    layout.ensure()
    store = ColumnDictionaryStore(layout)
    store.upsert_many([
        ('monthly_summary', 'production', 'taxNo',
         {'display_name': 'VKN', 'bindings': [{'field': 'facility_group', 'part': 0, 'rule': ''}]}),
        ('monthly_summary', 'production', 'supply', {'display_name': 'Üretim', 'unit': 'MWh'}),
        ('monthly_summary', 'consumption', 'meterId',
         {'display_name': 'Sayaç', 'bindings': [{'field': 'meter_id', 'part': 0, 'rule': ''}]}),
        ('monthly_summary', 'consumption', 'eic',
         {'display_name': 'EIC', 'bindings': [{'field': 'meter_id', 'part': 0, 'rule': 'eic_to_meter_id'}]}),
    ], expected_revision=0)
    before = sorted(p.name for p in (layout.root / 'metadata').iterdir())
    text = '\n'.join(module.summarize(layout))
    assert sorted(p.name for p in (layout.root / 'metadata').iterdir()) == before   # read-only
    assert 'sözlük revizyonu 4' in text
    assert 'ortak alan dosyası yok (varsayılanlar, 11 alan)' in text
    assert "!! monthly_summary/production: 'Tesis grubu' eksik parça: Grup No" in text
    assert "!! monthly_summary/consumption: 'meter_id' parça 0 birden fazla sütunda: eic, meterId" in text
    assert 'monthly_summary/production: kayıtlı 2, öneriden farklı 2' in text
    assert 'meter_id: 1 tablo' in text


def test_summary_lists_which_properties_differ_from_proposal(tmp_path):
    layout = RootLayout(tmp_path / 'root')
    layout.ensure()
    ColumnDictionaryStore(layout).upsert_many([
        ('monthly_summary', 'production', 'version',
         {'display_name': 'Versiyon', 'role': 'dimension', 'semantic_type': 'text',
          'default_aggregation': 'none'}),
    ], expected_revision=0)
    text = '\n'.join(module.summarize(layout))
    assert '== Öneriden farklı sütunlar ==' in text
    assert ("monthly_summary/production.version: semantic_type 'text' → öneri 'period'; "
            "role 'dimension' → öneri 'time'; description '' → öneri 'Düzeltme") in text
    assert 'versiyonu alır' not in text.split('== Öneriden farklı sütunlar ==')[1]   # shortened


def test_summary_flags_inconsistent_role_semantic_aggregation(tmp_path):
    layout = RootLayout(tmp_path / 'root')
    layout.ensure()
    ColumnDictionaryStore(layout).upsert_many([
        ('approved_meter', 'approved_meter', 'meterName',
         {'display_name': 'Sayaç Adı', 'role': 'time', 'semantic_type': 'price'}),
        ('approved_meter', 'approved_meter', 'city.key',
         {'display_name': 'İl', 'role': 'dimension', 'semantic_type': 'text',
          'default_aggregation': 'sum'}),
        ('approved_meter', 'approved_meter', 'withdrawal',
         {'display_name': 'Çekiş', 'role': 'measure', 'semantic_type': 'measure',
          'default_aggregation': 'sum'}),
    ], expected_revision=0)
    text = '\n'.join(module.summarize(layout))
    section = text.split('== Şüpheli tanımlar ==')[1].split('==')[0]
    assert "approved_meter/approved_meter.meterName: rol 'time' ama anlamsal tür 'price'" in section
    assert "approved_meter/approved_meter.city.key: rol 'dimension' ama toplama 'sum'" in section
    assert 'withdrawal' not in section


def test_suspicious_reasons_are_not_repeated(tmp_path):
    layout = RootLayout(tmp_path / 'root')
    layout.ensure()
    ColumnDictionaryStore(layout).upsert_many([
        ('approved_meter', 'approved_meter', 'withdrawal',
         {'display_name': 'Çekiş', 'role': 'time', 'semantic_type': 'measure'}),
    ], expected_revision=0)
    text = '\n'.join(module.summarize(layout))
    assert text.count("withdrawal: rol 'time' ama anlamsal tür 'measure'") == 1
