"""v0.1.43: any table joined/stacked with any other, keys normalised, matches audited."""
from __future__ import annotations

import pytest

duckdb = pytest.importorskip('duckdb')

from lum_app.analysis.formula import FormulaError  # noqa: E402
from lum_app.analysis.joins import audit_join, combine_tables  # noqa: E402
from lum_app.analysis.spec import (  # noqa: E402
    AnalysisSpec, JoinStep, KeyPair, SourceSpec, TableSpec,
)
from lum_app.storage.query import ColumnInfo  # noqa: E402

# Screen-1-like summary: meterId BIGINT.  Screen-2 normalised: meterId VARCHAR (real schema).
SUMMARY = ("SELECT * FROM (VALUES (1, 'A', 100.0), (2, 'B', 50.0), (3, 'C', 7.0)) "
           "t(\"meterId\", org, supply)")
SUMMARY_COLS = (ColumnInfo('meterId', 'BIGINT'), ColumnInfo('org', 'VARCHAR'),
                ColumnInfo('supply', 'DOUBLE'))
METER = ("SELECT * FROM (VALUES (' 1', 90.0), ('2', 55.0), ('2', 1.0), ('9', 3.0)) "
         "t(\"meterId\", supply)")
METER_COLS = (ColumnInfo('meterId', 'VARCHAR'), ColumnInfo('supply', 'DOUBLE'))
# Screen 4 (eic, +03:00) vs screen 5 (meterEic, values as text, UTC 'Z' here on purpose).
H4 = ("SELECT * FROM (VALUES ('E1', '2026-08-01T00:00:00+03:00', 10.0), "
      "('E1', '2026-08-01T01:00:00+03:00', 11.0)) t(eic, \"effectiveDate\", withdrawal)")
H4_COLS = (ColumnInfo('eic', 'VARCHAR'), ColumnInfo('effectiveDate', 'VARCHAR'),
           ColumnInfo('withdrawal', 'DOUBLE'))
H5 = ("SELECT * FROM (VALUES ('e1 ', '2026-07-31T21:00:00Z', '9,5'), "
      "('E1', '2026-07-31T22:00:00Z', '11.0')) t(\"meterEic\", \"effectiveDate\", withdrawal)")
H5_COLS = (ColumnInfo('meterEic', 'VARCHAR'), ColumnInfo('effectiveDate', 'VARCHAR'),
           ColumnInfo('withdrawal', 'VARCHAR'))

TABLES = {'Özet': (SUMMARY, SUMMARY_COLS), 'Sayaç': (METER, METER_COLS),
          'S4': (H4, H4_COLS), 'S5': (H5, H5_COLS)}


def spec(tables, joins):
    return AnalysisSpec(tables=[TableSpec(a, SourceSpec('dataset', 'g', 'd', ('2026-08',)))
                                for a in tables], joins=joins)


def run(sql):
    cur = duckdb.connect().execute(sql)
    return [d[0] for d in cur.description], cur.fetchall()


def combined(tables, joins):
    s = spec(tables, joins)
    return combine_tables(s, {a: TABLES[a] for a in tables})


def test_single_table_is_unchanged_and_unprefixed():
    result = combined(['Özet'], [])
    names, rows = run(result.sql)
    assert names == ['meterId', 'org', 'supply'] and len(rows) == 3
    assert result.steps == ()


def test_inner_join_with_number_rule_fixes_type_mismatch_and_prefixes():
    result = combined(['Özet', 'Sayaç'], [JoinStep('Sayaç', 'inner', [KeyPair('meterId', 'meterId', 'number')])])
    names, rows = run(result.sql + ' ORDER BY 1, 5')
    assert names == ['Özet.meterId', 'Özet.org', 'Özet.supply', 'Sayaç.meterId', 'Sayaç.supply']
    assert [(r[0], r[4]) for r in rows] == [(1, 90.0), (2, 1.0), (2, 55.0)]
    assert [c.name for c in result.columns] == names


def test_raw_rule_misses_text_vs_number_keys():
    result = combined(['Özet', 'Sayaç'], [JoinStep('Sayaç', 'inner', [KeyPair('meterId', 'meterId', 'text')])])
    _, rows = run(result.sql)
    assert len(rows) == 3          # ' 1' trimmed by the text rule; '9' has no partner


@pytest.mark.parametrize('how, count, left_only', [
    ('left', 4, [3]), ('full', 5, [3]), ('anti', 1, [3]),
])
def test_join_kinds(how, count, left_only):
    result = combined(['Özet', 'Sayaç'], [JoinStep('Sayaç', how, [KeyPair('meterId', 'meterId', 'number')])])
    names, rows = run(result.sql)
    assert len(rows) == count
    if how == 'anti':
        assert names == ['Özet.meterId', 'Özet.org', 'Özet.supply'] and rows[0][0] == 3
    else:
        assert any(r[0] == left_only[0] and r[3] is None for r in rows)


