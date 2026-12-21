"""v0.1.50 T1: local mirror of completed runs."""
import os
import threading

import pytest

from lum_app.etl.run_store import RunStore
from lum_app.paths import RootLayout
from lum_app.storage import catalog as catalog_module
from lum_app.storage.catalog import RunCatalog
from lum_app.storage.mirror import LocalMirror, MirrorError


def _run(layout, period='2026-11', rows=200):
    store = RunStore(layout, 'hourly_detail', period)
    store.commit_batch({'production': [{'_lum_source_id': f's{i}', 'supply': float(i)} for i in range(rows)]},
                       [{'dataset': 'production', 'source_id': 's', 'status': 'success'}], batch_name='b')
    store.finish()


@pytest.fixture
def env(tmp_path):
    catalog_module.reset_manifest_cache()
    layout = RootLayout(tmp_path / 'root')
    layout.ensure()
    _run(layout)
    catalog = RunCatalog(layout)
    mirror = LocalMirror(tmp_path / 'cache', max_bytes=10**9)
    return layout, catalog, mirror, tmp_path


def _files(catalog):
    run = catalog.list_runs(group='hourly_detail')[0]
    return run, catalog.files(run, 'production')


def _snapshot(root):
    # the read lease (locks/) is the app's normal read bookkeeping; data and manifests must not change
    return sorted((str(p), p.stat().st_size) for p in root.rglob('*')
                  if p.is_file() and 'locks' not in p.relative_to(root).parts)


def test_ensure_copies_and_local_path_hits(env):
    layout, catalog, mirror, _ = env
    run, files = _files(catalog)
    assert all(mirror.local_path(run, f) is None for f in files)
    assert [m[2] for m in mirror.missing(catalog, [run], ['production'])] == files
    progress = []
    result = mirror.ensure(catalog, layout, [run], ['production'], cancel=threading.Event(),
                           progress=lambda done, total, text: progress.append((done, total)))
    assert result.copied_files == len(files) and result.copied_bytes == sum(f.stat().st_size for f in files)
    for share in files:
        local = mirror.local_path(run, share)
        assert local is not None and local.read_bytes() == share.read_bytes()
        assert str(local).startswith(str(mirror.root))
    assert progress[-1][0] == progress[-1][1]
    again = mirror.ensure(catalog, layout, [run], ['production'], cancel=threading.Event(),
                          progress=lambda *a: None)
    assert again.copied_files == 0 and again.skipped_existing == len(files)


def test_manifest_change_invalidates_run(env):
    """[RF-1] a run whose manifest changed after copying is not read from the mirror."""
    layout, catalog, mirror, _ = env
    run, files = _files(catalog)
    mirror.ensure(catalog, layout, [run], ['production'], cancel=threading.Event(), progress=lambda *a: None)
    text = run.manifest_path.read_text(encoding='utf-8')
    run.manifest_path.write_text(text + ' ', encoding='utf-8')
    mirror.forget_stamps()
    assert mirror.local_path(run, files[0]) is None
    assert mirror.missing(catalog, [run], ['production'])


def test_cancel_leaves_no_partial_and_resumes(env, monkeypatch):
    """[RF-2]"""
    layout, catalog, mirror, _ = env
    run, files = _files(catalog)
    cancel = threading.Event()
    monkeypatch.setattr('lum_app.storage.mirror.CHUNK', 16)
    calls = {'n': 0}
    real = mirror._chunk_done

    def stop_after_first_chunk(*args):
        calls['n'] += 1
        cancel.set()
        return real(*args)
    monkeypatch.setattr(mirror, '_chunk_done', stop_after_first_chunk)
    result = mirror.ensure(catalog, layout, [run], ['production'], cancel=cancel, progress=lambda *a: None)
    assert result.cancelled is True
    assert not list(mirror.root.rglob('*.part'))
    assert all(mirror.local_path(run, f) is None for f in files)
    monkeypatch.setattr(mirror, '_chunk_done', real)
    done = mirror.ensure(catalog, layout, [run], ['production'], cancel=threading.Event(),
                         progress=lambda *a: None)
    assert done.copied_files == len(files)


def test_oserror_message_and_cleanup(env, monkeypatch):
    """[RF-3]"""
    layout, catalog, mirror, _ = env
    run, files = _files(catalog)

    def boom(*args, **kwargs):
        raise OSError(28, 'No space left on device')
    monkeypatch.setattr(mirror, '_open_target', boom)
    with pytest.raises(MirrorError, match='Yerel önbelleğe kopyalanamadı'):
        mirror.ensure(catalog, layout, [run], ['production'], cancel=threading.Event(), progress=lambda *a: None)
    assert not list(mirror.root.rglob('*.part'))


def test_prune_drops_unknown_runs_then_lru(env):
    layout, catalog, mirror, tmp_path = env
    _run(layout, period='2026-10')
    catalog_module.reset_manifest_cache()
    catalog = RunCatalog(layout)
    runs = catalog.list_runs(group='hourly_detail')
    mirror.ensure(catalog, layout, runs, ['production'], cancel=threading.Event(), progress=lambda *a: None)
    (mirror.root / 'r-gone').mkdir()
    (mirror.root / 'r-gone' / 'x.parquet').write_bytes(b'x' * 10)
    assert mirror.prune(catalog) >= 10
    assert not (mirror.root / 'r-gone').exists()
    per_run = mirror.usage()['bytes'] // 2
    old, new = sorted(runs, key=lambda r: r.period)
    os.utime(mirror.root / old.run_id / '.used', (1, 1))
    mirror.max_bytes = per_run + 1
    mirror.prune(catalog)
    assert not (mirror.root / old.run_id).exists() and (mirror.root / new.run_id).exists()


def test_share_untouched(env):
    layout, catalog, mirror, _ = env
    run, _files_ = _files(catalog)
    before = _snapshot(layout.root)
    mirror.ensure(catalog, layout, [run], ['production'], cancel=threading.Event(), progress=lambda *a: None)
    assert _snapshot(layout.root) == before
    assert mirror.usage()['runs'] == 1
    mirror.clear()
    assert mirror.usage() == {'runs': 0, 'files': 0, 'bytes': 0}
