"""Analysis definition and its compilation to one DuckDB query (v0.1.42, D2a).

Steps, in order (like a BI/Power Query pipeline):
  1. source rows
  2. calculated columns (formulas; may use previous calculated columns)
  3. row filter (boolean formula; may use group/window functions)
  4. optional summary: group-by columns + measures, optional pivot column
  5. calculated columns on the summary (e.g. ratio of two sums)

Nothing here touches data; the compiled SQL is executed by the caller.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

from lum_app.analysis.formula import FormulaError, column_kind, compile_formula
from lum_app.storage.query import ColumnInfo, quote_identifier

SCHEMA_VERSION = 2          # v2 (0.1.43): several tables + join steps
MAX_PIVOT_VALUES = 60
FILTER_COLUMN = '__lum_filter'

AGGREGATIONS: dict[str, str] = {
    'sum': 'Toplam', 'avg': 'Ortalama', 'min': 'Min.', 'max': 'Maks.', 'count': 'Sayı',
    'count_distinct': 'Ayrık sayı', 'median': 'Medyan', 'stddev': 'Std. sapma',
    'rows': 'Satır sayısı',
}
_NUMERIC_ONLY = {'sum', 'avg', 'median', 'stddev'}
_TYPE_SQL = {'number': 'DOUBLE', 'text': 'VARCHAR', 'boolean': 'BOOLEAN',
             'time': 'TIMESTAMP', 'date': 'DATE', 'any': 'VARCHAR'}


@dataclass(frozen=True)
class SourceSpec:
    kind: str = ''            # 'dataset' | 'merge12'
    group: str = ''
    dataset: str = ''
    periods: tuple[str, ...] = ()

    def to_json(self) -> dict[str, Any]:
        return {'kind': self.kind, 'group': self.group, 'dataset': self.dataset,
                'periods': list(self.periods)}

    @classmethod
    def from_json(cls, value: object) -> 'SourceSpec':
        if not isinstance(value, dict):
            return cls()
        return cls(str(value.get('kind', '')), str(value.get('group', '')),
                   str(value.get('dataset', '')),
                   tuple(str(p) for p in value.get('periods') or ()))


JOIN_KINDS: dict[str, str] = {
    'inner': 'Eşleşenler', 'left': 'Soldakilerin tümü + eşleşen',
    'full': 'İki tarafın tümü', 'anti': 'Yalnız eşleşmeyen (sol)', 'union': 'Alt alta ekle',
}
KEY_RULES: dict[str, str] = {
    'raw': 'Olduğu gibi', 'number': 'Sayı', 'text': 'Metin (boşluk/harf duyarsız)',
    'hour': 'Saat (İstanbul)', 'day': 'Gün', 'month': 'Ay',
    # v0.1.46 data model rules
    'meter_id': 'Sayaç kimliği', 'vkn': 'VKN', 'text_id': 'Kimlik (metin)',
    'eic_to_meter_id': 'EIC → Sayaç ID',
    # v0.1.46.post1: EIC only when the value starts with 40 (else no key)
    'eic': 'EIC (yalnız geçerli EIC: 40 + harf, 16 karakter)',
}


@dataclass(frozen=True)
class TableSpec:
    alias: str
    source: SourceSpec


@dataclass(frozen=True)
class KeyPair:
    left: str
    right: str
    rule: str = 'raw'


@dataclass(frozen=True)
class JoinStep:
    right: str                      # alias of the table joined to the current result
    how: str                        # JOIN_KINDS
    keys: Sequence[KeyPair] = ()
    allow_duplicates: bool = False  # user confirmed that duplicate keys may multiply rows

    def __post_init__(self) -> None:
        object.__setattr__(self, 'keys', tuple(self.keys))


@dataclass(frozen=True)
class CalcColumn:
    name: str
    formula: str


@dataclass(frozen=True)
class Measure:
    column: str
    aggregation: str
    name: str = ''

    def output_name(self) -> str:
        if self.name.strip():
            return self.name.strip()
        label = AGGREGATIONS.get(self.aggregation, self.aggregation)
        return label if self.aggregation == 'rows' else f'{label} {self.column}'


@dataclass(frozen=True)
class AnalysisSpec:
    source: SourceSpec = field(default_factory=SourceSpec)   # = tables[0].source (v1 API)
    tables: Sequence[TableSpec] = ()
    joins: Sequence[JoinStep] = ()
    calcs: Sequence[CalcColumn] = ()
    row_filter: str = ''
    group_by: Sequence[str] = ()
    measures: Sequence[Measure] = ()
    pivot_column: str | None = None
    post_calcs: Sequence[CalcColumn] = ()

    def __post_init__(self) -> None:   # list arguments are accepted; stored as tuples
        for name in ('tables', 'joins', 'calcs', 'group_by', 'measures', 'post_calcs'):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        object.__setattr__(self, 'pivot_column', self.pivot_column or None)
        if not self.tables and self.source.kind:
            object.__setattr__(self, 'tables', (TableSpec('A', self.source),))
        if self.tables and self.source != self.tables[0].source:
            object.__setattr__(self, 'source', self.tables[0].source)

    @property
    def grouped(self) -> bool:
        return bool(self.group_by or self.measures)

    def to_json(self) -> dict[str, Any]:
        return {
            'schema_version': SCHEMA_VERSION,
            'tables': [{'alias': t.alias, 'source': t.source.to_json()} for t in self.tables],
            'joins': [{'right': j.right, 'how': j.how, 'allow_duplicates': j.allow_duplicates,
                       'keys': [{'left': k.left, 'right': k.right, 'rule': k.rule} for k in j.keys]}
                      for j in self.joins],
            'calcs': [{'name': c.name, 'formula': c.formula} for c in self.calcs],
            'row_filter': self.row_filter,
            'group_by': list(self.group_by),
            'measures': [{'column': m.column, 'aggregation': m.aggregation, 'name': m.name}
                         for m in self.measures],
            'pivot_column': self.pivot_column,
            'post_calcs': [{'name': c.name, 'formula': c.formula} for c in self.post_calcs],
        }

    @classmethod
    def from_json(cls, value: object) -> 'AnalysisSpec':
        if not isinstance(value, dict) or value.get('schema_version') not in (1, SCHEMA_VERSION):
            return cls()
        if value.get('schema_version') == 1:         # one source → table "A"
            tables = [TableSpec('A', SourceSpec.from_json(value.get('source')))]
            if not tables[0].source.kind:
                tables = []
            joins = []
        else:
            tables = [TableSpec(str(t.get('alias', '')), SourceSpec.from_json(t.get('source')))
                      for t in value.get('tables') or () if isinstance(t, dict)]
            joins = [JoinStep(str(j.get('right', '')), str(j.get('how', '')),
                              [KeyPair(str(k.get('left', '')), str(k.get('right', '')),
                                       str(k.get('rule', 'raw')))
                               for k in j.get('keys') or () if isinstance(k, dict)],
                              bool(j.get('allow_duplicates', False)))
                     for j in value.get('joins') or () if isinstance(j, dict)]

        def calcs(items):
            return [CalcColumn(str(i.get('name', '')), str(i.get('formula', '')))
                    for i in items or () if isinstance(i, dict)]
        return cls(
            tables=tables, joins=joins,
            calcs=calcs(value.get('calcs')),
            row_filter=str(value.get('row_filter') or ''),
            group_by=[str(g) for g in value.get('group_by') or ()],
            measures=[Measure(str(m.get('column', '')), str(m.get('aggregation', '')),
                              str(m.get('name', '')))
                      for m in value.get('measures') or () if isinstance(m, dict)],
            pivot_column=value.get('pivot_column') or None,
            post_calcs=calcs(value.get('post_calcs')),
        )


@dataclass(frozen=True)
class CompiledAnalysis:
    sql: str
    grouped: bool
    columns: tuple[ColumnInfo, ...]   # best-effort output schema (pivot names included)


DistinctFn = Callable[[str, str], list]


def _literal(text: str) -> str:
    return "'" + str(text).replace("'", "''") + "'"


def _find(columns: Sequence[ColumnInfo], name: str) -> ColumnInfo | None:
    for column in columns:
        if column.name == name:
            return column
    return None


def _add_calcs(sql: str, columns: list[ColumnInfo], calcs: Sequence[CalcColumn],
               label: str) -> str:
    for index, calc in enumerate(calcs):
        name = calc.name.strip()
        if not name:
            raise FormulaError(f'{label} {index + 1}: hesaplanan sütun adı boş olamaz')
        if name.casefold() in {c.name.casefold() for c in columns}:
            raise FormulaError(f'"{name}" adlı bir sütun zaten var; başka bir ad seçin')
        try:
            compiled = compile_formula(calc.formula, columns)
        except FormulaError as exc:
            raise FormulaError(f'"{name}": {exc}') from exc
        sql = (f'SELECT *, ({compiled.sql}) AS {quote_identifier(name)} '
               f'FROM ({sql}) AS _lum_c{len(columns)}')
        columns.append(ColumnInfo(name, _TYPE_SQL[compiled.type]))
    return sql


def compile_analysis(spec: AnalysisSpec, base_sql: str, base_columns: Sequence[ColumnInfo],
                     distinct_values: DistinctFn | None = None) -> CompiledAnalysis:
    columns = list(base_columns)
    sql = f'SELECT * FROM ({base_sql}) AS _lum_base'
    sql = _add_calcs(sql, columns, spec.calcs, 'Hesaplanan sütun')

    if spec.row_filter.strip():
        try:
            condition = compile_formula(spec.row_filter, columns)
        except FormulaError as exc:
            raise FormulaError(f'Satır filtresi: {exc}') from exc
        if condition.type != 'boolean':
            raise FormulaError('Satır filtresi bir koşul olmalı (ör. [Üretim] > 0)')
        flag = quote_identifier(FILTER_COLUMN)
        sql = (f'SELECT * EXCLUDE ({flag}) FROM (SELECT *, ({condition.sql}) AS {flag} '
               f'FROM ({sql}) AS _lum_f0) AS _lum_f1 WHERE {flag}')

    if not spec.grouped:
        if spec.pivot_column or spec.post_calcs:
            raise FormulaError('Sütunlara yayma ve özet sonrası formüller için önce gruplama veya ölçü seçin')
        return CompiledAnalysis(sql, False, tuple(columns))

    group_cols: list[ColumnInfo] = []
    for name in spec.group_by:
        column = _find(columns, name)
        if column is None:
            raise FormulaError(f'Gruplama sütunu bulunamadı: {name}')
        group_cols.append(column)
    measures = list(spec.measures) or [Measure('', 'rows')]
    measure_parts: list[tuple[str, str]] = []      # (aggregate expression, output name)
    for measure in measures:
        if measure.aggregation not in AGGREGATIONS:
            raise FormulaError(f'Bilinmeyen özet işlemi: {measure.aggregation}')
        if measure.aggregation == 'rows':
            measure_parts.append(('count(*)', measure.output_name()))
            continue
        column = _find(columns, measure.column)
        if column is None:
            raise FormulaError(f'Ölçü sütunu bulunamadı: {measure.column}')
        kind = column_kind(column.data_type)
        ref = quote_identifier(column.name)
        if measure.aggregation in _NUMERIC_ONLY:
            if kind == 'boolean':
                ref = f'CAST({ref} AS INTEGER)'
            elif kind != 'number':
                # Screens 5/6 store numbers as text ('3.741750000', '9,5'): convert like formulas.
                ref = f"TRY_CAST(replace(CAST({ref} AS VARCHAR), ',', '.') AS DOUBLE)"
        expression = {
            'sum': f'sum({ref})', 'avg': f'avg({ref})', 'min': f'min({ref})',
            'max': f'max({ref})', 'count': f'count({ref})',
            'count_distinct': f'count(DISTINCT {ref})', 'median': f'median({ref})',
            'stddev': f'stddev_samp({ref})',
        }[measure.aggregation]
        measure_parts.append((expression, measure.output_name()))

    group_sql = ', '.join(quote_identifier(c.name) for c in group_cols)
    selects = [quote_identifier(c.name) for c in group_cols]
    out_columns = list(group_cols)
    if spec.pivot_column:
        pivot = _find(columns, spec.pivot_column)
        if pivot is None:
            raise FormulaError(f'Sütunlara yayılacak sütun bulunamadı: {spec.pivot_column}')
        if pivot.name in spec.group_by:
            raise FormulaError('Sütunlara yayılan sütun aynı zamanda gruplama sütunu olamaz')
        if distinct_values is None:
            raise FormulaError('Sütunlara yayma için değer listesi alınamadı')
        values = distinct_values(sql, pivot.name)
        if len(values) > MAX_PIVOT_VALUES:
            raise FormulaError(
                f'Sütunlara yayılacak sütunda çok fazla farklı değer var; en fazla '
                f'{MAX_PIVOT_VALUES} olabilir. Daha kaba bir sütun seçin (ör. tarih yerine SAAT veya AY).')
        ref = quote_identifier(pivot.name)
        for value in values:
            condition = f'{ref} IS NULL' if value is None else f'CAST({ref} AS VARCHAR) = {_literal(value)}'
            label = '(boş)' if value is None else str(value)
            for expression, name in measure_parts:
                out = label if len(measure_parts) == 1 else f'{label} | {name}'
                selects.append(f'{expression} FILTER (WHERE {condition}) AS {quote_identifier(out)}')
                out_columns.append(ColumnInfo(out, 'DOUBLE'))
    else:
        for expression, name in measure_parts:
            selects.append(f'{expression} AS {quote_identifier(name)}')
            out_columns.append(ColumnInfo(name, 'DOUBLE'))
    names = [c.name.casefold() for c in out_columns]
    duplicates = sorted({n for n in names if names.count(n) > 1})
    if duplicates:
        raise FormulaError(f'Özet sütun adları tekrar ediyor: {", ".join(duplicates)}; '
                           'ölçülere farklı adlar verin')
    sql = f'SELECT {", ".join(selects)} FROM ({sql}) AS _lum_g'
    if group_sql:
        sql += f' GROUP BY {group_sql}'
    sql = _add_calcs(sql, out_columns, spec.post_calcs, 'Özet sonrası sütun')
    if group_sql:
        sql = f'SELECT * FROM ({sql}) AS _lum_o ORDER BY {group_sql}'
    return CompiledAnalysis(sql, True, tuple(out_columns))
