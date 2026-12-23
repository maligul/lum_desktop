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
    assert 'Şehir (Ekran 2): 1/2 üretim sayacında var' in text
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


def test_diagnose_risk_mirror_flag_reads_local(env, tmp_path):
    from lum_app.storage.mirror import LocalMirror, set_default_mirror
    layout, config = env['layout'], env['config']
    changes = [(g, d, c, e) for g, ds in _snapshot()['entries'].items() for d, cols in ds.items()
               for c, e in cols.items()]
    ColumnDictionaryStore(layout).upsert_many(changes, expected_revision=0)
    mirror = LocalMirror(tmp_path / 'm', max_bytes=10**9)
    before = sorted(str(p) for p in layout.root.rglob('*'))
    try:
        lines = module.summarize(layout, config, None, run=True, mirror=mirror)
        assert sorted(str(p) for p in layout.root.rglob('*')) == before      # no lease on the share
    finally:
        set_default_mirror(None)
    text = '\n'.join(lines)
    assert 'yerele alındı' in text and mirror.usage()['runs'] >= 2
    assert 'production: 2 sayaç' in text


def test_diagnose_risk_solar_hour_profile(env, tmp_path):
    layout, config = env['layout'], env['config']
    changes = [(g, d, c, e) for g, ds in _snapshot()['entries'].items() for d, cols in ds.items()
               for c, e in cols.items()]
    ColumnDictionaryStore(layout).upsert_many(changes, expected_revision=0)
    text = '\n'.join(module.summarize(layout, config, None, run=True))
    section = text.split('== Güneş saatlik profili (yerel saat) ==')[1]
    assert 'en yüksek ortalama: 06' in section          # fixture: 6..18 flat 5 kWh → first max hour 06
    assert '22:00 ' in section and 'gece saatlerinde veriş görülen sayaç-saat: 1' in section


def test_diagnose_risk_k5_k6_lines(env, tmp_path):
    """v0.1.51: monthly data coverage (which months are fetched) and K5/K6 in --run."""
    layout, config = env['layout'], env['config']
    changes = [(g, d, c, e) for g, ds in _snapshot()['entries'].items() for d, cols in ds.items()
               for c, e in cols.items()]
    ColumnDictionaryStore(layout).upsert_many(changes, expected_revision=0)
    before = sorted(str(p) for p in layout.root.rglob('*'))
    text = '\n'.join(module.summarize(layout, config, None, run=True))
    assert sorted(str(p) for p in layout.root.rglob('*')) == before           # still read-only
    assert '== Aylık veri kapsaması (son 13 ay) ==' in text
    assert '2026-11: Ekran 1 ✓ · Ekran 4 ✓ · Ekran 5 – · usulsüzlük kaydı 0' in text
    assert '2026-10: Ekran 1 ✓ · Ekran 4 – · Ekran 5 – · usulsüzlük kaydı 0' in text
    assert 'K5 geçmiş aylar: 2026-08 –, 2026-09 –, 2026-10 –' in text
    assert 'Usulsüzlük kaydı: 0 · tesisi bulunamayan: 0 · usulsüz tesis-ay: 0' in text
    assert 'K5 Usulsüzlük benzerliği: 0 bulgu' in text
    assert 'K6 Isolation Forest: 0 bulgu' in text and 'küçük_grup=3' in text      # A, 77 and C


def test_diagnose_risk_power_lines(env):
    """v0.1.52: power limit distribution and K9 in --run."""
    layout, config = env['layout'], env['config']
    changes = [(g, d, c, e) for g, ds in _snapshot()['entries'].items() for d, cols in ds.items()
               for c, e in cols.items()]
    ColumnDictionaryStore(layout).upsert_many(changes, expected_revision=0)
    text = '\n'.join(module.summarize(layout, config, None, run=True))
    assert 'Güç sınırı (üretim, gücü bilinen 2): güç üstü saati olan 0' in text
    assert 'tavan saati olan 0 (≥10 saat: 0)' in text
    assert 'Güç sınırı (tüketim, gücü bilinen 1): güç üstü saati olan 0 (≥3 saat: 0, toplam fazla 0 kWh) · (tüketim kırpılmaz; tavan saati bakılmaz)' in text
    assert 'K9 Güç sınırı: 0 bulgu' in text
    assert 'K10 baz profili: 0 güneş santrali' in text and 'K10 Güneş baz profili: 0 bulgu' in text
    assert 'Dağıtım bölgesi: ED 0 · ED altına alınan OSB 0, BÖLGE MÜDÜRLÜĞÜ 0, diğer 0 · eşlenemeyen 1 (Alfa)' in text
    assert "Ekran 1 üretim, tesisat no'lu (40Z olmayan) uniqueId: 1/2 sayaç" in text
    assert 'Ayın saatinden fazla saat (aynı saatte birden çok kayıt): üretim 0, tüketim 0' in text
    assert 'Üretim sınıfı (değerin 40Z kalıbına göre): arazi 1 (ör. 77, 77) · çatı 1' in text