def test_hour_rule_matches_istanbul_and_utc_and_text_eic():
    result = combined(['S4', 'S5'], [JoinStep('S5', 'inner', [
        KeyPair('eic', 'meterEic', 'text'), KeyPair('effectiveDate', 'effectiveDate', 'hour')])])
    names, rows = run(result.sql + ' ORDER BY 2')
    assert len(rows) == 2
    assert [r[names.index('S5.withdrawal')] for r in rows] == ['9,5', '11.0']


def test_union_stacks_by_name_and_marks_table():
    result = combined(['S4', 'S5'], [JoinStep('S5', 'union', [])])
    names, rows = run(result.sql)
    assert '_lum_tablo' in names and len(rows) == 4
    assert sorted({r[names.index('_lum_tablo')] for r in rows}) == ['S4', 'S5']
    assert 'S4.eic' not in names


def test_three_table_chain():
    result = combined(['Özet', 'Sayaç', 'S4'], [
        JoinStep('Sayaç', 'left', [KeyPair('meterId', 'meterId', 'number')]),
        JoinStep('S4', 'left', [KeyPair('Özet.org', 'eic', 'text')])])
    names, rows = run(result.sql)
    assert 'S4.withdrawal' in names and len(rows) == 4
    assert len(result.steps) == 2


@pytest.mark.parametrize('tables, joins, fragment', [
    (['Özet', 'Özet'], [], 'tekrar'),
    (['Özet', 'Sayaç'], [], 'kullanılmıyor'),
    (['Özet', 'Sayaç'], [JoinStep('Sayaç', 'inner', [])], 'anahtar'),
    (['Özet', 'Sayaç'], [JoinStep('Sayaç', 'inner', [KeyPair('yok', 'meterId', 'raw')])], 'yok'),
    (['Özet', 'Sayaç'], [JoinStep('Sayaç', 'inner', [KeyPair('meterId', 'yok', 'raw')])], 'yok'),
    (['Özet', 'Sayaç'], [JoinStep('Özet', 'inner', [KeyPair('meterId', 'meterId', 'raw')])], 'ilk tablo'),
    (['Özet', 'Sayaç', 'S4'], [JoinStep('Sayaç', 'inner', [KeyPair('meterId', 'meterId', 'raw')]),
                               JoinStep('S4', 'union', [])], 'aynı analizde'),
])
def test_validation(tables, joins, fragment):
    with pytest.raises(FormulaError) as info:
        combine_tables(spec(tables, joins), {a: TABLES[a] for a in tables})
    assert fragment.lower() in str(info.value).lower()


def _audit(how, keys):
    result = combined(['Özet', 'Sayaç'], [JoinStep('Sayaç', how, keys)])
    con = duckdb.connect()
    return audit_join(lambda sql: con.execute(sql).fetchone(), result.steps[0])


def test_audit_counts_matches_and_detects_row_multiplication():
    audit = _audit('left', [KeyPair('meterId', 'meterId', 'number')])
    assert audit.left_rows == 3 and audit.right_rows == 4
    assert audit.left_matched == 2 and audit.left_unmatched == 1
    assert audit.right_matched == 3 and audit.right_unmatched == 1
    assert audit.right_duplicate_keys == 1 and audit.left_duplicate_keys == 0
    assert audit.joined_rows == 3                # matched pairs (inner part)
    assert audit.multiplies_rows                 # meterId 2 appears twice on the right
    text = audit.describe('Özet', 'Sayaç')
    assert 'eşleşmeyen' in text and 'tekrar' in text


def test_audit_without_duplicates_is_clean():
    audit = _audit('inner', [KeyPair('org', 'meterId', 'text')])
    assert audit.joined_rows == 0 and not audit.multiplies_rows


def test_spec_v1_still_loads_and_v2_round_trips():
    old = {'schema_version': 1, 'source': {'kind': 'dataset', 'group': 'g', 'dataset': 'd',
                                           'periods': ['2026-08']}, 'calcs': [], 'row_filter': '',
           'group_by': [], 'measures': [], 'pivot_column': None, 'post_calcs': []}
    loaded = AnalysisSpec.from_json(old)
    assert [t.alias for t in loaded.tables] == ['A'] and loaded.source.group == 'g'
    s = spec(['Özet', 'Sayaç'], [JoinStep('Sayaç', 'left', [KeyPair('meterId', 'meterId', 'number')],
                                          allow_duplicates=True)])
    assert AnalysisSpec.from_json(s.to_json()) == s
