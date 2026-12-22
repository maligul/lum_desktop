"""v0.1.52.post4: read-only duplicate-hour diagnosis (23.12: meters with 1.440–2.880 hours in a month)."""
import importlib.util
import sys
from pathlib import Path

from test_risk_features import A, _common, _snapshot, _ts, env  # noqa: F401

from lum_app.etl.run_store import RunStore
from lum_app.storage import catalog as catalog_module
from lum_app.storage.column_dictionary import ColumnDictionaryStore

_SPEC = importlib.util.spec_from_file_location(
    'diagnose_duplicates', Path(__file__).resolve().parents[1] / 'scripts' / 'diagnose_duplicates.py')
module = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = module
_SPEC.loader.exec_module(module)


def _run_with_source(layout, rows, source_id, extra=None):
    store = RunStore(layout, 'hourly_detail', '2026-11')
    store.commit_batch({'production': [{'_lum_source_id': source_id, **(extra or {}), **r} for r in rows]},
                       [{'dataset': 'production', 'source_id': source_id, 'status': 'success'}], batch_name='b')
    store.finish()


def _a_rows(value=5.0, version=1):
    return [{**_common(1, A, 'Güneş', 10.0), 'effectiveDate': _ts(day, hour), 'supply': value,
             'withdrawal': 0.0, 'version': version} for day in (1, 2) for hour in range(24)]


def _text(env):
    layout, config = env['layout'], env['config']
    changes = [(g, d, c, e) for g, ds in _snapshot()['entries'].items() for d, cols in ds.items()
               for c, e in cols.items()]
    ColumnDictionaryStore(layout).upsert_many(changes, expected_revision=0)
    catalog_module.reset_manifest_cache()
    before = sorted(str(p) for p in layout.root.rglob('*'))
    text = '\n'.join(module.summarize(layout, config, '2026-11', kinds=('production',)))
    assert sorted(str(p) for p in layout.root.rglob('*')) == before          # read-only
    return text


def test_duplicates_from_a_second_source_id(env):
    """A second request (another source id, another version) for the same meter keeps both in the analysis."""
    _run_with_source(env['layout'], _a_rows(value=7.0, version=2), 's2')
    text = _text(env)
    assert '== 1. Çekimler ==' in text
    assert 'farklı kaynak kimlikleriyle (analizde de kalır): 48' in text
    assert 'birden çok satırlı sayaç-saat: 48 (2 kat: 48)' in text
    assert 'değeri birebir aynı olan: 0 · farklı değerli: 48' in text
    assert 'aynı saatte birden çok satırı olan sayaç: 1' in text
    assert '_lum_source_id 48 · _lum_extracted_at 48 · supply 48' in text
    assert f'{A}: 96 satır / 48 saat · kaynak kimliği 2 · detay - · versiyon 1 (2)' in text
    assert f'Ekran 1 {A}: 1 satır · detay kimliği - · versiyon -' in text


def test_refetch_with_same_source_is_not_a_duplicate(env):
    """The same source id fetched again: raw data has it twice, the analysis keeps only the newest."""
    _run_with_source(env['layout'], _a_rows(), 's')
    text = _text(env)
    assert 'farklı çekimlerde aynı kaynak kimliği (normal; analiz son çekimi alır): 48' in text
    assert 'birden çok satırlı sayaç-saat: 0 (-)' in text
    assert '== 4.' not in text
