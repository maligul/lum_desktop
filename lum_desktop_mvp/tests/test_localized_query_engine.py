"""Real DuckDB integration checks (run on workstation with project requirements)."""
import pytest
pytest.importorskip('duckdb')

from lum_app.storage.query import FilterSpec, QueryEngine


def _source():
    return """SELECT * FROM (VALUES
        ('2026-10-01T13:20:50+03:00', '200188710'),
        ('2026-10-01T00:00:00+03:00', '1823999'),
        ('2026-10-02T00:00:00+03:00', '2026-10'),
        ('2026-10-01', 'abc')
    ) x(effectiveDate, meterId)"""


def test_turkish_date_matches_only_first_day_and_keeps_raw_records():
    engine = QueryEngine()
    result = engine.page(_source(), [FilterSpec('effectiveDate', 'equals', '01.10.2026')])
    assert result.total_rows == 3
    assert all('2026-10-01' in row[0] for row in result.rows)


def test_turkish_minute_matches_visible_minute_in_istanbul():
    engine = QueryEngine()
    result = engine.page(_source(), [FilterSpec('effectiveDate', 'equals', '01.10.2026 - 13.20')])
    assert result.total_rows == 1
    assert result.rows[0][1] == '200188710'


def test_filter_contains_friendly_text_and_does_not_coerce_meter_id():
    engine = QueryEngine()
    result = engine.page(_source(), [FilterSpec('effectiveDate', 'contains', '10.2026')])
    assert result.total_rows == 4
    not_changed = engine.page(_source(), [FilterSpec('meterId', 'equals', '200188710')])
    assert not_changed.total_rows == 1


def test_distinct_uses_original_identity_and_bounded_results():
    engine = QueryEngine()
    options = engine.distinct_values(_source(), 'effectiveDate', search='01.10.2026', limit=2)
    assert len(options) == 2
    assert all(value.startswith('2026-10-01') for value in options)
    with pytest.raises(Exception):
        engine.distinct_values(_source(), 'invalid_column')


def test_filter_value_stays_parameterized():
    engine = QueryEngine()
    result = engine.page(_source(), [FilterSpec('meterId', 'contains', "abc' OR 1=1 --")])
    assert result.total_rows == 0
