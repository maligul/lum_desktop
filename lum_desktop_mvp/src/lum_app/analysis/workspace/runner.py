"""Run a planned report into a local Parquet result; pivot; export (v0.1.47)."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path

from lum_app.analysis.publish import publish_result
from lum_app.analysis.results import MaterializedResult, export_result, materialize
from lum_app.analysis.workspace.planner import Plan
from lum_app.atomic import create_sibling_temp
from lum_app.storage.query import QueryCancel, quote_identifier
from lum_app.storage.run_use import run_read_lease

PIVOT_LIMIT = 200
EXCEL_MAX_ROWS = 1_048_575


@dataclass(frozen=True)
class ReportResult:
    path: Path
    rows: int
    seconds: float
    columns: tuple[str, ...]
    warnings: tuple[str, ...]


def _literal(text) -> str:
    return "'" + str(text).replace("'", "''") + "'"


def _source(path: Path) -> str:
    return f'SELECT * FROM read_parquet({_literal(path)})'


def _scalar(engine, sql: str):
    connection = engine.connect()
    try:
        return connection.execute(sql).fetchone()[0]
    finally:
        connection.close()


def _columns(engine, path: Path) -> tuple[str, ...]:
    connection = engine.connect()
    try:
        cursor = connection.execute(f'{_source(path)} LIMIT 0')
        return tuple(d[0] for d in cursor.description)
    finally:
        connection.close()


def run_report(plan: Plan, engine, layout, cache_dir: Path, cancel: QueryCancel) -> ReportResult:
    warnings = list(plan.warnings)
    with run_read_lease(layout, plan.run_ids):
        result: MaterializedResult = materialize(engine, plan.sql, cache_dir, cancel=cancel)
        for template, sql in plan.checks:
            count = int(_scalar(engine, sql) or 0)
            if count:
                warnings.append(template.format(n=f'{count:,}'.replace(',', '.')))
    seconds = result.seconds
    path, rows = result.path, result.rows
    if plan.pivot:
        distinct = int(_scalar(engine, f'SELECT count(DISTINCT {quote_identifier(plan.pivot)}) '
                                       f'FROM ({_source(path)})'))
        if distinct > PIVOT_LIMIT:
            warnings.append(f"Sütunlar {PIVOT_LIMIT}'den fazla değer içeriyor; pivot yapılmadı")
        else:
            pivoted = materialize(engine, _pivot_sql(plan, path, _columns(engine, path)), cache_dir,
                                  cancel=cancel)
            path, rows, seconds = pivoted.path, pivoted.rows, seconds + pivoted.seconds
    return ReportResult(path, rows, seconds, _columns(engine, path), tuple(warnings))


def _pivot_sql(plan: Plan, path: Path, columns: tuple[str, ...]) -> str:
    pivot_label = f'{plan.pivot} adı'
    groups = [c for c in columns if c in plan.dims or c in {f'{d} adı' for d in plan.dims}]
    values = [c for c in columns if c not in groups and c not in (plan.pivot, pivot_label)]
    using = ', '.join(
        f'first({quote_identifier(v)})' + ('' if len(values) == 1 else f' AS {quote_identifier(v)}')
        for v in values)
    group_by = f' GROUP BY {", ".join(quote_identifier(g) for g in groups)}' if groups else ''
    order = f' ORDER BY {", ".join(quote_identifier(g) for g in groups)}' if groups else ''
    return (f'SELECT * FROM (PIVOT ({_source(path)}) ON {quote_identifier(plan.pivot)} '
            f'USING {using}{group_by}){order}')


def export_report(engine, result_path: Path, output: Path, fmt: str) -> int:
    if fmt in ('csv', 'parquet'):
        return export_result(engine, _source(result_path), (), Path(output), fmt)
    if fmt != 'xlsx':
        raise ValueError(f'Desteklenmeyen biçim: {fmt}')
    rows = int(_scalar(engine, f'SELECT count(*) FROM ({_source(result_path)})'))
    if rows > EXCEL_MAX_ROWS:
        raise ValueError('Excel 1.048.575 satırı aşamaz; CSV veya Parquet seçin')
    import openpyxl
    output = Path(output)
    descriptor, temporary = create_sibling_temp(output, prefix='.ex-')
    os.close(descriptor)
    try:
        book = openpyxl.Workbook(write_only=True)
        sheet = book.create_sheet('Rapor')
        connection = engine.connect()
        try:
            cursor = connection.execute(_source(result_path))
            sheet.append([d[0] for d in cursor.description])
            while True:
                batch = cursor.fetchmany(5000)
                if not batch:
                    break
                for row in batch:
                    sheet.append(list(row))
        finally:
            connection.close()
        book.save(temporary)
        os.replace(temporary, output)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    return rows


def publish_report(engine, layout, result_path: Path, *, topic: str, name: str, fmt: str,
                   description: dict) -> tuple[Path, int]:
    return publish_result(engine, layout, _source(result_path), (), topic=topic, name=name,
                          fmt=fmt, stable=False, description=description)
