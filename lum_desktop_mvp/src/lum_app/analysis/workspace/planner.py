"""Drill-across planner (v0.1.47, spec §7.3).

Each table of the report's values is filtered and aggregated on its own at
the requested dimension grain; dimension keys come from the v0.1.46 common
field bindings and key rules. The per-table results are then FULL OUTER
JOINed on the dimension keys, so a row of one table can never multiply the
rows of another. A table that cannot honour a dimension or a filter is left
out of the join: its value columns stay empty and a Turkish warning says why.

Pivoting (Sütunlar) is done by the runner on the small aggregated result.
"""
from __future__ import annotations

from dataclasses import dataclass, field as dc_field
from typing import Any, Mapping, Sequence

from lum_app.analysis.formula import FormulaError, compile_formula
from lum_app.analysis.joins import key_sql
from lum_app.analysis.sources import HOURLY_GROUPS, build_source, resolve_run_ids
from lum_app.analysis.spec import SourceSpec
from lum_app.analysis.workspace.fields import FieldCatalog, is_numeric
from lum_app.analysis.workspace.report import Calc, Dim, FieldRef, Filter, ReportSpec, Value
from lum_app.analysis.workspace.tables import table_by_key
from lum_app.errors import LumError
from lum_app.storage.column_discovery import fields_from_manifests
from lum_app.storage.common_fields import CommonField
from lum_app.storage.match_check import key_expression
from lum_app.storage.query import ColumnInfo, quote_identifier

Table = tuple[str, str]
EMPTY_KEY = '(boş)'
GRAIN_SUFFIX = {'hour': 'saat', 'day': 'gün', 'month': 'ay', 'year': 'yıl'}
UNIT_STEPS = ('Wh', 'kWh', 'MWh', 'GWh')


class PlanError(LumError):
    """The report cannot be planned (spec.validate() messages)."""


@dataclass(frozen=True)
class Plan:
    sql: str
    run_ids: tuple[str, ...]
    columns: tuple[str, ...]
    warnings: tuple[str, ...]
    heavy: bool
    dims: tuple[str, ...] = ()
    pivot: str | None = None
    pivot_values: tuple[str, ...] = ()
    checks: tuple[tuple[str, str], ...] = ()   # (warning with {n}, SQL → one integer)
    sources: tuple[tuple[str, str], ...] = ()  # (run_id, dataset) read by the plan (for the mirror)


def _literal(value: Any) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def unit_factor(source: str, target: str) -> float | None:
    if not target or source == target:
        return 1.0
    if source not in UNIT_STEPS or target not in UNIT_STEPS:
        return None
    return 1000.0 ** (UNIT_STEPS.index(source) - UNIT_STEPS.index(target))


@dataclass
class _TablePlan:
    table: Table
    label: str
    source_sql: str = ''
    columns: dict[str, str] = dc_field(default_factory=dict)
    run_ids: tuple[str, ...] = ()
    excluded: str = ''                 # reason; '' = joins
    dims: list[str] = dc_field(default_factory=list)
    labels: dict[int, str] = dc_field(default_factory=dict)
    where: list[str] = dc_field(default_factory=list)
    values: list[tuple[str, str]] = dc_field(default_factory=list)   # (sql, alias)
    card: '_CardContext | None' = None
    card_joins: dict = dc_field(default_factory=dict)   # (card table, key) → _CardJoin
    card_labels: dict[str, str] = dc_field(default_factory=dict)


