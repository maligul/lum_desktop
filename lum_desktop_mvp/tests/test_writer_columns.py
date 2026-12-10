"""v0.1.44: faster row conversion that never drops columns missing in row 1."""
import pyarrow.parquet as pq

from lum_app.etl.writer import flatten_record, write_parquet_atomic

META = {'_lum_run_id': 'r-1', '_lum_period': '2026-11'}


def test_fields_that_first_appear_later_are_kept(tmp_path):
    rows = [{'id': 1, 'company': None},
            {'id': 2, 'company': {'name': 'A', 'code': 7}},
            {'id': 3, 'late': 'x'}]
    target = tmp_path / 'p.parquet'
    assert write_parquet_atomic(target, rows, metadata=META) == 3
    table = pq.read_table(target)
    assert table.column_names == ['id', 'company', 'company.name', 'company.code', 'late',
                                  '_lum_run_id', '_lum_period']
    data = table.to_pylist()
    assert data[1]['company.name'] == 'A' and data[1]['company.code'] == 7
    assert data[2]['late'] == 'x' and data[0]['late'] is None
    assert {row['_lum_run_id'] for row in data} == {'r-1'}


def test_metadata_overrides_same_named_field_and_values_are_normalized(tmp_path):
    import datetime
    import decimal
    rows = [{'_lum_period': 'eski', 'tags': [1, 2], 'amount': decimal.Decimal('1.5'),
             'when': datetime.date(2026, 11, 1), 'bad': float('nan')}]
    target = tmp_path / 'p.parquet'
    write_parquet_atomic(target, rows, metadata=META)
    row = pq.read_table(target).to_pylist()[0]
    assert row['_lum_period'] == '2026-11'
    assert row['tags'] == '[1, 2]' and row['amount'] == 1.5
    assert row['when'] == '2026-11-01' and row['bad'] is None


def test_flatten_record_nested_names_unchanged():
    assert flatten_record({'a': {'b': {'c': 1}}, 'd': 'x', 1: True}) == {'a.b.c': 1, 'd': 'x', '1': True}
