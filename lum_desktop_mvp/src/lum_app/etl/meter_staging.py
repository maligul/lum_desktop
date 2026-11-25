"""Disk-bounded temporary staging for approved-meter normalization.

Only ephemeral local files are created: published source/derived Parquet files
and shared manifests are unchanged until RunStore publishes a whole generation.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

PARTITION_COLUMN = '_lum_internal_normalization_partition'


def _identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def stage_meter_partitions(
    connection: Any, raw_source: str, meter_column: str,
    partition_count: int, destination: Path,
) -> None:
    """One DuckDB scan of remote raw data, then local partitioned Parquet files.

    Files in each partition contain complete sets of rows for every meterId.
    The connection owns the query so DuckDB can spill intermediate data to disk
    instead of creating one potentially multi-GB pandas DataFrame.
    """
    if partition_count < 1:
        raise ValueError('Partition sayısı pozitif olmalı.')
    destination.parent.mkdir(parents=True, exist_ok=True)
    meter = _identifier(meter_column)
    partition = _identifier(PARTITION_COLUMN)
    target = str(destination).replace("'", "''")
    connection.execute(
        f'COPY (SELECT *, CAST(hash(CAST({meter} AS VARCHAR)) % {partition_count} '
        f'AS INTEGER) AS {partition} FROM ({raw_source}) AS raw) '
        f"TO '{target}' (FORMAT PARQUET, PARTITION_BY ({partition}))"
    )


def partition_files(destination: Path, partition: int) -> list[Path]:
    """Read only one partition's files. No all-partitions concatenation."""
    folder = destination / f'{PARTITION_COLUMN}={partition}'
    return sorted(folder.glob('*.parquet')) if folder.is_dir() else []


def verify_staged_partitions(destination: Path, partition_count: int) -> None:
    """Never publish an empty derived generation after a silent staging mismatch."""
    if not any(partition_files(destination, index) for index in range(partition_count)):
        raise ValueError(
            'Onaylı sayaç yerel Parquet bölümlemesi dosya üretmedi; '
            'normalizasyon yayınlanmadı. Geçici disk alanını ve DuckDB COPY çıktısını kontrol edin.'
        )
