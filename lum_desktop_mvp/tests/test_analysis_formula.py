"""v0.1.42 D2a: Turkish Excel-style formulas compiled to safe DuckDB SQL."""
from __future__ import annotations

import pytest

duckdb = pytest.importorskip('duckdb')

from lum_app.analysis.formula import FormulaError, compile_formula  # noqa: E402
from lum_app.storage.query import ColumnInfo  # noqa: E402

COLUMNS = (
    ColumnInfo('meterId', 'BIGINT'), ColumnInfo('supply', 'DOUBLE'),
    ColumnInfo('loss', 'DOUBLE'), ColumnInfo('Okuma Tipi', 'VARCHAR'),
    ColumnInfo('ts', 'VARCHAR'), ColumnInfo('amount_text', 'VARCHAR'),
    ColumnInfo('a]b', 'BIGINT'),
)
ROWS = """SELECT * FROM (VALUES
  (1, 100.0, 5.0, 'Saatlik', '2026-08-01T00:00:00+03:00', '12,5', 7),
  (1, 0.0,   2.0, 'saatlik', '2026-08-01T01:00:00+03:00', 'x',    7),
  (2, 50.0,  NULL, 'Aylık',  '2026-07-31T22:00:00Z',     '3.5',  7)
) t("meterId", supply, loss, "Okuma Tipi", ts, amount_text, "a]b")"""


def run(formula: str, columns=COLUMNS):
    compiled = compile_formula(formula, columns)
    con = duckdb.connect()
    return [row[0] for row in con.execute(
        f'SELECT {compiled.sql} FROM ({ROWS}) AS s ORDER BY ts').fetchall()], compiled


def test_arithmetic_precedence_and_decimal_comma():
    values, compiled = run('[supply] * 2 + 1,5 ^ 2')
    assert values == [102.25, 2.25, 202.25] or sorted(values) == sorted([202.25, 2.25, 102.25])
    assert compiled.type == 'number'


def test_if_with_turkish_name_and_separator_case_insensitive_name():
    values, _ = run('eğer([supply] > 0; [loss] / [supply]; 0)')
    assert sorted(v for v in values if v is not None) == [0, 0.05]


def test_division_by_zero_is_blank_not_error():
    values, _ = run('[loss] / [supply]')
    assert None in values


def test_text_equality_is_case_insensitive_like_excel():
    values, compiled = run('[Okuma Tipi] = "SAATLİK"')
    assert compiled.type == 'boolean'
    assert sorted(values, key=str) == [False, True, True]


def test_ve_yada_degil_and_booleans():
    values, _ = run('VE([supply] > 10; DEĞİL([meterId] = 2)) YADA_DUMMY'.replace(' YADA_DUMMY', ''))
    assert values.count(True) == 1
    values, _ = run('YADA([supply] = 0; DOĞRU)')
    assert values == [True, True, True]


def test_ascii_and_english_aliases():
    a, _ = run('EGER([supply]>0;1;0)')
    b, _ = run('IF([supply]>0;1;0)')
    assert a == b


def test_text_column_in_arithmetic_is_converted_safely():
    values, _ = run('SAYIYAÇEVİR([amount_text]) * 2')
    assert sorted(v for v in values if v is not None) == [7.0, 25.0]


def test_istanbul_time_functions_handle_offset_and_utc():
    hours, _ = run('SAAT([ts])')
    assert sorted(hours) == [0, 1, 1]          # 22:00Z == 01:00 Istanbul
    days, _ = run('GÜN([ts])')
    assert days == [1, 1, 1]
    weekday, _ = run('HAFTANINGÜNÜ([ts])')
    assert set(weekday) == {6}                  # 01.08.2026 = Cumartesi (ISO 6)


def test_concat_and_text_functions():
    values, _ = run('BİRLEŞTİR([Okuma Tipi]; "-"; [meterId]) & "!"')
    assert 'Saatlik-1!' in values
    values, _ = run('İÇERİR([Okuma Tipi]; "SAAT")')
    assert values.count(True) == 2


def test_group_window_functions_for_outliers():
    values, compiled = run('GRUPTOPLAM([supply]; [meterId])')
    assert sorted(values) == [50.0, 100.0, 100.0]
    assert compiled.uses_window
    values, _ = run('ZSKOR([supply])')
    assert len([v for v in values if v is not None]) == 3
    values, _ = run('ÖNCEKİ([supply]; [ts]; [meterId])')
    assert values.count(None) == 2


def test_escaped_column_bracket_and_strings():
    values, _ = run('[a]]b] + 1')
    assert values == [8, 8, 8]
    values, _ = run('"a""b"')
    assert values[0] == 'a"b'


@pytest.mark.parametrize('formula, fragment', [
    ('[yok] + 1', 'Bilinmeyen sütun'),
    ('BİLİNMEYEN(1)', 'Bilinmeyen işlev'),
    ('EĞER(1; 2)', 'en az 3'),
    ('(1 + 2', 'parantez'),
    ('1 +', 'beklenmeyen'),
    ('read_csv("x")', 'Bilinmeyen işlev'),
    ('[supply]; DROP TABLE x', 'beklenmeyen'),
    ('EĞER([supply] > 0, 1, 0)', ';'),
])
def test_errors_are_turkish_and_safe(formula, fragment):
    with pytest.raises(FormulaError) as info:
        compile_formula(formula, COLUMNS)
    assert fragment.lower() in str(info.value).lower()


def test_column_name_match_is_case_insensitive_when_unique():
    compiled = compile_formula('[SUPPLY] + 1', COLUMNS)
    assert '"supply"' in compiled.sql
    assert compiled.columns_used == ('supply',)
