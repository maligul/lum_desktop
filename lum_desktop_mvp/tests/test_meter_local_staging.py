"""Bound approved-meter normalization memory via local DuckDB partition spool."""
from pathlib import Path

import pytest

from lum_app.etl.meter_staging import partition_files, stage_meter_partitions


def test_stage_uses_one_partitioned_copy_without_materializing_result(tmp_path):
    statements = []
    class Connection:
        def execute(self, sql):
            statements.append(sql)
            return self
        def df(self):
            raise AssertionError('No full data frame should be materialized')

    target = tmp_path / "raw_partitions"
    stage_meter_partitions(Connection(), 'SELECT * FROM table', 'meterId', 32, target)
    assert len(statements) == 1
    statement = statements[0]
    assert 'COPY (' in statement and 'PARTITION_BY' in statement
    assert 'hash(CAST("meterId" AS VARCHAR)) % 32' in statement
    assert str(target).replace("'", "''") in statement


def test_partition_file_discovery_only_includes_requested_partition(tmp_path):
    base = tmp_path / 'raw'
    p0 = base / '_lum_internal_normalization_partition=0'
    p2 = base / '_lum_internal_normalization_partition=2'
    p0.mkdir(parents=True)
    p2.mkdir(parents=True)
    (p0 / 'data_0.parquet').touch()
    (p0 / 'noise.tmp').touch()
    (p2 / 'data_0.parquet').touch()
    assert [p.name for p in partition_files(base, 0)] == ['data_0.parquet']
    assert partition_files(base, 1) == []
    assert [p.name for p in partition_files(base, 2)] == ['data_0.parquet']


def test_partitioned_copy_produces_correct_rows_and_keeps_same_meter_together(tmp_path):
    duckdb = pytest.importorskip('duckdb')
    source = tmp_path / 'raw.parquet'
    connection = duckdb.connect()
    connection.execute(f"COPY (SELECT * FROM (VALUES (1, 10), (1, 20), (2, 30), (3, 40)) AS t(meterId, amount)) TO '{source}' (FORMAT PARQUET)")
    target = tmp_path / 'stage'
    stage_meter_partitions(connection, f"SELECT * FROM read_parquet('{source}')", 'meterId', 4, target)
    all_rows = []
    groups = {}
    for partition in range(4):
        for file in partition_files(target, partition):
            rows = connection.execute(f"SELECT meterId, amount FROM read_parquet('{file}')").fetchall()
            all_rows.extend(rows)
            for meter_id, _amount in rows:
                groups.setdefault(meter_id, set()).add(partition)
    assert sorted(all_rows) == [(1, 10), (1, 20), (2, 30), (3, 40)]
    assert all(len(partitions) == 1 for partitions in groups.values())


def test_staged_raw_rows_must_produce_at_least_one_partition(tmp_path):
    from lum_app.etl.meter_staging import verify_staged_partitions
    with pytest.raises(ValueError, match='yerel|Parquet|bölüm'):
        verify_staged_partitions(tmp_path / 'no-output', 4)

    folder = tmp_path / 'stage' / '_lum_internal_normalization_partition=1'
    folder.mkdir(parents=True)
    (folder / 'data.parquet').touch()
    verify_staged_partitions(tmp_path / 'stage', 4)