def plan_report(spec: ReportSpec, catalog: FieldCatalog, run_catalog, engine, config,
                snapshot: Mapping[str, Any], common_fields: Mapping[str, CommonField], *,
                meter_cards: Sequence[Table] = ()) -> Plan:
    problems = spec.validate()
    if problems:
        raise PlanError(' '.join(problems))
    warnings: list[str] = []
    row_calcs = {(c.table, c.name): c for c in spec.calcs if c.level == 'row'}

    tables: dict[Table, _TablePlan] = {}
    for value in spec.values:
        if value.ref.table is None:
            raise PlanError('Ortak alan değer olarak kullanılamaz; bir tablonun alanını seçin.')
        if value.ref.table not in tables:
            tables[value.ref.table] = _prepare(value.ref.table, spec.periods, run_catalog, engine,
                                               config, warnings)

    card = _CardContext(tuple(tuple(t) for t in meter_cards), spec.periods, run_catalog, engine,
                        config, snapshot, common_fields, catalog, dict(tables))
    for plan in tables.values():
        plan.card = card
    dim_names = _dim_names(spec, catalog, common_fields)
    all_dims = spec.rows + spec.columns
    for plan in tables.values():
        if plan.excluded:
            continue
        for index, dim in enumerate(all_dims):
            if not _resolve_dim(plan, index, dim, catalog, snapshot, common_fields, warnings):
                break
        if plan.excluded:
            continue
        for item in spec.filters:
            if not _apply_filter(plan, item, catalog, snapshot, common_fields, warnings):
                break

    for item in spec.filters:
        if item.ref.table is not None:
            field_label = _field_label(catalog, item.ref)
            scope = table_by_key(*item.ref.table).label
            warnings.append(f"Filtre '{field_label}' yalnız: {scope}")
            if item.ref.table not in tables:
                warnings.append(f"Filtre '{field_label}' kullanılmadı: {scope} değerlerde yok")

    value_labels: list[str] = []
    units: dict[str, str] = {}
    for value in spec.values:
        plan = tables[value.ref.table]
        label = value.label or _default_label(value, catalog)
        value_labels.append(label)
        unit = _unit(catalog, value)
        if unit:
            units[label] = unit
        if plan.excluded:
            continue
        expression = _value_expression(plan, value, catalog, row_calcs, warnings)
        if expression is None:
            plan.values.append(('NULL', label))
            continue
        plan.values.append((expression, label))
    distinct_units = sorted(set(units.values()), key=lambda u: (UNIT_STEPS.index(u) if u in UNIT_STEPS else 99, u))
    if len(distinct_units) > 1:
        warnings.append(f"Birimler karışık: {', '.join(distinct_units)} — değer çipinden birim dönüştürün.")

    sql, columns = _assemble(spec, list(tables.values()), dim_names, value_labels, catalog,
                             common_fields, warnings)
    run_ids = tuple(dict.fromkeys([r for p in tables.values() if not p.excluded for r in p.run_ids]
                                  + [r for p in tables.values() if not p.excluded
                                     for join in p.card_joins.values() for r in join.card.run_ids]))
    heavy = any(t[0] in HOURLY_GROUPS or t[0].startswith('approved_meter_') for t in tables)
    pivot = dim_names[len(spec.rows)] if spec.columns else None
    return Plan(sql, run_ids, tuple(columns), tuple(dict.fromkeys(warnings)), heavy,
                tuple(dim_names[:len(spec.rows)]), pivot,
                tuple(value_labels) if pivot else (), tuple(dict.fromkeys(card.checks)),
                tuple(dict.fromkeys([(r, p.table[1]) for p in tables.values() if not p.excluded
                                     for r in p.run_ids]
                                    + [(r, j.card.table[1]) for p in tables.values() if not p.excluded
                                       for j in p.card_joins.values() for r in j.card.run_ids])))


# ----------------------------------------------------------------- tables

def _prepare(table: Table, periods, run_catalog, engine, config, warnings) -> _TablePlan:
    label = table_by_key(*table).label
    plan = _TablePlan(table, label)
    source = SourceSpec('dataset', table[0], table[1], tuple(periods))
    try:
        plan.run_ids = resolve_run_ids(source, run_catalog)
        plan.source_sql, _ = build_source(source, run_catalog, engine, config)
    except LumError:
        plan.excluded = 'veri yok'
        warnings.append(f'{label}: seçili dönemlerde veri yok')
        return plan
    columns: dict[str, str] = {}
    for period in periods:
        runs = run_catalog.list_runs(group=table[0], period=period)
        columns.update(fields_from_manifests(runs, table[1]))
    plan.columns = columns
    return plan


def _exclude(plan: _TablePlan, reason: str, warnings: list[str]) -> bool:
    plan.excluded = reason
    warnings.append(reason)
    return False


