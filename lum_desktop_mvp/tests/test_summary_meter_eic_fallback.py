"""Legacy saved production rows must join by the derived EIC meter ID."""
import re
import sqlite3
from collections import Counter

from lum_app.storage.summary_meter import build_summary_meter_projection


def _sql_db():
    conn = sqlite3.connect(':memory:')
    conn.create_function('regexp_full_match', 2,
        lambda value, pattern: int(value is not None and re.fullmatch(pattern, str(value)) is not None))
    conn.execute('CREATE TABLE summary ("meterId" VARCHAR, "uniqueId" VARCHAR, "eic" VARCHAR, '
                 '"etsoCode" VARCHAR, "_lum_period" VARCHAR)')
    conn.execute('CREATE TABLE meter ("meterId" VARCHAR, "_lum_period" VARCHAR, "supply" INTEGER)')
    return conn


def test_three_user_eics_are_derived_on_saved_summary_and_joined():
    conn = _sql_db()
    conn.executemany('INSERT INTO summary VALUES (?,?,?,?,?)', [
        (None, '40Z0000560383281', None, None, '2026-09'),
        (None, '40Z000001823999E', None, None, '2026-09'),
        ('', '40Z0002001887103', None, None, '2026-09'),
    ])
    conn.executemany('INSERT INTO meter VALUES (?,?,?)', [
        ('56038328', '2026-09', 11),
        ('1823999', '2026-09', 22),
        ('200188710', '2026-09', 33),
    ])
    sql = build_summary_meter_projection(
        'SELECT * FROM summary', ('meterId', 'uniqueId', 'eic', 'etsoCode', '_lum_period'),
        meter_column='meterId', eic_columns=('uniqueId', 'eic', 'etsoCode'),
    )
    assert sql != 'SELECT * FROM summary'
    query = (f'SELECT s."meterId", m."supply" FROM ({sql}) s '
             'LEFT JOIN meter m ON CAST(s."meterId" AS VARCHAR) = CAST(m."meterId" AS VARCHAR) '
             'AND CAST(s."_lum_period" AS VARCHAR) = CAST(m."_lum_period" AS VARCHAR) '
             'ORDER BY m."supply"')
    assert conn.execute(query).fetchall() == [('56038328', 11), ('1823999', 22), ('200188710', 33)]
    assert [c[0] for c in conn.execute('SELECT * FROM (' + sql + ')').description].count('meterId') == 1
    conn.close()


def test_keeps_existing_meter_id_and_uses_next_valid_eic_if_primary_invalid():
    conn = _sql_db()
    conn.executemany('INSERT INTO summary VALUES (?,?,?,?,?)', [
        ('95', '40Z000000123456X', None, None, '2026-09'),
        (None, 'BAD', '40Z0002001887103', None, '2026-09'),
        (None, None, None, '40Z000001823999E', '2026-09'),
        (None, '40Z000000000000X', 'BAD', None, '2026-09'),
        (None, 'BAD', None, None, '2026-09'),
    ])
    sql = build_summary_meter_projection('SELECT * FROM summary',
        ('meterId','uniqueId','eic','etsoCode','_lum_period'),
        meter_column='meterId', eic_columns=('uniqueId', 'eic', 'etsoCode'))
    # A derived SELECT is not guaranteed to expose SQLite's implicit ROWID.
    # Compare the result as a multiset, preserving duplicate NULL values.
    actual = conn.execute(f'SELECT "meterId" FROM ({sql})').fetchall()
    assert Counter(actual) == Counter([
        ('95',), ('200188710',), ('1823999',), (None,), (None,),
    ])
    conn.close()


def test_creates_meter_id_column_when_historic_summary_did_not_have_one():
    conn = sqlite3.connect(':memory:')
    conn.create_function('regexp_full_match', 2,
        lambda value, pattern: int(value is not None and re.fullmatch(pattern, str(value)) is not None))
    conn.execute('CREATE TABLE legacy ("uniqueId" VARCHAR, "_lum_period" VARCHAR)')
    conn.execute("INSERT INTO legacy VALUES ('40Z000001823999E','2026-09')")
    sql = build_summary_meter_projection('SELECT * FROM legacy', ('uniqueId', '_lum_period'),
        meter_column='meterId', eic_columns=('uniqueId',))
    assert conn.execute('SELECT meterId FROM (' + sql + ')').fetchone()[0] == '1823999'
    conn.close()


def test_returns_original_source_if_there_is_no_eic_column():
    sql = build_summary_meter_projection('SELECT * FROM no_eic', ('meterId','_lum_period'),
        meter_column='meterId', eic_columns=('uniqueId', 'eic'))
    assert sql == 'SELECT * FROM no_eic'
