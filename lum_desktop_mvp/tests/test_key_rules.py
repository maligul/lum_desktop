"""v0.1.46: value matching rules for the data model (EIC→meter, VKN, ids)."""
import duckdb

from lum_app.analysis.joins import key_sql
from lum_app.analysis.spec import KEY_RULES


def _apply(rule, data_type, values):
    def literal(value):
        if value is None:
            return f'CAST(NULL AS {data_type})'
        if isinstance(value, str):
            return f"CAST('{value}' AS {data_type})"
        return f'CAST({value!r} AS {data_type})'
    rows = ', '.join(f'({literal(v)})' for v in values)
    return [r[0] for r in duckdb.sql(
        f'SELECT {key_sql("v", data_type, rule)} FROM (VALUES {rows}) t(v)').fetchall()]


def test_rules_are_registered():
    for rule in ('meter_id', 'vkn', 'text_id', 'eic_to_meter_id'):
        assert rule in KEY_RULES


def test_eic_to_meter_id():
    values = ['40Z000000012345K', '40Z1000000067890A', '40X000000000777B', '1234567',
              '40ZETSO', None, ' 40z000000012345k ']
    assert _apply('eic_to_meter_id', 'VARCHAR', values) == [
        '12345', '67890', '777', None, None, None, '12345']


def test_meter_id_rule_unifies_number_and_text():
    assert _apply('meter_id', 'BIGINT', [12345]) == ['12345']
    assert _apply('meter_id', 'VARCHAR', [' 12345 ']) == ['12345']
    assert _apply('meter_id', 'DOUBLE', [12345.0]) == ['12345']


def test_vkn_rule_pads_numeric_values():
    assert _apply('vkn', 'BIGINT', [123456789, 1234567890]) == ['0123456789', '1234567890']
    assert _apply('vkn', 'VARCHAR', ['0123456789', '12345678901', ' 0123456789 ']) == [
        '0123456789', '12345678901', '0123456789']


def test_text_id_rule():
    assert _apply('text_id', 'BIGINT', [42]) == ['42']
    assert _apply('text_id', 'VARCHAR', [' 42 ']) == ['42']


def test_eic_rule_keeps_only_values_starting_with_40():
    assert 'eic' in KEY_RULES
    values = ['40Z000000012345K', ' 40z000000012345k ', '1234567', '', None, 'ABC']
    assert _apply('eic', 'VARCHAR', values) == [
        '40Z000000012345K', '40Z000000012345K', None, None, None, None]
    assert _apply('eic', 'BIGINT', [1234567]) == [None]


def test_eic_rule_rejects_installation_numbers_that_start_with_40():
    """18.12 match report: 10-digit installation numbers 4000799438… passed as EIC."""
    values = ['4000799438', '40Z000000012345K', '40X0000000000777', '40Z00000001234', '40ZETSO']
    assert _apply('eic', 'VARCHAR', values) == [
        None, '40Z000000012345K', '40X0000000000777', None, None]


def test_month_rule_accepts_period_text():
    """_lum_period is 'YYYY-MM'; the month rule returned NULL for it (found 18.12)."""
    assert _apply('month', 'VARCHAR', ['2026-11', ' 2026-01 ', '2026-11-05', None]) == [
        '2026-11', '2026-01', '2026-11', None]
