"""v0.1.42 D2a: analysis sources, materialized results, export, templates."""
from __future__ import annotations

import hashlib
import json
import threading

import pytest

duckdb = pytest.importorskip('duckdb')

from lum_app.analysis.results import export_result, materialize  # noqa: E402
from lum_app.analysis.sources import (  # noqa: E402
    available_periods, available_sources, build_source,
)
from lum_app.analysis.spec import AnalysisSpec, Measure, SourceSpec, compile_analysis  # noqa: E402
from lum_app.analysis.templates import AnalysisTemplateStore, TemplateError  # noqa: E402
from lum_app.config import AppConfig  # noqa: E402
from lum_app.errors import QueryCancelledError  # noqa: E402
from lum_app.etl.run_store import RunStore  # noqa: E402
from lum_app.paths import RootLayout  # noqa: E402
from lum_app.storage import catalog as catalog_module  # noqa: E402
from lum_app.storage.catalog import RunCatalog  # noqa: E402
from lum_app.storage.query import QueryCancel, QueryEngine  # noqa: E402


def _hourly(layout, period, values, source='9001'):
    store = RunStore(layout, 'hourly_detail', period, parameters={'demo': True})
    rows = [{'_lum_source_id': source, 'date': f'{period}-01', 'hour': h, 'production': v}
            for h, v in enumerate(values)]
    store.commit_batch({'production': rows},
                       [{'dataset': 'production', 'source_id': source, 'status': 'success'}],
                       batch_name='b')
    store.finish()
    return store.run_id


def _monthly(layout, period, value):
    store = RunStore(layout, 'monthly_summary', period, parameters={'demo': True})
    store.commit_batch({'production': [{'_lum_source_id': 'A', 'meterId': 1, 'production': value}]},
                       [{'dataset': 'production', 'source_id': 'A', 'status': 'success'}],
                       batch_name='b')
    store.finish()
    return store.run_id


@pytest.fixture
def env(tmp_path):
    catalog_module.reset_manifest_cache()
    layout = RootLayout(tmp_path / 'shared')
    layout.ensure()
    engine = QueryEngine(threads=2)
    return layout, RunCatalog(layout), engine, AppConfig()


def test_sources_and_periods_from_catalog(env):
    layout, catalog, engine, config = env
    _hourly(layout, '2026-08', [1, 2])
    _monthly(layout, '2026-09', 5.0)
    runs = catalog.list_runs()
    keys = {(s.kind, s.group, s.dataset) for s in available_sources(runs)}
    assert ('dataset', 'hourly_detail', 'production') in keys
    assert ('dataset', 'monthly_summary', 'production') in keys
    assert available_periods(runs, 'dataset', 'hourly_detail', 'production') == ['2026-08']


def test_multi_period_union_and_hourly_latest_per_source(env):
    layout, catalog, engine, config = env
    old = _hourly(layout, '2026-08', [1, 2])
    new = _hourly(layout, '2026-08', [10, 20])           # re-extraction of the same source
    _hourly(layout, '2026-09', [100])
    spec = SourceSpec('dataset', 'hourly_detail', 'production', ('2026-08', '2026-09'))
    sql, run_ids = build_source(spec, catalog, engine, config)
    con = duckdb.connect()
    values = sorted(r[0] for r in con.execute(f'SELECT production FROM ({sql})').fetchall())
    assert values == [10, 20, 100]                       # old run superseded, like screen 4
    assert old in run_ids and new in run_ids


def test_missing_period_is_reported(env):
    layout, catalog, engine, config = env
    _hourly(layout, '2026-08', [1])
    from lum_app.errors import DatasetNotFoundError
    with pytest.raises(DatasetNotFoundError, match='2026-07'):
        build_source(SourceSpec('dataset', 'hourly_detail', 'production', ('2026-07',)),
                     catalog, engine, config)


def test_materialize_export_csv_parquet_and_cancel(env, tmp_path):
    layout, catalog, engine, config = env
    _hourly(layout, '2026-08', [1, 2, 3])
    base, _ = build_source(SourceSpec('dataset', 'hourly_detail', 'production', ('2026-08',)),
                           catalog, engine, config)
    compiled = compile_analysis(AnalysisSpec(group_by=['date'], measures=[Measure('production', 'sum')]),
                                base, engine.columns(base))
    result = materialize(engine, compiled.sql, tmp_path / 'cache')
    assert result.rows == 1 and result.path.is_file()
    source = engine.parquet_source([result.path])
    out_csv = tmp_path / 'r.csv'
    assert export_result(engine, source, (), out_csv, 'csv') == 1
    assert out_csv.read_text(encoding='utf-8').splitlines()[0] == 'date,Toplam production'
    out_pq = tmp_path / 'r.parquet'
    export_result(engine, source, (), out_pq, 'parquet', selected_columns=('Toplam production',))
    assert duckdb.connect().execute(f"SELECT * FROM '{out_pq}'").fetchall() == [(6.0,)]
    cancel = QueryCancel()
    cancel.cancel()
    with pytest.raises(QueryCancelledError):
        materialize(engine, compiled.sql, tmp_path / 'cache', cancel=cancel)


def test_materialize_keeps_cache_bounded(env, tmp_path):
    layout, catalog, engine, config = env
    cache = tmp_path / 'cache'
    for _ in range(14):
        materialize(engine, 'SELECT 1 AS x', cache, keep=5)
    assert len(list((cache / 'analysis_results').glob('*.parquet'))) == 5


def test_heavy_materialize_can_be_cancelled(env, tmp_path):
    layout, catalog, engine, config = env
    cancel = QueryCancel()
    threading.Timer(0.3, cancel.cancel).start()
    with pytest.raises(QueryCancelledError):
        materialize(engine, 'SELECT md5(CAST(range AS VARCHAR)) v FROM range(200000000) ORDER BY v',
                    tmp_path / 'cache', cancel=cancel)
    assert not list((tmp_path / 'cache' / 'analysis_results').glob('*.tmp*'))


def test_templates_personal_and_shared_with_owner_rule(env, tmp_path, monkeypatch):
    layout, catalog, engine, config = env
    spec = AnalysisSpec(source=SourceSpec('dataset', 'hourly_detail', 'production', ('2026-08',)),
                        group_by=['date'])
    store = AnalysisTemplateStore(tmp_path / 'cache', layout, user='ali')
    store.save('Günlük üretim', spec, shared=False)
    store.save('Günlük üretim', spec, shared=True)
    listed = {(t.name, t.shared, t.owner) for t in store.list()}
    assert listed == {('Günlük üretim', False, 'ali'), ('Günlük üretim', True, 'ali')}
    assert store.load('Günlük üretim', shared=True) == spec
    other = AnalysisTemplateStore(tmp_path / 'cache2', layout, user='ayse')
    assert [t.name for t in other.list() if t.shared] == ['Günlük üretim']
    with pytest.raises(TemplateError, match='ali'):
        other.save('Günlük üretim', spec, shared=True)
    with pytest.raises(TemplateError):
        other.delete('Günlük üretim', shared=True)
    store.delete('Günlük üretim', shared=True)
    assert [t.shared for t in store.list()] == [False]
    with pytest.raises(TemplateError):
        store.save('  ', spec, shared=False)


def test_shared_templates_never_create_missing_root(tmp_path):
    layout = RootLayout(tmp_path / 'missing')
    store = AnalysisTemplateStore(tmp_path / 'cache', layout, user='ali')
    assert [t for t in store.list() if t.shared] == []
    with pytest.raises(TemplateError):
        store.save('x', AnalysisSpec(), shared=True)
    assert not layout.root.exists()
