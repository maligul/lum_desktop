"""v0.1.47 T4: running, pivoting and exporting a planned report."""
import threading

import openpyxl
import pytest

from lum_app.analysis.workspace.planner import Plan
from lum_app.analysis.workspace.runner import export_report, run_report
from lum_app.errors import QueryCancelledError
from lum_app.paths import RootLayout
from lum_app.storage.query import QueryCancel, QueryEngine


@pytest.fixture
def env(tmp_path):
    layout = RootLayout(tmp_path / 'root')
    layout.ensure()
    return layout, QueryEngine(threads=2), tmp_path / 'cache'


def _plan(sql, columns, dims=(), pivot=None):
    return Plan(sql, (), tuple(columns), ('uyarı',), False, tuple(dims), pivot,
                tuple(c for c in columns if c not in dims and c != pivot) if pivot else ())


SMALL = ("SELECT * FROM (VALUES ('10', 'Ankara', 5.0), ('10', 'İzmir', 2.0), ('20', 'Ankara', 1.0)) "
         "t(\"Kurum\", \"İl\", \"Üretim\")")


def _read(engine, path):
    connection = engine.connect()
    try:
        cursor = connection.execute(f"SELECT * FROM read_parquet('{path}') ORDER BY 1")
        return [d[0] for d in cursor.description], cursor.fetchall()
    finally:
        connection.close()


def test_run_materializes_and_counts(env):
    layout, engine, cache = env
    result = run_report(_plan(SMALL, ['Kurum', 'İl', 'Üretim']), engine, layout, cache, QueryCancel())
    assert result.rows == 3 and result.path.exists()
    assert result.warnings == ('uyarı',)


def test_pivot_and_pivot_cap(env):
    """[RF-3] Sütunlar pivot; more than 200 distinct column values → no pivot + warning."""
    layout, engine, cache = env
    result = run_report(_plan(SMALL, ['Kurum', 'İl', 'Üretim'], ['Kurum'], 'İl'),
                        engine, layout, cache, QueryCancel())
    names, rows = _read(engine, result.path)
    assert names == ['Kurum', 'Ankara', 'İzmir']
    assert rows == [('10', 5.0, 2.0), ('20', 1.0, None)]
    many = "SELECT 'x' AS \"Kurum\", CAST(range AS VARCHAR) AS \"Sayaç\", 1.0 AS \"Üretim\" FROM range(201)"
    result = run_report(_plan(many, ['Kurum', 'Sayaç', 'Üretim'], ['Kurum'], 'Sayaç'),
                        engine, layout, cache, QueryCancel())
    assert result.rows == 201
    assert "Sütunlar 200'den fazla değer içeriyor; pivot yapılmadı" in result.warnings


def test_cancel_leaves_no_temp_file_and_rerun_works(env):
    """[RF-5]"""
    layout, engine, cache = env
    cancel = QueryCancel()
    threading.Timer(0.3, cancel.cancel).start()
    heavy = 'SELECT md5(CAST(range AS VARCHAR)) v FROM range(200000000) ORDER BY v'
    with pytest.raises(QueryCancelledError):
        run_report(_plan(heavy, ['v']), engine, layout, cache, cancel)
    assert not list(cache.rglob('*.tmp*'))
    assert run_report(_plan(SMALL, ['Kurum', 'İl', 'Üretim']), engine, layout, cache,
                      QueryCancel()).rows == 3


def test_export_formats(env, tmp_path):
    layout, engine, cache = env
    result = run_report(_plan(SMALL, ['Kurum', 'İl', 'Üretim']), engine, layout, cache, QueryCancel())
    assert export_report(engine, result.path, tmp_path / 'a.csv', 'csv') == 3
    assert (tmp_path / 'a.csv').read_text(encoding='utf-8').splitlines()[0] == 'Kurum,İl,Üretim'
    assert export_report(engine, result.path, tmp_path / 'a.parquet', 'parquet') == 3
    assert export_report(engine, result.path, tmp_path / 'a.xlsx', 'xlsx') == 3
    sheet = openpyxl.load_workbook(tmp_path / 'a.xlsx').active
    assert [c.value for c in sheet[1]] == ['Kurum', 'İl', 'Üretim'] and sheet.max_row == 4


def test_excel_row_limit_message(env, tmp_path, monkeypatch):
    layout, engine, cache = env
    from lum_app.analysis.workspace import runner
    monkeypatch.setattr(runner, 'EXCEL_MAX_ROWS', 2)
    result = run_report(_plan(SMALL, ['Kurum', 'İl', 'Üretim']), engine, layout, cache, QueryCancel())
    with pytest.raises(ValueError, match='Excel 1.048.575 satırı aşamaz; CSV veya Parquet seçin'):
        export_report(engine, result.path, tmp_path / 'b.xlsx', 'xlsx')
    assert not (tmp_path / 'b.xlsx').exists()