def _resolve_dim(plan: _TablePlan, index: int, dim: Dim, catalog, snapshot, common_fields,
                 warnings) -> bool:
    expression = _dim_expression(plan, dim, catalog, snapshot, common_fields, warnings)
    if expression is None:
        return False
    plan.dims.append(f'coalesce(CAST({expression} AS VARCHAR), {_literal(EMPTY_KEY)}) AS d{index}')
    if dim.ref.table is None:
        label_column = catalog.label_column(plan.table, dim.ref.key)
        if label_column and label_column in plan.columns:
            plan.labels[index] = f'any_value({quote_identifier(label_column)}) AS l{index}'
        elif dim.ref.key in plan.card_labels:
            plan.labels[index] = f'any_value({plan.card_labels[dim.ref.key]}) AS l{index}'
    return True


def _dim_expression(plan, dim: Dim, catalog, snapshot, common_fields, warnings) -> str | None:
    name = _field_label(catalog, dim.ref, common_fields)
    if dim.ref.table is not None:
        if dim.ref.table != plan.table:
            return _exclude(plan, f"{plan.label} '{name}' ile kırılamaz; ortak alan değil", warnings) or None
        column = dim.ref.key
        if column not in plan.columns:
            return _exclude(plan, f'{plan.label}: sütun bu dönemde yok: {column}', warnings) or None
        reference = quote_identifier(column)
        if dim.grain:
            return _grain(key_sql(reference, plan.columns[column], 'hour' if dim.grain == 'year'
                                  else dim.grain), dim.grain, 'hour')
        return reference
    key = 'hour' if dim.grain == 'hour' and dim.ref.key == 'period_month' else dim.ref.key
    parts = _parts(snapshot, plan.table, key, common_fields)
    field = common_fields.get(key)
    if (field is not None and (not parts or len(parts) < len(field.parts))
            and key not in ('hour', 'period_month') and plan.card is not None):
        borrowed = plan.card.resolve(plan, key, warnings)
        if borrowed is not None:
            return borrowed
    if field is None or not parts or len(parts) < len(field.parts):
        if dim.grain == 'hour' or key == 'hour':
            return _exclude(plan, f'{plan.label} saat düzeyine inemez', warnings) or None
        return _exclude(plan, f"{plan.label} '{name}' ile kırılamaz; ortak alan değil", warnings) or None
    missing = [column for _p, column, _r in parts if column not in plan.columns]
    if missing:
        return _exclude(plan, f"{plan.label}: bağlı sütun bu dönemde yok: {', '.join(missing)}",
                        warnings) or None
    expression = key_expression(parts, plan.columns)
    base = field.parts[0].rule if not field.composite else ''
    return _grain(expression, dim.grain, base)


def _grain(expression: str, grain: str, base_rule: str) -> str:
    if not grain or grain == base_rule:
        return expression
    if base_rule == 'month':
        return f'left({expression}, 4)' if grain == 'year' else expression
    if base_rule == 'hour':
        formats = {'day': '%Y-%m-%d', 'month': '%Y-%m', 'year': '%Y'}
        if grain in formats:
            return f"strftime({expression}, '{formats[grain]}')"
    return expression


def _parts(snapshot, table: Table, field_key: str, common_fields) -> list[tuple[int, str, str]]:
    field = common_fields.get(field_key)
    if field is None:
        return []
    entries = snapshot.get('entries', {}).get(table[0], {}).get(table[1], {})
    found: dict[int, tuple[int, str, str]] = {}
    for column, entry in entries.items():
        for binding in entry.get('bindings') or []:
            if binding.get('field') != field_key:
                continue
            part = int(binding.get('part', 0))
            if part < len(field.parts):
                found[part] = (part, column, binding.get('rule') or field.parts[part].rule)
    return [found[p] for p in sorted(found)]


# ----------------------------------------------------------------- filters

