from __future__ import annotations

import json
import math
import os
import shutil
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from lum_app.atomic import create_sibling_temp


def copy_file_atomic(source: Path, target: Path) -> None:
    """Copy a closed local file; publish only after the whole copy succeeds."""
    descriptor, temporary = create_sibling_temp(target, prefix=".cp-")
    try:
        with os.fdopen(descriptor, "wb") as output, source.open("rb") as incoming:
            shutil.copyfileobj(incoming, output, length=4 * 1024 * 1024)
            output.flush()
            os.fsync(output.fileno())
        if temporary.stat().st_size != source.stat().st_size:
            raise OSError("Ortak alana kopyalanan dosyanın boyutu eşleşmedi.")
        os.replace(temporary, target)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def _duckdb_type(data_type: pa.DataType) -> str:
    """Parquet/Arrow tipini filtrelerde güvenle kullanılacak DuckDB tipine indirger."""

    if pa.types.is_boolean(data_type):
        return "BOOLEAN"
    if pa.types.is_signed_integer(data_type):
        return "BIGINT"
    if pa.types.is_unsigned_integer(data_type):
        return "UBIGINT"
    if pa.types.is_floating(data_type):
        return "DOUBLE"
    if pa.types.is_decimal(data_type):
        return f"DECIMAL({data_type.precision},{data_type.scale})"
    if pa.types.is_date(data_type):
        return "DATE"
    if pa.types.is_timestamp(data_type):
        return "TIMESTAMPTZ" if data_type.tz else "TIMESTAMP"
    if pa.types.is_time(data_type):
        return "TIME"
    if pa.types.is_binary(data_type) or pa.types.is_large_binary(data_type):
        return "BLOB"
    return "VARCHAR"


def parquet_columns(path: Path) -> list[dict[str, str]]:
    schema = pq.read_schema(path)
    return [
        {"name": field.name, "data_type": _duckdb_type(field.type)}
        for field in schema
    ]


def _scalar(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, float):
        return None if math.isnan(value) or math.isinf(value) else value
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (list, tuple, set)):
        return json.dumps(list(value), ensure_ascii=False, default=str)
    return str(value)


def flatten_record(record: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    flattened: dict[str, Any] = {}
    for key, value in record.items():
        name = f"{prefix}.{key}" if prefix else str(key)
        if isinstance(value, dict):
            flattened.update(flatten_record(value, name))
        else:
            flattened[name] = _scalar(value)
    return flattened


def write_parquet_atomic(
    target: Path,
    rows: list[dict[str, Any]],
    *,
    metadata: dict[str, Any],
) -> int:
    if not rows:
        return 0
    normalized: list[dict[str, Any]] = []
    for row in rows:
        item = flatten_record(row if isinstance(row, dict) else {"raw_result": row})
        for key, value in metadata.items():
            item[key] = _scalar(value)
        normalized.append(item)

    table = pa.Table.from_pylist(normalized)
    # Hedef adını geçici dosya adına tekrar eklemek, derin Windows klasörlerinde
    # 260 karakter sınırını gereksiz yere aşabiliyor. Kısa ve benzersiz bir ad kullan.
    descriptor, temporary = create_sibling_temp(target, prefix=".pq-")
    os.close(descriptor)
    try:
        pq.write_table(
            table,
            temporary,
            compression="zstd",
            use_dictionary=True,
            write_statistics=True,
        )
        os.replace(temporary, target)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return table.num_rows
