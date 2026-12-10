"""v0.1.43: joined analyses end to end on real run files, plus publishing."""
from __future__ import annotations

import json

import pytest

duckdb = pytest.importorskip('duckdb')

from lum_app.analysis import pipeline  # noqa: E402
from lum_app.analysis.publish import publish_result, topics  # noqa: E402
from lum_app.analysis.spec import (  # noqa: E402
    AnalysisSpec, JoinStep, KeyPair, Measure, SourceSpec, TableSpec,
)
from lum_app.config import AppConfig  # noqa: E402
from lum_app.etl.run_store import RunStore  # noqa: E402
from lum_app.paths import RootLayout  # noqa: E402
from lum_app.storage import catalog as catalog_module  # noqa: E402
from lum_app.storage.catalog import RunCatalog  # noqa: E402
from lum_app.storage.query import QueryEngine  # noqa: E402


def _run(layout, group, period, dataset, rows):
    store = RunStore(layout, group, period, parameters={'demo': True})
    store.commit_batch({dataset: rows},
                       [{'dataset': dataset, 'source_id': 's', 'status': 'success'}], batch_name='b')
    store.finish()


@pytest.fixture
def env(tmp_path):
    catalog_module.reset_manifest_cache()
    layout = RootLayout(tmp_path / 'shared')
    layout.ensure()
    for period, scale in (('2026-10', 1.0), ('2026-11', 2.0)):
        _run(layout, 'monthly_summary', period, 'production',
             [{'_lum_source_id': 's', 'meterId': m, 'supply': 100.0 * m * scale} for m in (1, 2, 3)])
    # Screen 2 normalised: meterId stored as text, meter 2 twice (duplicate key).
    _run(layout, 'approved_meter', '2026-11', 'approved_meter_normalized',
         [{'_lum_source_id': 's', 'meterId': str(m), 'supply': v}
          for m, v in (('1', 190.0), ('2', 400.0), ('2', 1.0), ('7', 5.0))])
    return layout, RunCatalog(layout), QueryEngine(threads=2), AppConfig()


def src(group, dataset, *periods):
    return SourceSpec('dataset', group, dataset, periods)


def test_same_source_two_periods_month_over_month(env, tmp_path):
    layout, catalog, engine, config = env
    spec = AnalysisSpec(
        tables=[TableSpec('Ekim', src('monthly_summary', 'production', '2026-10')),
                TableSpec('Kasım', src('monthly_summary', 'production', '2026-11'))],
        joins=[JoinStep('Kasım', 'inner', [KeyPair('meterId', 'meterId', 'number')])],
        calcs=[], measures=[Measure('Kasım.supply', 'sum'), Measure('Ekim.supply', 'sum')])
    prepared = pipeline.prepare(spec, catalog, engine, config)
    assert set(prepared.run_ids) == set(pipeline.all_run_ids(spec, catalog))
    outcome = pipeline.run(spec, prepared, engine, tmp_path / 'cache')
    rows = duckdb.connect().execute(f"SELECT * FROM '{outcome.result.path}'").fetchall()
    assert rows == [(1200.0, 600.0)]
    assert not outcome.audits[0][2].multiplies_rows


def test_duplicate_keys_need_confirmation_then_run(env, tmp_path):
    layout, catalog, engine, config = env
    step = JoinStep('Sayaç', 'left', [KeyPair('meterId', 'meterId', 'number')])
    spec = AnalysisSpec(tables=[TableSpec('Özet', src('monthly_summary', 'production', '2026-11')),
                                TableSpec('Sayaç', src('approved_meter', 'approved_meter_normalized', '2026-11'))],
                        joins=[step])
    prepared = pipeline.prepare(spec, catalog, engine, config)
    with pytest.raises(pipeline.NeedsConfirmation) as info:
        pipeline.run(spec, prepared, engine, tmp_path / 'cache')
    audit = info.value.audits[0][2]
    assert (audit.left_rows, audit.left_matched, audit.right_duplicate_keys) == (3, 2, 1)
    allowed = AnalysisSpec(tables=spec.tables, joins=[JoinStep(step.right, step.how, step.keys, True)])
    outcome = pipeline.run(allowed, pipeline.prepare(allowed, catalog, engine, config), engine,
                           tmp_path / 'cache')
    assert outcome.result.rows == 4            # meter 2 doubled, meter 3 unmatched kept


def test_missing_table_period_names_the_table(env):
    layout, catalog, engine, config = env
    spec = AnalysisSpec(tables=[TableSpec('Özet', src('monthly_summary', 'production', '2026-11')),
                                TableSpec('Sayaç', src('approved_meter', 'approved_meter_normalized', '2026-10'))],
                        joins=[JoinStep('Sayaç', 'inner', [KeyPair('meterId', 'meterId', 'number')])])
    from lum_app.errors import DatasetNotFoundError
    with pytest.raises(DatasetNotFoundError, match='Sayaç'):
        pipeline.all_run_ids(spec, catalog)


