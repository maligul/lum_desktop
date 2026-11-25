"""Candidate explanations MUST NOT rewrite or change the original join."""
import re
import sqlite3

from lum_app.etl.helpers import meter_id_from_eic
from lum_app.storage.query import QueryEngine, ColumnInfo
from lum_app.storage.merge_diagnostic_rules import (
    build_unmatched_sql, build_hypothesis_details_sql, summarize_hypotheses,
)


def _db(summary_rows, meter_rows, *, raw_rows=None):
    c = sqlite3.connect(':memory:')
    c.create_function('regexp_full_match', 2, lambda text, pat: int(bool(text is not None and re.fullmatch(pat, str(text)))))
    c.create_function('regexp_matches', 2, lambda text, pat: int(bool(text is not None and re.search(pat, str(text)))))
    c.create_function('chr', 1, chr)
    colnames = ('meterId', '_lum_period', '_lum_source_id', 'uniqueId', 'eic')
    for table in ['summary', 'meter', 'raw_meter']:
        c.execute(f'CREATE TABLE {table} ({", ".join(name + " VARCHAR" for name in colnames)})')
    c.executemany('INSERT INTO summary VALUES (?,?,?,?,?)', summary_rows)
    c.executemany('INSERT INTO meter VALUES (?,?,?,?,?)', meter_rows)
    c.executemany('INSERT INTO raw_meter VALUES (?,?,?,?,?)', raw_rows or [])
    engine = QueryEngine()
    columns = tuple(ColumnInfo(n,'VARCHAR') for n in colnames)
    for table in ('summary','meter','raw_meter'):
        engine.register_columns(f'SELECT * FROM {table}', columns)
    s,m,r = (f'SELECT * FROM {table}' for table in ('summary','meter','raw_meter'))
    unmatched = build_unmatched_sql(s,m,summary_meter_id='meterId',meter_meter_id='meterId')
    details = build_hypothesis_details_sql(engine, summary_sql=s, meter_sql=m,
                                           unmatched_sql=unmatched, summary_meter_id='meterId',
                                           meter_meter_id='meterId', raw_meter_sql=r if raw_rows is not None else None)
    return c, details


def _row(sid, period='2026-08', source='f1', unique=None, eic=None):
    return (sid, period, source, unique, eic)


def _fetch(s, m, raw=None):
    c, sql = _db(s,m,raw_rows=raw)
    try:
        cursor = c.execute(sql)
        names = [x[0] for x in cursor.description]
        rows = [dict(zip(names, x)) for x in cursor.fetchall()]
        stats = summarize_hypotheses(c, sql)
        return rows, stats
    finally:
        c.close()


def test_separate_trim_case_invisible_hypotheses():
    rows, _ = _fetch([_row(' 201'),_row('abc'),_row('20\u200b1')],
                     [_row('201'),_row('ABC')])
    assert len(rows)==3
    assert rows[0]['trim_ascii_flag'] == 1
    assert rows[1]['casefold_flag'] == 1
    assert rows[2]['invisible_char_flag'] == 1


def test_leading_zero_is_candidate_not_auto_match():
    rows, stats = _fetch([_row('00201')],[_row('201')])
    assert rows[0]['leading_zero_or_type_flag']==1
    assert rows[0]['classification'] in {'candidate_only','ambiguous'}
    assert stats['unmatched_rows']==1


def test_period_mismatch_and_month_parse():
    rows, _ = _fetch([_row('201','2026-09-01')],[_row('201','2026-09')])
    assert rows[0]['period_month_flag']==1
    assert rows[0]['period_mismatch_flag']==1
    invalid, _ = _fetch([_row('201','not-a-date')],[_row('201','2026-09')])
    assert invalid[0]['period_month_flag']==0


def test_eic_sql_matches_meter_id_from_eic_helper():
    cases = [('40Z-000201X', '201'), ('40Z-000000X', None), ('BAD-000201X', None)]
    for eic, key in cases:
        assert (str(meter_id_from_eic(eic)) if meter_id_from_eic(eic) else None) == key
    rows, _ = _fetch([_row('other','2026-08','f1','40Z-000201X')],[_row('201')])
    assert rows[0]['eic_40z_flag']==1
    invalid, _ = _fetch([_row('other','2026-08','f1','40Z-000000X')],[_row('201')])
    assert invalid[0]['eic_40z_flag']==0


def test_wrong_column_candidate_only_if_column_present():
    rows, _ = _fetch([_row('unknown','2026-08','f1', '201')],[_row('201')])
    assert rows[0]['alternative_id_column_flag']==1


def test_raw_meter_present_but_normalized_filtered_out():
    rows, _ = _fetch([_row('201')],[_row('202')],raw=[_row('201')])
    assert rows[0]['source_filter_flag']==1
    other, _ = _fetch([_row('201')],[_row('202')],raw=None)
    assert other[0]['source_filter_flag']==0
    assert other[0]['source_filter_applicable']==0


def test_null_has_no_candidate():
    rows, _ = _fetch([_row(None)],[_row(None)])
    assert rows[0]['null_key_flag']==1
    assert rows[0]['classification']=='null_key'


def test_two_versions_or_colliding_keys_are_ambiguous():
    rows, stats = _fetch([_row('00201')],[_row('201','2026-08','m1'),_row('201','2026-08','m2')])
    assert rows[0]['ambiguous_flag']==1
    assert rows[0]['classification']=='ambiguous'
    assert stats['ambiguous_rows']==1


def test_overlapping_hypotheses_not_double_counted():
    rows, stats = _fetch([_row(' 00201')],[_row('201')])
    assert len(rows)==1
    assert stats['unmatched_rows']==1
    assert stats['overlapping_hypotheses_rows'] <= 1


def test_unexplained_remains_in_full_detail():
    rows, stats = _fetch([_row('777')],[_row('201')])
    assert rows[0]['classification']=='unexplained'
    assert stats['unexplained_rows']==1


def test_custom_configured_eic_column_is_an_alternative_candidate():
    c=sqlite3.connect(':memory:')
    c.create_function('regexp_full_match',2,lambda s,p: int(bool(s is not None and re.fullmatch(p,str(s)))))
    c.create_function('regexp_matches',2,lambda s,p: int(bool(s is not None and re.search(p,str(s)))))
    c.create_function('chr',1,chr)
    c.execute('CREATE TABLE summary (meterId VARCHAR, _lum_period VARCHAR, specialEic VARCHAR)')
    c.execute('CREATE TABLE meter (meterId VARCHAR, _lum_period VARCHAR)')
    c.execute("INSERT INTO summary VALUES ('no_match', '2026-08', '201')")
    c.execute("INSERT INTO meter VALUES ('201', '2026-08')")
    engine=QueryEngine()
    s,m='SELECT * FROM summary','SELECT * FROM meter'
    engine.register_columns(s,[ColumnInfo(x,'VARCHAR') for x in ('meterId','_lum_period','specialEic')])
    engine.register_columns(m,[ColumnInfo(x,'VARCHAR') for x in ('meterId','_lum_period')])
    sql=build_hypothesis_details_sql(engine,summary_sql=s,meter_sql=m,
                                     unmatched_sql=build_unmatched_sql(s,m,summary_meter_id='meterId',meter_meter_id='meterId'),
                                     summary_meter_id='meterId',meter_meter_id='meterId',
                                     alternative_columns=('specialEic', 'uniqueId', 'eic'))
    columns=[x[0] for x in c.execute(sql).description]
    values=c.execute(sql).fetchone()
    row=dict(zip(columns,values))
    assert row['alternative_id_column_flag']==1
    c.close()
