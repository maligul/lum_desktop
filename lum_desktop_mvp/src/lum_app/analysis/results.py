"""Materialized analysis results and CSV/Parquet export (v0.1.42).

An analysis is computed once into a local Parquet file (local cache, never the
shared root). Paging, sorting, result filters and exports then read that file,
so millions of rows are not recomputed for every page.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import os
from pathlib import Path
from time import perf_counter
from typing import Iterable, Sequence
import uuid

from lum_app.atomic import create_sibling_temp
from lum_app.errors import QueryCancelledError
from lum_app.storage.query import FilterSpec, QueryCancel, QueryEngine

RESULT_DIR = 'analysis_results'


@dataclass(frozen=True)
class MaterializedResult:
    path: Path
    rows: int
    seconds: float


def _literal(text: str) -> str:
    return "'" + str(text).replace("'", "''") + "'"


def _run(engine: QueryEngine, sql: str, parameters: Sequence, cancel: QueryCancel | None,
         *, ordered: bool) -> object:
    if cancel is not None and cancel.cancelled:
        raise QueryCancelledError('Sorgu iptal edildi')
    with engine.connect() as connection:
        if ordered:
            connection.execute('SET preserve_insertion_order = true')
        if cancel is not None:
            cancel.attach(connection)
        try:
            return connection.execute(sql, list(parameters)).fetchone()
        except Exception as exc:
            if cancel is not None and cancel.cancelled:
                raise QueryCancelledError('Sorgu iptal edildi') from exc
            raise
        finally:
            if cancel is not None:
                cancel.detach()


def materialize(engine: QueryEngine, sql: str, cache_dir: Path, *,
                cancel: QueryCancel | None = None, keep: int = 8) -> MaterializedResult:
    folder = Path(cache_dir) / RESULT_DIR
    folder.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex[:10]
    temporary = folder / f'{token}.tmp.parquet'
    final = folder / f'{datetime.now():%Y%m%d_%H%M%S}_{token}.parquet'
    started = perf_counter()
    try:
        _run(engine, f'COPY ({sql}) TO {_literal(temporary)} (FORMAT parquet, COMPRESSION zstd)',
             (), cancel, ordered=True)
        os.replace(temporary, final)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    rows = int(_run(engine, f'SELECT count(*) FROM read_parquet({_literal(final)})', (), None,
                    ordered=False)[0])
    _cleanup(folder, keep, final)
    return MaterializedResult(final, rows, perf_counter() - started)


def _cleanup(folder: Path, keep: int, current: Path) -> None:
    try:
        files = sorted((p for p in folder.glob('*.parquet') if '.tmp' not in p.name),
                       key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return
    for old in [p for p in files if p != current][max(0, keep - 1):]:
        try:
            old.unlink()
        except OSError:
            pass   # still open in another page (Windows); removed next time


def export_result(engine: QueryEngine, source_sql: str, filters: Iterable[FilterSpec],
                  output: Path, fmt: str, *, selected_columns: Sequence[str] | None = None,
                  order_by: str | None = None, descending: bool = False,
                  cancel: QueryCancel | None = None) -> int:
    if fmt not in ('csv', 'parquet'):
        raise ValueError(f'Desteklenmeyen biçim: {fmt}')
    select_sql, parameters, _columns = engine.select_sql(
        source_sql, tuple(filters), selected_columns=selected_columns or None,
        order_by=order_by, descending=descending)
    output = Path(output)
    descriptor, temporary = create_sibling_temp(output, prefix='.ex-')
    os.close(descriptor)
    options = ("FORMAT csv, HEADER true, DELIMITER ','" if fmt == 'csv'
               else 'FORMAT parquet, COMPRESSION zstd')
    try:
        row = _run(engine, f'COPY ({select_sql}) TO {_literal(temporary)} ({options})',
                   parameters, cancel, ordered=True)
        os.replace(temporary, output)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    if row and row[0] is not None:
        return int(row[0])
    return int(_run(engine, f'SELECT count(*) FROM ({select_sql})', parameters, None,
                    ordered=False)[0])
