import pytest
pytest.importorskip('duckdb')
from lum_app.storage.query import QueryEngine, ColumnInfo, FilterSpec


def test_turkish_date_filter_on_iso_text():
    engine = QueryEngine()
    columns = [ColumnInfo('effectiveDate', 'VARCHAR')]
    sql, params = engine.build_where((FilterSpec('effectiveDate', 'equals', '01.10.2026'),), columns)
    with engine.connect() as conn:
        rows = conn.execute("SELECT effectiveDate FROM (VALUES ('2026-10-01T00:00:00+03:00'),('2026-10-02T00:00:00+03:00')) v(effectiveDate)" + sql, params).fetchall()
    assert rows == [('2026-10-01T00:00:00+03:00',)]


def test_distinct_values_have_cap_and_preserve_raw_values():
    engine = QueryEngine()
    source = "SELECT * FROM (VALUES ('2026-10-01T00:00:00+03:00'), ('2026-11-01T00:00:00+03:00'), ('2026-10-01T00:00:00+03:00')) t(effectiveDate)"
    values = engine.distinct_values(source, 'effectiveDate', limit=1)
    assert len(values) == 1
    assert values[0] in {'2026-10-01T00:00:00+03:00', '2026-11-01T00:00:00+03:00'}
