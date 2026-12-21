"""v0.1.49 T6: read-only risk diagnosis."""
import importlib.util
from pathlib import Path
import sys

from lum_app.storage.column_dictionary import ColumnDictionaryStore
from test_risk_features import _snapshot, env  # noqa: F401

_SPEC = importlib.util.spec_from_file_location(
    'diagnose_risk', Path(__file__).resolve().parents[1] / 'scripts' / 'diagnose_risk.py')
module = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = module
_SPEC.loader.exec_module(module)


def test_diagnose_risk_readonly_and_sections(env, tmp_path):
    layout, config = env['layout'], env['config']
    changes = [(g, d, c, e) for g, ds in _snapshot()['entries'].items() for d, cols in ds.items()
               for c, e in cols.items()]
    ColumnDictionaryStore(layout).upsert_many(changes, expected_revision=0)
    config.paths.common_root_dir = str(layout.root)
    config.paths.local_cache_dir = str(tmp_path / 'cache')
    before = sorted(str(p) for p in layout.root.rglob('*'))
    text = '\n'.join(module.summarize(layout, config, None, run=True))
    assert sorted(str(p) for p in layout.root.rglob('*')) == before           # read-only
    assert 'dönem 2026-11' in text
    assert 'Güneş: 1 sayaç ✓ güneş' in text and 'Rüzgar: 1 sayaç' in text
    assert 'Üretim kurulu güç: 2 sayaç, boş/0: 0' in text
    assert 'Bölge (Ekran 2): 1/2 üretim sayacında var' in text
    assert "500 saatten az: üretim 2/2" in text
    assert 'K1 Gece güneş üretimi: 0 bulgu' in text


def test_diagnose_risk_streams_lines_and_times_out(env, tmp_path):
    layout, config = env['layout'], env['config']
    changes = [(g, d, c, e) for g, ds in _snapshot()['entries'].items() for d, cols in ds.items()
               for c, e in cols.items()]
    ColumnDictionaryStore(layout).upsert_many(changes, expected_revision=0)
    seen = []
    lines = module.summarize(layout, config, None, run=True, echo=seen.append, timeout_s=0)
    assert seen == lines                                     # every line printed as it is produced
    assert any('zaman aşımı' in line for line in lines)
    assert any(line.startswith('Ekran 4 satır sayısı:') for line in lines)
