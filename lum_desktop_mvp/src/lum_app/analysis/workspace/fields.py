"""Field catalog: what the analysis field list offers (v0.1.47).

Built from the saved column dictionary (not from proposals), the common
field registry and the columns discovered in the run manifests. A column
without a saved definition gets the design defaults (spec §10): numeric and
not bound to a common field → measure (sum); otherwise → dimension.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from lum_app.analysis.workspace.tables import TABLES
from lum_app.storage.column_discovery import fields_from_manifests
from lum_app.storage.common_fields import CommonField

Table = tuple[str, str]

_NUMERIC = ('TINYINT', 'SMALLINT', 'INTEGER', 'BIGINT', 'HUGEINT', 'UTINYINT', 'USMALLINT',
            'UINTEGER', 'UBIGINT', 'FLOAT', 'DOUBLE', 'DECIMAL', 'REAL')
_TIME_RULES = {'month', 'day', 'hour'}


def is_numeric(data_type: str) -> bool:
    upper = (data_type or '').upper()
    return any(upper.startswith(name) for name in _NUMERIC)


@dataclass(frozen=True)
class Field:
    table: Table | None          # None → common field
    key: str                     # raw column, or the common field key
    label: str
    role: str
    data_type: str = ''
    unit: str = ''
    aggregation: str = ''
    semantic: str = ''
    hidden: bool = False


class FieldCatalog:
    def __init__(self, tables: dict[Table, dict[str, Field]], common: dict[str, Field],
                 bound: dict[str, list[Table]], labels: dict[tuple[Table, str], str],
                 entries: Mapping[Table, Mapping[str, Any]]) -> None:
        self._tables = tables
        self._common = common
        self._bound = bound
        self._labels = labels
        self.entries = entries

    @classmethod
    def build(cls, snapshot: Mapping[str, Any], common_fields: Mapping[str, CommonField],
              columns: Mapping[Table, Mapping[str, str]]) -> 'FieldCatalog':
        saved: dict[Table, Mapping[str, Any]] = {}
        for group, datasets in (snapshot.get('entries') or {}).items():
            for dataset, entries in datasets.items():
                saved[(group, dataset)] = entries
        bound: dict[str, set[Table]] = {}
        rules: dict[str, set[str]] = {}
        labels: dict[tuple[Table, str], str] = {}
        for table, entries in saved.items():
            for column, entry in entries.items():
                for binding in entry.get('bindings') or []:
                    bound.setdefault(binding.get('field'), set()).add(table)
                    rules.setdefault(binding.get('field'), set()).add(binding.get('rule') or '')
                if entry.get('label_for'):
                    labels[(table, entry['label_for'])] = column
        tables: dict[Table, dict[str, Field]] = {}
        for table in set(columns) | set(saved):
            fields: dict[str, Field] = {}
            entries = saved.get(table, {})
            for column in sorted(set(columns.get(table, {})) | set(entries)):
                fields[column] = _table_field(table, column, columns.get(table, {}).get(column, ''),
                                              entries.get(column))
            tables[table] = fields
        common: dict[str, Field] = {}
        for key, field in common_fields.items():
            if key not in bound:
                continue
            part_rules = {part.rule for part in field.parts} | rules.get(key, set())
            role = 'time' if part_rules & _TIME_RULES else 'dimension'
            common[key] = Field(None, key, field.name, role, aggregation='distinct_count')
        return cls(tables, common, {k: sorted(v) for k, v in bound.items()}, labels, saved)

    def common(self) -> list[Field]:
        return sorted(self._common.values(), key=lambda f: f.label)

    def tables(self) -> list[Table]:
        order = {(t.group, t.dataset): i for i, t in enumerate(TABLES)}
        return sorted(self._tables, key=lambda t: (order.get(t, len(order)), t))

    def table_fields(self, group: str, dataset: str, *, include_hidden: bool = False) -> list[Field]:
        fields = self._tables.get((group, dataset), {}).values()
        return [f for f in fields if include_hidden or not f.hidden]

    def columns(self, table: Table) -> dict[str, str]:
        return {k: f.data_type for k, f in self._tables.get(table, {}).items() if f.data_type}

    def find(self, table: Table | None, key: str) -> Field:
        if table is None:
            return self._common[key]
        return self._tables[table][key]

    def bound_tables(self, field_key: str) -> list[Table]:
        return list(self._bound.get(field_key, []))

    def label_column(self, table: Table, field_key: str) -> str | None:
        return self._labels.get((table, field_key))


def _table_field(table: Table, column: str, data_type: str, entry: Mapping[str, Any] | None) -> Field:
    entry = entry or {}
    bound = bool(entry.get('bindings'))
    role = entry.get('role') or ''
    if not role:
        role = 'measure' if is_numeric(data_type) and not bound else 'dimension'
    aggregation = entry.get('default_aggregation') or ''
    if aggregation in ('', 'none'):
        aggregation = 'sum' if role == 'measure' else 'distinct_count'
    hidden = (role == 'technical' or column.startswith('_lum_') or bool(entry.get('label_for')))
    return Field(table, column, entry.get('display_name') or column, role, data_type,
                 entry.get('unit') or '', aggregation, entry.get('semantic_type') or '', hidden)


def load_columns(run_catalog, tables: Iterable = TABLES) -> dict[Table, dict[str, str]]:
    """Columns per table from complete run manifests (no Parquet reads)."""
    result: dict[Table, dict[str, str]] = {}
    runs_by_group: dict[str, list] = {}
    for table in tables:
        runs = runs_by_group.setdefault(table.group, run_catalog.list_runs(group=table.group))
        columns = fields_from_manifests(runs, table.dataset)
        if columns:
            result[(table.group, table.dataset)] = columns
    return result


def periods_with_data(run_catalog) -> list[str]:
    """Periods (newest first) with at least one dataset row; empty runs are ignored."""
    found: set[str] = set()
    for run in run_catalog.list_runs():
        if any(isinstance(meta, dict) and int(meta.get('rows', 0) or 0) > 0
               for meta in run.datasets.values()):
            found.add(str(run.period))
    return sorted(found, reverse=True)