def _apply_filter(plan: _TablePlan, item: Filter, catalog, snapshot, common_fields, warnings) -> bool:
    if item.ref.table is not None:
        if item.ref.table != plan.table:
            return True
        if item.ref.key not in plan.columns:
            return _exclude(plan, f'{plan.label}: filtre sütunu bu dönemde yok: {item.ref.key}', warnings)
        reference = quote_identifier(item.ref.key)
        plan.where.append(_condition(reference, item, None))
        return True
    parts = _parts(snapshot, plan.table, item.ref.key, common_fields)
    field = common_fields.get(item.ref.key)
    name = _field_label(catalog, item.ref, common_fields)
    if field is not None and len(parts) < len(field.parts) and plan.card is not None:
        borrowed = plan.card.resolve(plan, item.ref.key, warnings)
        if borrowed is not None:
            plan.where.append(_condition(borrowed, item, field.parts[0].rule
                                         if not field.composite else None))
            return True
    if field is None or len(parts) < len(field.parts):
        return _exclude(plan, f"{plan.label} '{name}' filtresini uygulayamaz; ortak alan bağlı değil",
                        warnings)
    missing = [column for _p, column, _r in parts if column not in plan.columns]
    if missing:
        return _exclude(plan, f"{plan.label}: bağlı sütun bu dönemde yok: {', '.join(missing)}", warnings)
    expression = key_expression(parts, plan.columns)
    rule = parts[0][2] if len(parts) == 1 else None
    plan.where.append(_condition(expression, item, rule))
    return True


def _normalize(value: str, rule: str | None) -> str:
    """User text through the same key rule as the column (so '1' finds ' 1 ')."""
    if rule is None:
        return _literal(value)
    return key_sql(_literal(value), 'VARCHAR', rule)


def _condition(expression: str, item: Filter, rule: str | None) -> str:
    text = f'CAST({expression} AS VARCHAR)'
    values = item.values
    op = item.op
    if op == 'empty':
        return f"({expression} IS NULL OR trim({text}) = '')"
    if op == 'not_empty':
        return f"({expression} IS NOT NULL AND trim({text}) <> '')"
    if op in ('eq', 'ne', 'in', 'not_in'):
        literals = ', '.join(_normalize(v, rule) for v in values) or 'NULL'
        negate = 'NOT ' if op in ('ne', 'not_in') else ''
        return f'({text} {negate}IN ({literals}))'
    if op == 'contains':
        options = ' OR '.join(f'contains(lower({text}), lower({_literal(v)}))' for v in values)
        return f'({options or "false"})'
    number = f'TRY_CAST({expression} AS DOUBLE)'
    def bound(v):
        return f'TRY_CAST({_literal(v)} AS DOUBLE)'
    symbols = {'gt': '>', 'ge': '>=', 'lt': '<', 'le': '<='}
    if op in symbols and values:
        return f'({number} {symbols[op]} {bound(values[0])})'
    if op == 'between' and len(values) >= 2:
        return f'({number} BETWEEN {bound(values[0])} AND {bound(values[1])})'
    return 'true'


# ----------------------------------------------------------------- values

_AGG_SQL = {'sum': 'sum({})', 'avg': 'avg({})', 'min': 'min({})', 'max': 'max({})',
            'count': 'count({})', 'distinct_count': 'count(DISTINCT {})',
            'first': 'first({})', 'last': 'last({})'}


def _value_expression(plan: _TablePlan, value: Value, catalog, row_calcs, warnings) -> str | None:
    calc = row_calcs.get((plan.table, value.ref.key))
    if calc is not None:
        column_sql = _row_calc_sql(plan, calc, catalog, warnings)
        if column_sql is None:
            return None
        data_type = 'DOUBLE'
    else:
        if value.ref.key not in plan.columns:
            warnings.append(f'{plan.label}: sütun bu dönemde yok: {value.ref.key}')
            return None
        column_sql = quote_identifier(value.ref.key)
        data_type = plan.columns[value.ref.key]
    if value.aggregation in ('sum', 'avg') and not is_numeric(data_type):
        column_sql = f'TRY_CAST({column_sql} AS DOUBLE)'
    expression = _AGG_SQL[value.aggregation].format(column_sql)
    if value.aggregation not in ('count', 'distinct_count'):
        factor = unit_factor(_source_unit(catalog, value), value.unit_to)
        if factor is None:
            warnings.append(f"'{value.label}': {_source_unit(catalog, value) or 'birimsiz'} → "
                            f'{value.unit_to} dönüştürülemez')
        elif factor != 1.0:
            expression = f'({expression}) * {factor!r}'
    return expression


