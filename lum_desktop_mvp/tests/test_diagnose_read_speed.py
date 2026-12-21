"""v0.1.49.post2: read-only read-speed probe."""
import importlib.util
from pathlib import Path
import sys

from test_risk_features import env  # noqa: F401

_SPEC = importlib.util.spec_from_file_location(
    'diagnose_read_speed', Path(__file__).resolve().parents[1] / 'scripts' / 'diagnose_read_speed.py')
module = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = module
_SPEC.loader.exec_module(module)


def test_read_speed_readonly_sections_and_timeout(env):
    layout, config = env['layout'], env['config']
    before = sorted(str(p) for p in layout.root.rglob('*'))
    seen = []
    lines = module.summarize(layout, config, '2026-11', echo=seen.append, timeout_s=60,
                             tables=(('hourly_detail', 'production'),))
    assert sorted(str(p) for p in layout.root.rglob('*')) == before
    assert seen == lines
    text = '\n'.join(lines)
    assert 'hourly_detail/production: 1 çekim, 1 dosya' in text
    assert 'satır (manifest): 96' in text
    for stage in ('1 meta sayım', '2 dar okuma', '3 güncel sürüm sayımı', '4 değer toplamı'):
        assert stage in text
    timed = module.summarize(layout, config, '2026-11', timeout_s=0, tables=(('hourly_detail', 'production'),))
    assert any('zaman aşımı' in line for line in timed)


def test_local_copy_stage_measures_and_cleans_up(env, tmp_path):
    layout, config = env['layout'], env['config']
    config.paths.local_cache_dir = str(tmp_path / 'cache')
    before = sorted(str(p) for p in layout.root.rglob('*'))
    text = '\n'.join(module.summarize(layout, config, '2026-11', timeout_s=60,
                                      tables=(('hourly_detail', 'production'),)))
    assert sorted(str(p) for p in layout.root.rglob('*')) == before          # share untouched
    assert '5 yerel kopya: 1 dosya' in text and 'MB/sn' in text
    assert '6 yerel dar okuma' in text
    assert not (tmp_path / 'cache' / 'read_speed_probe').exists()           # copies removed


def test_read_speed_reports_mirror(env, tmp_path):
    import threading
    from lum_app.storage.mirror import LocalMirror
    layout, config = env['layout'], env['config']
    mirror = LocalMirror(tmp_path / 'm', max_bytes=10**9)
    run = env['run_catalog'].list_runs(group='hourly_detail', period='2026-11')
    mirror.ensure(env['run_catalog'], layout, run, ['production'], cancel=threading.Event(),
                  progress=lambda *a: None)
    text = '\n'.join(module.summarize(layout, config, '2026-11', timeout_s=60, mirror=mirror,
                                      tables=(('hourly_detail', 'production'),)))
    assert 'Yerel önbellek: 1 çekim' in text
    assert '  yerelde: 1/1 dosya' in text