def test_publish_stable_and_dated_with_description(env, tmp_path):
    layout, catalog, engine, config = env
    spec = AnalysisSpec(tables=[TableSpec('A', src('monthly_summary', 'production', '2026-11'))],
                        group_by=['meterId'], measures=[Measure('supply', 'sum')])
    outcome = pipeline.run(spec, pipeline.prepare(spec, catalog, engine, config), engine, tmp_path / 'c')
    source = engine.parquet_source([outcome.result.path])
    path, rows = publish_result(engine, layout, source, (), topic='Kayıp Analizi', name='Aylık özet',
                                fmt='csv', stable=True, description={'analysis': spec.to_json()})
    assert path == layout.root / 'yayin' / 'Kayıp Analizi' / 'Aylık özet.csv' and rows == 3
    assert path.read_text(encoding='utf-8').splitlines()[0] == 'meterId,Toplam supply'
    meta = json.loads(path.with_suffix('.json').read_text(encoding='utf-8'))
    assert meta['rows'] == 3 and meta['analysis']['tables'][0]['alias'] == 'A'
    publish_result(engine, layout, source, (), topic='Kayıp Analizi', name='Aylık özet',
                   fmt='csv', stable=True, description={})            # replaced, not duplicated
    dated, _ = publish_result(engine, layout, source, (), topic='Kayıp Analizi', name='Aylık özet',
                              fmt='parquet', stable=False, description={})
    assert dated.name.startswith('Aylık özet_') and dated.suffix == '.parquet'
    assert topics(layout) == ['Kayıp Analizi']
    assert sorted(p.name for p in path.parent.glob('*.csv')) == ['Aylık özet.csv']


@pytest.mark.parametrize('topic', ['../dışarı', '..', '   '])
def test_publish_rejects_escape_and_empty_names(env, tmp_path, topic):
    layout, catalog, engine, config = env
    if topic.strip(' .') and '/' in topic:
        path, _ = publish_result(engine, layout, 'SELECT 1 AS x', (), topic=topic, name='n',
                                 fmt='csv', stable=True, description={})
        assert path.parent.parent == layout.root / 'yayin'      # slash removed, stays inside
    else:
        with pytest.raises(ValueError):
            publish_result(engine, layout, 'SELECT 1 AS x', (), topic=topic, name='n',
                           fmt='csv', stable=True, description={})


def test_publish_never_creates_missing_root(tmp_path):
    from lum_app.errors import DatasetNotFoundError
    layout = RootLayout(tmp_path / 'missing')
    with pytest.raises(DatasetNotFoundError):
        publish_result(QueryEngine(threads=1), layout, 'SELECT 1 AS x', (), topic='t', name='n',
                       fmt='csv', stable=True, description={})
    assert not layout.root.exists()


def test_presets_build_valid_runnable_definitions(env, tmp_path):
    from lum_app.analysis.joins import combine_tables
    from lum_app.analysis.presets import build_preset, preset_names
    from lum_app.analysis.spec import compile_analysis
    from lum_app.storage.query import ColumnInfo
    layout, catalog, engine, config = env
    runs = catalog.list_runs()
    spec, message = build_preset('1+2 Özet Üretim ⟷ Onaylı Sayaç (meterId)', runs)
    assert spec is not None and spec.tables[0].source.periods == ('2026-11',)
    with pytest.raises(pipeline.NeedsConfirmation):      # meter 2 is duplicated in the fixture
        pipeline.run(spec, pipeline.prepare(spec, catalog, engine, config), engine, tmp_path / 'c')
    missing, text = build_preset('4+5 Saatlik Tüketim ⟷ Onaylı Sayaç Saatlik (EIC + saat)', runs)
    assert missing is None and 'ortak dönem' in text
    # 4+5 keys/formulas compile against the real column names (08.12 schema dump).
    s4 = (ColumnInfo('eic', 'VARCHAR'), ColumnInfo('effectiveDate', 'VARCHAR'),
          ColumnInfo('withdrawal', 'DOUBLE'))
    s5 = (ColumnInfo('meterEic', 'VARCHAR'), ColumnInfo('effectiveDate', 'VARCHAR'),
          ColumnInfo('withdrawal', 'VARCHAR'))
    from lum_app.analysis.presets import PRESETS
    hourly = PRESETS['4+5 Saatlik Tüketim ⟷ Onaylı Sayaç Saatlik (EIC + saat)'][0]('2026-11')
    combined = combine_tables(hourly, {'S4': ('SELECT 1', s4), 'S5': ('SELECT 1', s5)})
    compile_analysis(hourly, combined.sql, combined.columns)
    assert len(preset_names()) == 3
