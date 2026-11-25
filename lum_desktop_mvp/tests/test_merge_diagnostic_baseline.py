"""Exact LEFT JOIN baseline; sqlite validates portable predicate on synthetic rows."""
import sqlite3

from lum_app.storage.merge_diagnostic_rules import build_unmatched_sql, measure_baseline
from lum_app.storage.query import ColumnInfo, QueryEngine, merge_exact_predicate


def fixture_db(summary, meter):
    conn = sqlite3.connect(':memory:')
    conn.execute('CREATE TABLE summary (meterId VARCHAR, _lum_period VARCHAR, source VARCHAR)')
    conn.execute('CREATE TABLE meter (meterId VARCHAR, _lum_period VARCHAR, version VARCHAR)')
    conn.executemany('INSERT INTO summary VALUES (?, ?, ?)', summary)
    conn.executemany('INSERT INTO meter VALUES (?, ?, ?)', meter)
    s = 'SELECT * FROM summary'
    m = 'SELECT * FROM meter'
    engine = QueryEngine()
    engine.register_columns(s, [ColumnInfo('meterId','VARCHAR'), ColumnInfo('_lum_period','VARCHAR'), ColumnInfo('source','VARCHAR')])
    engine.register_columns(m, [ColumnInfo('meterId','VARCHAR'), ColumnInfo('_lum_period','VARCHAR'), ColumnInfo('version','VARCHAR')])
    return conn, engine, s, m


def baseline(summary, meter):
    conn, engine, s, m = fixture_db(summary, meter)
    try:
        counts = measure_baseline(engine, conn, summary_sql=s, meter_sql=m,
                                  summary_meter_id='meterId', meter_meter_id='meterId')
        merged = engine.merged_source(s, m, summary_meter_id='meterId', meter_meter_id='meterId')
        assert counts['merged_result_rows'] == conn.execute(f'SELECT COUNT(*) FROM ({merged})').fetchone()[0]
        return counts
    finally:
        conn.close()


def test_baseline_agrees_with_existing_merged_source():
    result = baseline([('201','2026-08','A'),('202','2026-08','B')],
                      [('201','2026-08','v1'),('203','2026-08','v1')])
    assert (result['summary_rows'], result['meter_rows']) == (2,2)
    assert (result['matched_summary_rows'], result['unmatched_summary_rows']) == (1,1)
    assert (result['merged_result_rows'], result['fanout_extra_rows']) == (2,0)


def test_duplicate_and_version_counts():
    result = baseline([('201','2026-08','A'), ('201','2026-08','B'),('202','2026-08','C')],
                      [('201','2026-08','v1'),('201','2026-08','v2')])
    assert result['matched_summary_rows'] == 2
    assert result['multi_meter_summary_rows'] == 2
    assert result['unmatched_summary_rows'] == 1
    assert result['summary_duplicate_key_groups'] == 1
    assert result['meter_duplicate_key_groups'] == 1
    assert result['merged_result_rows'] == 5
    assert result['fanout_extra_rows'] == 2


def test_null_key_and_period_do_not_match():
    result = baseline([(None,'2026-08','A'),('201',None,'B')],
                      [(None,'2026-08','v1'),('201',None,'v2')])
    assert result['matched_summary_rows'] == 0
    assert result['unmatched_summary_rows'] == 2
    assert result['null_summary_key_rows'] == 1
    assert result['null_meter_key_rows'] == 1
    assert result['null_summary_period_rows'] == 1
    assert result['null_meter_period_rows'] == 1


def test_int_string_and_leading_zero_keep_exact_semantics():
    conn, engine, s, m = fixture_db([('201','2026-08','A'),('0201','2026-08','B')],
                                    [('201','2026-08','x')])
    try:
        un = build_unmatched_sql(s, m, summary_meter_id='meterId', meter_meter_id='meterId')
        assert conn.execute(f'SELECT meterId FROM ({un})').fetchall() == [('0201',)]
        expr = merge_exact_predicate('meterId','meterId')
        assert 'CAST(s."meterId" AS VARCHAR)' in expr
        assert 'CAST(m."meterId" AS VARCHAR)' in expr
        assert 'TRIM(' not in expr
    finally:
        conn.close()


def test_unmatched_sql_preserves_identical_duplicate_rows():
    conn, _, s, m = fixture_db([('202','2026-08','A'),('202','2026-08','A')], [])
    try:
        un = build_unmatched_sql(s, m, summary_meter_id='meterId', meter_meter_id='meterId')
        assert conn.execute(f'SELECT count(*) FROM ({un})').fetchone()[0] == 2
    finally:
        conn.close()