def _row_calc_sql(plan: _TablePlan, calc: Calc, catalog, warnings) -> str | None:
    labels: dict[str, list[str]] = {}
    for field in catalog.table_fields(*plan.table, include_hidden=True):
        labels.setdefault(field.label, []).append(field.key)
    formula = calc.formula
    for label, keys in labels.items():
        if len(keys) == 1 and label not in plan.columns and f'[{label}]' in formula:
            formula = formula.replace(f'[{label}]', '[' + keys[0].replace(']', ']]') + ']')
    try:
        compiled = compile_formula(formula, [ColumnInfo(n, t) for n, t in plan.columns.items()])
    except FormulaError as exc:
        warnings.append(f"Hesaplanan alan '{calc.name}': {exc}")
        return None
    if compiled.uses_window:
        warnings.append(f"Hesaplanan alan '{calc.name}': grup/pencere fonksiyonları satır düzeyinde "
                        'değerlerde kullanılamaz')
        return None
    return f'({compiled.sql})'


def _source_unit(catalog, value: Value) -> str:
    try:
        return catalog.find(value.ref.table, value.ref.key).unit
    except KeyError:
        return ''


def _unit(catalog, value: Value) -> str:
    if value.aggregation in ('count', 'distinct_count'):
        return ''
    return value.unit_to or _source_unit(catalog, value)


# ----------------------------------------------------------------- labels

def _field_label(catalog, ref: FieldRef, common_fields=None) -> str:
    try:
        return catalog.find(ref.table, ref.key).label
    except KeyError:
        if ref.table is None and common_fields and ref.key in common_fields:
            return common_fields[ref.key].name
        return ref.key


def _default_label(value: Value, catalog) -> str:
    from lum_app.analysis.workspace.report import default_label
    try:
        field = catalog.find(value.ref.table, value.ref.key)
    except KeyError:
        from lum_app.analysis.workspace.fields import Field
        field = Field(value.ref.table, value.ref.key, value.ref.key, 'measure')
    label = default_label(value, field, table_by_key(*value.ref.table).label)
    return label + (f' → {value.unit_to}' if value.unit_to else '')


def _dim_names(spec: ReportSpec, catalog, common_fields) -> list[str]:
    names: list[str] = []
    for dim in spec.rows + spec.columns:
        name = _field_label(catalog, dim.ref, common_fields)
        if dim.grain:
            name = f'{name} ({GRAIN_SUFFIX[dim.grain]})'
        while name in names:
            name += ' '
        names.append(name)
    return names


# ----------------------------------------------------------------- assembly

