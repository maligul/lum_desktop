from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

from lum_app.errors import ConfigurationError
from lum_app.storage.query import QueryEngine, quote_identifier


def clean_identifier(value: Any) -> Any:
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def meter_id_from_eic(value: Any) -> int | None:
    """Mevcut notebook kuralını aynen uygular: 40Z kontrolü, [4:-1], sol sıfırlar."""

    if value is None:
        return None
    text = str(value).strip()
    if not text.startswith("40Z") or len(text) < 6:
        return None
    numeric_text = text[4:-1].lstrip("0")
    if not numeric_text or not numeric_text.isdigit():
        return None
    return int(numeric_text)


def distinct_values(files: Iterable[Path], column: str) -> list[Any]:
    engine = QueryEngine()
    source = engine.parquet_source(tuple(files))
    available = {item.name for item in engine.columns(source)}
    if column not in available:
        preview = ", ".join(sorted(available)[:25])
        raise ConfigurationError(
            f"'{column}' sütunu bulunamadı. Mevcut sütunlardan bazıları: {preview}"
        )
    with engine.connect() as connection:
        rows = connection.execute(
            f"SELECT DISTINCT {quote_identifier(column)} "
            f"FROM ({source}) AS src "
            f"WHERE {quote_identifier(column)} IS NOT NULL"
        ).fetchall()
    return [clean_identifier(row[0]) for row in rows]


def distinct_pairs(
    files: Iterable[Path], first_column: str, second_column: str
) -> list[tuple[Any, Any]]:
    engine = QueryEngine()
    source = engine.parquet_source(tuple(files))
    available = {item.name for item in engine.columns(source)}
    missing = {first_column, second_column} - available
    if missing:
        preview = ", ".join(sorted(available)[:25])
        raise ConfigurationError(
            f"Sayaç istek listesi için eksik sütun: {', '.join(sorted(missing))}. "
            f"Mevcut sütunlardan bazıları: {preview}"
        )
    first = quote_identifier(first_column)
    second = quote_identifier(second_column)
    with engine.connect() as connection:
        rows = connection.execute(
            f"SELECT DISTINCT {first}, {second} "
            f"FROM ({source}) AS src "
            f"WHERE {first} IS NOT NULL AND {second} IS NOT NULL"
        ).fetchall()
    return [(clean_identifier(row[0]), clean_identifier(row[1])) for row in rows]


def chunks(values: list[Any], size: int) -> Iterable[list[Any]]:
    for index in range(0, len(values), size):
        yield values[index : index + size]


def waiting_text(done: int, total: int, started: float) -> str:
    """Progress line shown while no request finished for a while (v0.1.44)."""
    from time import perf_counter
    elapsed = max(0.0, perf_counter() - started)
    return (f"EPYS yanıtı bekleniyor; {done:,}/{total:,} tamamlandı, "
            f"geçen süre {elapsed / 60:.1f} dk. Sunucu yavaşsa istekler sırayla sonuçlanır.")
