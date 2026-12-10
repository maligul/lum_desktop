"""v0.1.42 D2a: analysis steps compiled to one DuckDB query."""
from __future__ import annotations

import pytest

duckdb = pytest.importorskip('duckdb')

from lum_app.analysis.formula import FormulaError  # noqa: E402
from lum_app.analysis.spec import (  # noqa: E402
    AnalysisSpec, CalcColumn, Measure, SourceSpec, compile_analysis,
)
from lum_app.storage.query import ColumnInfo  # noqa: E402

BASE = """SELECT * FROM (VALUES
  (1, 'A', '2026-08-01T00:00:00+03:00', 10.0, 1.0),
  (1, 'A', '2026-08-01T01:00:00+03:00', 20.0, 1.0),
  (1, 'A', '2026-08-02T00:00:00+03:00', 30.0, 2.0),
  (2, 'B', '2026-08-01T00:00:00+03:00', 5.0,  0.0),
  (2, 'B', '2026-08-01T01:00:00+03:00', 500.0, 9.0)
) t("meterId", org, ts, supply, loss)"""
COLS = (ColumnInfo('meterId', 'BIGINT'), ColumnInfo('org', 'VARCHAR'),
        ColumnInfo('ts', 'VARCHAR'), ColumnInfo('supply', 'DOUBLE'), ColumnInfo('loss', 'DOUBLE'))


def distinct(sql, column):
    con = duckdb.connect()
    return [r[0] for r in con.execute(
        f'SELECT DISTINCT CAST("{column}" AS VARCHAR) v FROM ({sql}) s ORDER BY 1 NULLS LAST').fetchall()]


def rows(spec):
    compiled = compile_analysis(spec, BASE, COLS, distinct)
    con = duckdb.connect()
    cur = con.execute(compiled.sql)
    names = [d[0] for d in cur.description]
    return names, cur.fetchall(), compiled


def test_empty_spec_returns_source_rows():
    names, data, _ = rows(AnalysisSpec())
    assert names == ['meterId', 'org', 'ts', 'supply', 'loss'] and len(data) == 5


def test_calc_columns_chain_and_formula_filter():
    spec = AnalysisSpec(calcs=[CalcColumn('Gün', 'TARİH([ts])'),
                               CalcColumn('Kayıp Oranı', 'BÖL([loss]; [supply])'),
                               CalcColumn('Yüzde', '[Kayıp Oranı] * 100')],
                        row_filter='[supply] >= 10')
    names, data, _ = rows(spec)
    assert names[-3:] == ['Gün', 'Kayıp Oranı', 'Yüzde']
    assert len(data) == 4
    assert {round(r[-1], 3) for r in data} == {10.0, 5.0, 6.667, 1.8}


def test_window_filter_detects_outlier():
    spec = AnalysisSpec(calcs=[CalcColumn('z', 'ZSKOR([supply])')],
                        row_filter='MUTLAK(ZSKOR([supply])) > 1,5')
    names, data, _ = rows(spec)
    assert [r[3] for r in data] == [500.0]


def test_group_with_measures_and_post_calc():
    spec = AnalysisSpec(
        calcs=[CalcColumn('Gün', 'TARİH([ts])')],
        group_by=['org'],
        measures=[Measure('supply', 'sum'), Measure('loss', 'sum'), Measure('', 'rows')],
        post_calcs=[CalcColumn('Oran', '[Toplam loss] / [Toplam supply]')])
    names, data, compiled = rows(spec)
    assert names == ['org', 'Toplam supply', 'Toplam loss', 'Satır sayısı', 'Oran']
    assert data == [('A', 60.0, 4.0, 3, pytest.approx(4 / 60)), ('B', 505.0, 9.0, 2, pytest.approx(9 / 505))]
    assert compiled.grouped


def test_group_only_adds_row_count():
    names, data, _ = rows(AnalysisSpec(group_by=['meterId']))
    assert names == ['meterId', 'Satır sayısı'] and data == [(1, 3), (2, 2)]


def test_pivot_spreads_values_into_columns():
    spec = AnalysisSpec(calcs=[CalcColumn('Saat', 'SAAT([ts])')],
                        group_by=['org'], measures=[Measure('supply', 'sum')],
                        pivot_column='Saat')
    names, data, _ = rows(spec)
    assert names == ['org', '0', '1']
    assert data == [('A', 40.0, 20.0), ('B', 5.0, 500.0)]


def test_pivot_with_two_measures_names_both():
    spec = AnalysisSpec(group_by=['org'], pivot_column='meterId',
                        measures=[Measure('supply', 'sum'), Measure('loss', 'max')])
    names, _, _ = rows(spec)
    assert names == ['org', '1 | Toplam supply', '1 | Maks. loss', '2 | Toplam supply', '2 | Maks. loss']


def test_pivot_value_limit(monkeypatch):
    import lum_app.analysis.spec as module
    monkeypatch.setattr(module, 'MAX_PIVOT_VALUES', 1)
    spec = AnalysisSpec(group_by=['org'], measures=[Measure('supply', 'sum')], pivot_column='meterId')
    with pytest.raises(FormulaError, match='en fazla 1'):
        compile_analysis(spec, BASE, COLS, distinct)


@pytest.mark.parametrize('spec, fragment', [
    (AnalysisSpec(calcs=[CalcColumn('supply', '1')]), 'zaten var'),
    (AnalysisSpec(calcs=[CalcColumn(' ', '1')]), 'ad'),
    (AnalysisSpec(row_filter='[supply] + 1'), 'koşul'),
    (AnalysisSpec(group_by=['yok']), 'yok'),
    (AnalysisSpec(group_by=['org'], measures=[Measure('supply', 'sum')], pivot_column='org'), 'grupla'),
    (AnalysisSpec(calcs=[CalcColumn('x', '[yok]')]), '"x"'),
])
def test_validation_messages(spec, fragment):
    with pytest.raises(FormulaError) as info:
        compile_analysis(spec, BASE, COLS, distinct)
    assert fragment.lower() in str(info.value).lower()


def test_json_round_trip():
    spec = AnalysisSpec(
        source=SourceSpec('dataset', 'hourly_detail', 'production', ('2026-08', '2026-09')),
        calcs=[CalcColumn('a', '1')], row_filter='DOĞRU', group_by=['org'],
        measures=[Measure('supply', 'avg', 'Ort')], pivot_column=None,
        post_calcs=[CalcColumn('b', '[Ort] * 2')])
    assert AnalysisSpec.from_json(spec.to_json()) == spec
    assert AnalysisSpec.from_json({'schema_version': 99}) == AnalysisSpec()


def test_text_stored_numbers_are_summed_like_screens_5_and_6():
    # Screens 5/6 keep supply, dayTime… as VARCHAR ('3.741750000', '9,5').
    base = "SELECT * FROM (VALUES ('A', '3.5'), ('A', '9,5'), ('B', 'x')) t(org, supply)"
    cols = (ColumnInfo('org', 'VARCHAR'), ColumnInfo('supply', 'VARCHAR'))
    compiled = compile_analysis(AnalysisSpec(group_by=['org'], measures=[Measure('supply', 'sum')]),
                                base, cols)
    assert duckdb.connect().execute(compiled.sql).fetchall() == [('A', 13.0), ('B', None)]