def _assemble(spec: ReportSpec, plans: list[_TablePlan], dim_names: list[str],
              value_labels: list[str], catalog, common_fields, warnings) -> tuple[str, list[str]]:
    dim_count = len(dim_names)
    active = [p for p in plans if not p.excluded]
    selects: list[str] = []
    for index, plan in enumerate(active):
        items = list(plan.dims) + list(plan.labels.values())
        items += [f'{sql} AS v{index}_{n}' for n, (sql, _label) in enumerate(plan.values)]
        where = ' AND '.join(plan.where) or 'true'
        group = ' GROUP BY ALL' if plan.dims else ''
        joins = ''.join(join.sql() for join in plan.card_joins.values())
        selects.append(f'(SELECT {", ".join(items)} FROM ({plan.source_sql}) AS src{joins} '
                       f'WHERE {where}{group}) AS q{index}')
    using = ', '.join(f'd{i}' for i in range(dim_count))
    if not active:
        body = '(SELECT 1 AS _none WHERE false) AS q'
    else:
        body = selects[0]
        for item in selects[1:]:
            body += f' FULL OUTER JOIN {item} USING ({using})' if dim_count else f' CROSS JOIN {item}'

    outputs: list[str] = []
    columns: list[str] = []
    for i, name in enumerate(dim_names):
        outputs.append(f'd{i} AS {quote_identifier(name)}' if active else f'NULL AS {quote_identifier(name)}')
        columns.append(name)
        dim = (spec.rows + spec.columns)[i]
        label_sources = [f'q{n}.l{i}' for n, p in enumerate(active) if i in p.labels]
        if label_sources:
            label_name = f'{name} adı'
            expression = label_sources[0] if len(label_sources) == 1 else \
                f'coalesce({", ".join(label_sources)})'
            outputs.append(f'{expression} AS {quote_identifier(label_name)}')
            columns.append(label_name)
    for label in value_labels:
        source = 'NULL'
        for n, plan in enumerate(active):
            for k, (_sql, value_label) in enumerate(plan.values):
                if value_label == label:
                    source = f'q{n}.v{n}_{k}'
        outputs.append(f'{source} AS {quote_identifier(label)}')
        columns.append(label)
    sql = f'SELECT {", ".join(outputs)} FROM {body}'

    summary = [c for c in spec.calcs if c.level == 'summary']
    available = [ColumnInfo(label, 'DOUBLE') for label in value_labels]
    for calc in summary:
        try:
            compiled = compile_formula(calc.formula, available)
        except FormulaError as exc:
            warnings.append(f"Hesaplanan alan '{calc.name}': {exc}")
            continue
        sql = f'SELECT *, {compiled.sql} AS {quote_identifier(calc.name)} FROM ({sql}) AS s'
        available.append(ColumnInfo(calc.name, 'DOUBLE'))
        columns.append(calc.name)

    conditions = []
    for item in spec.value_filters:
        if item.label not in columns:
            warnings.append(f"Değer filtresi '{item.label}': böyle bir değer yok")
            continue
        conditions.append(_condition(quote_identifier(item.label), Filter(FieldRef(None, ''), item.op,
                                                                          item.values), None))
    if conditions:
        sql = f'SELECT * FROM ({sql}) AS f WHERE {" AND ".join(conditions)}'
    if dim_count:
        order = ', '.join(f'{quote_identifier(n)} NULLS LAST' for n in dim_names)
        sql = f'SELECT * FROM ({sql}) AS o ORDER BY {order}'
    return sql, columns


# ----------------------------------------------------------------- meter card

@dataclass
class _CardJoin:
    alias: str
    card: _TablePlan
    key_card: str
    period_card: str
    key_table: str
    period_table: str
    fields: dict[str, str] = dc_field(default_factory=dict)     # field key → card expression
    labels: dict[str, str] = dc_field(default_factory=dict)     # field key → card label column

    def sql(self) -> str:
        items = [f'{self.key_card} AS __card_key', f'{self.period_card} AS __card_period']
        items += [f'min(CAST({expr} AS VARCHAR)) AS {quote_identifier("__card_f_" + key)}'
                  for key, expr in self.fields.items()]
        items += [f'min({quote_identifier(col)}) AS {quote_identifier("__card_l_" + key)}'
                  for key, col in self.labels.items()]
        return (f' LEFT JOIN (SELECT {", ".join(items)} FROM ({self.card.source_sql}) AS csrc '
                f'GROUP BY ALL) AS {self.alias} ON {self.key_table} = {self.alias}.__card_key '
                f'AND {self.period_table} = {self.alias}.__card_period')


