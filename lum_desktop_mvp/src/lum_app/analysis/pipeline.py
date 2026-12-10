"""Running an analysis end to end (v0.1.43), shared by the screen and tests.

tables → combine (join/stack) → audit joins → steps (formulas, filter, summary)
→ materialize to local Parquet. Duplicate join keys that would multiply rows
stop the run with ``NeedsConfirmation`` unless the join step allows them.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from lum_app.analysis.joins import JoinAudit, audit_join, combine_tables
from lum_app.analysis.results import MaterializedResult, _run, materialize
from lum_app.analysis.sources import build_source, resolve_run_ids
from lum_app.analysis.spec import MAX_PIVOT_VALUES, AnalysisSpec, compile_analysis
from lum_app.config import AppConfig
from lum_app.errors import DatasetNotFoundError
from lum_app.storage.catalog import RunCatalog
from lum_app.storage.query import ColumnInfo, QueryCancel, QueryEngine, quote_identifier


class NeedsConfirmation(Exception):
    """A join would multiply rows; the user must confirm (allow_duplicates)."""

    def __init__(self, audits: list[tuple[str, str, JoinAudit]]) -> None:
        super().__init__('Birleştirmede tekrar eden anahtarlar satırları çoğaltıyor')
        self.audits = audits


@dataclass(frozen=True)
class Prepared:
    sql: str
    columns: tuple[ColumnInfo, ...]
    plans: tuple
    run_ids: tuple[str, ...]


@dataclass(frozen=True)
class Outcome:
    result: MaterializedResult
    columns: tuple[ColumnInfo, ...]
    audits: tuple[tuple[str, str, JoinAudit], ...]


def all_run_ids(spec: AnalysisSpec, catalog: RunCatalog) -> tuple[str, ...]:
    ids: list[str] = []
    for table in spec.tables:
        try:
            ids += resolve_run_ids(table.source, catalog)
        except DatasetNotFoundError as exc:
            raise DatasetNotFoundError(f'{table.alias}: {exc}') from exc
    return tuple(dict.fromkeys(ids))


def prepare(spec: AnalysisSpec, catalog: RunCatalog, engine: QueryEngine,
            config: AppConfig) -> Prepared:
    """Build every table's SQL and the combined SQL (schema only, no scan)."""
    if not spec.tables:
        raise DatasetNotFoundError('Önce bir tablo (kaynak ve dönem) ekleyin.')
    tables, used = {}, []
    for table in spec.tables:
        try:
            sql, ids = build_source(table.source, catalog, engine, config)
        except DatasetNotFoundError as exc:
            raise DatasetNotFoundError(f'{table.alias}: {exc}') from exc
        tables[table.alias] = (sql, engine.columns(sql))
        used += ids
    combined = combine_tables(spec, tables)
    columns = engine.columns(combined.sql) if spec.joins else tuple(combined.columns)
    return Prepared(combined.sql, tuple(columns), combined.steps, tuple(dict.fromkeys(used)))


def run(spec: AnalysisSpec, prepared: Prepared, engine: QueryEngine, cache_dir: Path, *,
        cancel: QueryCancel | None = None) -> Outcome:
    audits = []
    previous = spec.tables[0].alias
    for plan in prepared.plans:
        audit = audit_join(lambda sql: _run(engine, sql, (), cancel, ordered=False), plan)
        audits.append((previous, plan.step.right, audit))
        previous = f'{previous}+{plan.step.right}'
    blocking = [a for (left, right, a), plan in zip(audits, prepared.plans)
                if a.multiplies_rows and not plan.step.allow_duplicates]
    if blocking:
        raise NeedsConfirmation(audits)

    def distinct(sql: str, column: str) -> list:
        ref = quote_identifier(column)
        query = (f'SELECT list(v ORDER BY o NULLS LAST) FROM (SELECT DISTINCT {ref} AS o, '
                 f'CAST({ref} AS VARCHAR) AS v FROM ({sql}) AS _d LIMIT {MAX_PIVOT_VALUES + 1})')
        return list(_run(engine, query, (), cancel, ordered=False)[0] or [])

    compiled = compile_analysis(spec, prepared.sql, prepared.columns, distinct)
    result = materialize(engine, compiled.sql, cache_dir, cancel=cancel)
    return Outcome(result, prepared.columns, tuple(audits))
