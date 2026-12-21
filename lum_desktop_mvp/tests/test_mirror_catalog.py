"""v0.1.50 T2: the catalog reads local copies."""
import threading

import pytest

from lum_app.analysis.sources import build_source
from lum_app.analysis.spec import SourceSpec
from lum_app.config import AppConfig, load_config, validate_config
from lum_app.errors import ConfigurationError, DatasetNotFoundError
from lum_app.storage import catalog as catalog_module
from lum_app.storage.catalog import RunCatalog
from lum_app.storage.mirror import LocalMirror, configure_mirror, set_default_mirror
from lum_app.storage.query import QueryEngine
from test_mirror import env  # noqa: F401


@pytest.fixture(autouse=True)
def _reset():
    yield
    set_default_mirror(None)


def _mirror(env):
    layout, catalog, mirror, _ = env
    run = catalog.list_runs(group='hourly_detail')[0]
    mirror.ensure(catalog, layout, [run], ['production'], cancel=threading.Event(), progress=lambda *a: None)
    set_default_mirror(mirror)
    return run


def test_files_use_local_copy_when_present(env):
    layout, catalog, mirror, _ = env
    run = catalog.list_runs(group='hourly_detail')[0]
    share = catalog.files(run, 'production')
    _mirror(env)
    local = catalog.files(run, 'production')
    assert all(str(p).startswith(str(mirror.root)) for p in local)
    assert catalog.share_files(run, 'production') == share


def test_trashed_run_still_raises(env, monkeypatch):
    """[RF-4]"""
    layout, catalog, mirror, _ = env
    run = _mirror(env)
    monkeypatch.setattr(catalog, '_tombstone_ids', lambda: {run.run_id})
    with pytest.raises(DatasetNotFoundError):
        catalog.files(run, 'production')


def test_disabled_mirror_identical(env):
    """[RF-5]"""
    layout, catalog, mirror, _ = env
    run = _mirror(env)
    set_default_mirror(None)
    assert catalog.files(run, 'production') == catalog.share_files(run, 'production')


def test_build_source_reads_local(env):
    layout, catalog, mirror, _ = env
    _mirror(env)
    sql, _ids = build_source(SourceSpec('dataset', 'hourly_detail', 'production', ('2026-11',)), catalog,
                             QueryEngine(threads=1), AppConfig())
    assert str(mirror.root).replace('\\', '/') in sql.replace('\\', '/')
    with QueryEngine(threads=1).connect() as connection:
        assert connection.execute(f'SELECT count(*) FROM ({sql})').fetchone()[0] == 200


def test_config_defaults_and_validation(tmp_path):
    path = tmp_path / 'config.toml'
    path.write_text(f"[paths]\ncommon_root_dir = '{tmp_path.as_posix()}'\nlocal_cache_dir = "
                    f"'{(tmp_path / 'c').as_posix()}'\n", encoding='utf-8')
    config = load_config(path)
    assert config.desktop.mirror_enabled is True and config.desktop.mirror_max_gb == 20.0
    mirror = configure_mirror(config)
    assert mirror is not None and mirror.max_bytes == 20 * 10**9
    config.desktop.mirror_enabled = False
    assert configure_mirror(config) is None
    config.desktop.mirror_max_gb = 0
    with pytest.raises(ConfigurationError, match='mirror_max_gb'):
        validate_config(config)


def test_merge_diagnostics_paths_stay_on_share(env):
    from lum_app.storage.merge_diagnostics import _safe_paths
    layout, catalog, mirror, _ = env
    run = _mirror(env)
    paths = _safe_paths(layout, catalog, run, 'production')
    assert paths and all(str(p).startswith(str(layout.root.resolve())) for p in paths)