class _CardContext:
    """Dated meter card (spec §7.1): a table that does not bind a common field
    borrows it, per (meter, period), from the card tables in priority order."""

    def __init__(self, cards, periods, run_catalog, engine, config, snapshot, common_fields,
                 catalog, prepared) -> None:
        self.cards = cards
        self.periods = periods
        self.run_catalog, self.engine, self.config = run_catalog, engine, config
        self.snapshot, self.common_fields, self.catalog = snapshot, common_fields, catalog
        self.prepared: dict[Table, _TablePlan] = prepared
        self.checks: list[tuple[str, str]] = []

    def _card(self, table: Table) -> _TablePlan:
        if table not in self.prepared:
            self.prepared[table] = _prepare(table, self.periods, self.run_catalog, self.engine,
                                            self.config, [])
        return self.prepared[table]

    def _complete(self, table_plan: _TablePlan, key: str):
        field = self.common_fields.get(key)
        parts = _parts(self.snapshot, table_plan.table, key, self.common_fields)
        if field is None or len(parts) < len(field.parts):
            return None
        if any(column not in table_plan.columns for _p, column, _r in parts):
            return None
        return key_expression(parts, table_plan.columns)

    def resolve(self, plan: _TablePlan, field_key: str, warnings: list[str]) -> str | None:
        if plan.table in self.cards:
            return None
        period_table = self._complete(plan, 'period_month')
        if period_table is None:
            return None
        sources: list[str] = []
        used: list[str] = []
        name = self.common_fields[field_key].name
        for card_table in self.cards:
            card = self._card(card_table)
            if card.excluded:
                continue
            field_expr = self._complete(card, field_key)
            period_card = self._complete(card, 'period_month')
            if field_expr is None or period_card is None:
                continue
            for meter_key in ('meter_id', 'eic'):
                key_table, key_card = self._complete(plan, meter_key), self._complete(card, meter_key)
                if key_table is not None and key_card is not None:
                    break
            else:
                continue
            join = plan.card_joins.get((card_table, meter_key))
            if join is None:
                join = _CardJoin(f'card{len(plan.card_joins)}', card, key_card, period_card,
                                 key_table, period_table)
                plan.card_joins[(card_table, meter_key)] = join
            join.fields[field_key] = field_expr
            label = self.catalog.label_column(card_table, field_key)
            if label and label in card.columns:
                join.labels[field_key] = label
                plan.card_labels.setdefault(
                    field_key, f'{join.alias}.{quote_identifier("__card_l_" + field_key)}')
            sources.append(f'{join.alias}.{quote_identifier("__card_f_" + field_key)}')
            used.append(card.label)
            self.checks.append((
                f"Sayaç kartı: {{n}} sayaçta dönem içinde birden fazla '{name}' değeri; "
                'en küçüğü alındı',
                f'SELECT count(*) FROM (SELECT 1 FROM ({card.source_sql}) AS csrc '
                f'WHERE {key_card} IS NOT NULL GROUP BY {key_card}, {period_card} '
                f'HAVING count(DISTINCT {field_expr}) > 1)'))
        if not sources:
            return None
        warnings.append(f"{plan.label} '{name}' sayaç kartından ({', '.join(used)})")
        return sources[0] if len(sources) == 1 else f'coalesce({", ".join(sources)})'


# ----------------------------------------------------------------- value picker

def distinct_values_sql(ref: FieldRef, spec: ReportSpec, catalog: FieldCatalog, run_catalog, engine,
                        config, snapshot, common_fields, *, limit: int = 500
                        ) -> tuple[str, tuple[str, ...]]:
    """SQL listing up to ``limit`` distinct values of a field for the filter dialog.

    A table field reads its own table; a common field reads the report's value
    tables that bind it (or, with none, the first table that binds it), with the
    same key rule the filter will apply. Returns (sql, run_ids); sql is '' when
    no table can supply values.
    """
    if ref.table is not None:
        tables = [ref.table]
    else:
        report_tables = list(dict.fromkeys(v.ref.table for v in spec.values if v.ref.table))
        bound = catalog.bound_tables(ref.key)
        tables = [t for t in report_tables if t in bound] or bound[:1]
    parts_sql: list[str] = []
    run_ids: list[str] = []
    for table in tables:
        plan = _prepare(table, spec.periods, run_catalog, engine, config, [])
        if plan.excluded:
            continue
        if ref.table is not None:
            if ref.key not in plan.columns:
                continue
            expression = quote_identifier(ref.key)
        else:
            field = common_fields.get(ref.key)
            parts = _parts(snapshot, table, ref.key, common_fields)
            if field is None or len(parts) < len(field.parts) or any(
                    column not in plan.columns for _p, column, _r in parts):
                continue
            expression = key_expression(parts, plan.columns)
        parts_sql.append(f'SELECT CAST({expression} AS VARCHAR) AS v FROM ({plan.source_sql}) AS src')
        run_ids += plan.run_ids
    if not parts_sql:
        return '', ()
    union = ' UNION '.join(parts_sql)
    sql = (f'SELECT DISTINCT v FROM ({union}) AS u WHERE v IS NOT NULL AND trim(v) <> \'\' '
           f'ORDER BY v LIMIT {int(limit)}')
    return sql, tuple(dict.fromkeys(run_ids))
