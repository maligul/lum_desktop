import json
import pytest
pytest.importorskip('duckdb')
from lum_app.paths import RootLayout
from lum_app.storage.catalog import RunCatalog


def _run(layout, run_id):
    layout.run_manifests.mkdir(parents=True, exist_ok=True)
    (layout.run_manifests / f'{run_id}.json').write_text(json.dumps({
        'run_id': run_id, 'group': 'monthly_summary', 'period': '2026-09',
        'status': 'success', 'extracted_at': '2026-10-27T10:00:00+03:00',
        'started_at': '2026-10-27T10:00:00+03:00', 'datasets': {},
    }), encoding='utf-8')


def test_gui_catalog_caches_manifests_until_explicit_invalidation(tmp_path):
    layout = RootLayout(tmp_path / 'shared')
    _run(layout, 'r-first')
    left = RunCatalog(layout, cache_ttl=60)
    right = RunCatalog(layout, cache_ttl=60)
    assert [r.run_id for r in left.list_runs()] == ['r-first']
    _run(layout, 'r-second')
    assert len(right.list_runs()) == 1
    right.invalidate_cache()
    assert {r.run_id for r in left.list_runs()} == {'r-first', 'r-second'}


def test_uncached_catalog_reads_new_runs_immediately(tmp_path):
    layout = RootLayout(tmp_path / 'shared')
    _run(layout, 'r-first')
    catalog = RunCatalog(layout)
    assert len(catalog.list_runs()) == 1
    _run(layout, 'r-second')
    assert len(catalog.list_runs()) == 2


def test_cache_freshness_is_exposed_for_navigation(tmp_path):
    layout = RootLayout(tmp_path / 'another-shared')
    _run(layout, 'r-first')
    cache = RunCatalog(layout, cache_ttl=60)
    assert cache.cache_is_stale() is True
    cache.list_runs()
    assert cache.cache_is_stale() is False
    cache.invalidate_cache()
    assert cache.cache_is_stale() is True
