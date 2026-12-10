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


_PLAIN = (str, int, bool, type(None))


def flatten_record(record: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    flattened: dict[str, Any] = {}
    for key, value in record.items():
        name = f"{prefix}.{key}" if prefix else (key if type(key) is str else str(key))
        kind = type(value)
        if kind in _PLAIN:          # fast path: most EPYS values
            flattened[name] = value
        elif kind is dict or isinstance(value, dict):
            flattened.update(flatten_record(value, name))
        else:
            flattened[name] = _scalar(value)
    return flattened


def _to_table(rows: list[Any], metadata: dict[str, Any]) -> pa.Table:
    """Rows -> Arrow table; keeps every field, in order of first appearance (v0.1.44).

    pyarrow's Table.from_pylist infers names from the FIRST row only, so a field
    missing (or null-nested) in row 1 was silently dropped for the whole batch.
    The first row is widened to the union of names; metadata becomes constant
    columns instead of being merged into every row dict.
    """
    normalized = [flatten_record(row if isinstance(row, dict) else {"raw_result": row})
                  for row in rows]
    names: dict[str, None] = dict.fromkeys(normalized[0])
    width = len(names)
    for item in normalized:
        if len(item) > width or not names.keys() >= item.keys():
            names.update(dict.fromkeys(item))
            width = len(names)
    for key in metadata:
        names.pop(key, None)              # metadata wins over same-named fields
    first = normalized[0]
    normalized[0] = {name: first.get(name) for name in names}
    if names:
        table = pa.Table.from_pylist(normalized)
    else:
        table = pa.table({"__rows": pa.nulls(len(normalized))}).drop_columns(["__rows"])
    count = len(normalized)
    for key, value in metadata.items():
        table = table.append_column(key, pa.array([_scalar(value)] * count))
    return table


def write_parquet_atomic(
    target: Path,
    rows: list[dict[str, Any]],
    *,
    metadata: dict[str, Any],
) -> int:
    if not rows:
        return 0
    table = _to_table(rows, metadata)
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
