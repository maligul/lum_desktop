"""v0.1.47 T7: read-only analysis diagnosis."""
import importlib.util
from pathlib import Path
import sys

from lum_app.config import AppConfig
from lum_app.etl.run_store import RunStore
from lum_app.paths import RootLayout
from lum_app.storage import catalog as catalog_module
from lum_app.storage.column_dictionary import ColumnDictionaryStore

_SPEC = importlib.util.spec_from_file_location(
    'diagnose_analysis', Path(__file__).resolve().parents[1] / 'scripts' / 'diagnose_analysis.py')
module = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = module
_SPEC.loader.exec_module(module)


def _run(layout, group, dataset, rows, period='2026-11'):
    store = RunStore(layout, group, period)
    store.commit_batch({dataset: rows}, [{'dataset': dataset, 'source_id': 's', 'status': 'success'}],
                       batch_name='b')
    store.finish()


def _e(name, role='dimension', bindings=()):
    return {'display_name': name, 'role': role,
            'bindings': [{'field': f, 'part': p, 'rule': ''} for f, p in bindings]}


def test_diagnose_analysis_readonly_and_reports_matrix(tmp_path):
    catalog_module.reset_manifest_cache()
    layout = RootLayout(tmp_path / 'root')
    layout.ensure()
    _run(layout, 'monthly_summary', 'production', [
        {'_lum_source_id': 's', 'meterId': 1, 'supply': 5.0, 'taxNo': '0123456789', 'groupNo': 1}])
    _run(layout, 'monthly_summary', 'consumption', [
        {'_lum_source_id': 's', 'meterId': 1, 'withdrawal': 2.0, 'eic': '40Z000000000001A'}])
    ColumnDictionaryStore(layout).upsert_many([
        ('monthly_summary', 'production', 'meterId', _e('Sayaç', bindings=[('meter_id', 0)])),
        ('monthly_summary', 'production', 'supply', _e('Üretim', 'measure')),
        ('monthly_summary', 'production', 'taxNo', _e('VKN', bindings=[('facility_group', 0)])),
        ('monthly_summary', 'production', 'groupNo', _e('Grup', bindings=[('facility_group', 1)])),
        ('monthly_summary', 'production', '_lum_period', _e('Dönem', 'time', [('period_month', 0)])),
        ('monthly_summary', 'consumption', 'eic', _e('EIC', bindings=[('eic', 0)])),
        ('monthly_summary', 'consumption', 'readingCompany', _e('Kurum', bindings=[('reading_company', 0)])),
    ], expected_revision=0)
    config = AppConfig()
    config.paths.common_root_dir = str(layout.root)
    config.paths.local_cache_dir = str(tmp_path / 'cache')
    before = sorted(str(p) for p in layout.root.rglob('*'))
    lines = module.summarize(layout, config, None, run=True)
    assert sorted(str(p) for p in layout.root.rglob('*')) == before          # read-only
    text = '\n'.join(lines)
    assert 'dönem 2026-11' in text
    assert 'Ekran 1 · Aylık Üretim: görünen 4, gizli 5, tanımsız 0' in text
    assert 'eic: Ekran 1 · Aylık Tüketim=bağlı' in text
    assert 'reading_company: Ekran 1 · Aylık Tüketim=bağlı, sütun yok (readingCompany)' in text
    assert '[Tesis grubu × Σ üretim] satır 1' in text
    assert '[Dönem × #≠ sayaç] satır 1' in text


def _layout_with_data(tmp_path):
    catalog_module.reset_manifest_cache()
    layout = RootLayout(tmp_path / 'root')
    layout.ensure()
    _run(layout, 'monthly_summary', 'consumption', [
        {'_lum_source_id': 's', 'meterId': 1, 'readingCompany': 10, 'withdrawal': 1.0},
        {'_lum_source_id': 's', 'meterId': 1, 'readingCompany': 20, 'withdrawal': 1.0}])
    ColumnDictionaryStore(layout).upsert_many([
        ('monthly_summary', 'consumption', 'meterId', _e('Sayaç', bindings=[('meter_id', 0)])),
        ('monthly_summary', 'consumption', 'readingCompany', _e('Kurum', bindings=[('reading_company', 0)])),
        ('monthly_summary', 'consumption', '_lum_period', _e('Dönem', 'time', [('period_month', 0)])),
        ('approved_meter', 'approved_meter', 'meterId', _e('Sayaç', bindings=[('meter_id', 0)])),
        ('approved_meter', 'approved_meter', 'meterEic', _e('EIC', bindings=[('eic', 0)])),
    ], expected_revision=0)
    config = AppConfig()
    config.paths.common_root_dir = str(layout.root)
    config.paths.local_cache_dir = str(tmp_path / 'cache')
    return layout, config


def test_no_data_period_reported_once(tmp_path):
    layout, config = _layout_with_data(tmp_path)
    text = '\n'.join(module.summarize(layout, config, None, run=False))
    assert text.count('Ekran 2 · Onaylı Sayaç (ham): bu dönemde veri yok') == 1
    assert 'Onaylı Sayaç (ham)=bağlı, sütun yok' not in text


def test_card_section(tmp_path):
    layout, config = _layout_with_data(tmp_path)
    text = '\n'.join(module.summarize(layout, config, None, run=True))
    section = text.split('== Sayaç kartı ==')[1].split('\n==')[0]
    assert '1. Ekran 1 · Aylık Tüketim: Sayaç okuyan kurum' in section
    assert '2. Ekran 1 · Aylık Üretim: bu dönemde veri yok' in section
    assert "Sayaç okuyan kurum: 1 sayaçta dönem içinde birden fazla değer" in section
    assert 'Kayıtlı raporlar: kişisel 0, ortak 0' in text
