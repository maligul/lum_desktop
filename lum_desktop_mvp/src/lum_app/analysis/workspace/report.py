"""Report model of the analysis workspace (v0.1.47).

The UI only edits a ``ReportSpec``; the planner turns it into SQL. Every
class round-trips through JSON (``to_dict`` / ``from_dict``) so v0.1.48 can
save reports without a new format.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

Table = tuple[str, str]
SCHEMA = 1

AGGREGATIONS = ('sum', 'avg', 'min', 'max', 'count', 'distinct_count', 'first', 'last')
AGG_SYMBOLS = {'sum': 'Σ', 'avg': 'Ø', 'min': 'min', 'max': 'maks', 'count': '#',
               'distinct_count': '#≠', 'first': 'ilk', 'last': 'son'}
AGG_LABELS = {'sum': 'Toplam', 'avg': 'Ortalama', 'min': 'En küçük', 'max': 'En büyük',
              'count': 'Satır sayısı', 'distinct_count': 'Farklı sayısı', 'first': 'İlk',
              'last': 'Son'}
FILTER_OPS = ('eq', 'ne', 'in', 'not_in', 'contains', 'gt', 'ge', 'lt', 'le', 'between',
              'empty', 'not_empty')
VALUE_FILTER_OPS = ('eq', 'ne', 'gt', 'ge', 'lt', 'le', 'between', 'empty', 'not_empty')
GRAINS = ('', 'hour', 'day', 'month', 'year')


def _table(raw: Any) -> Table | None:
    return None if raw is None else (str(raw[0]), str(raw[1]))


@dataclass(frozen=True)
class FieldRef:
    table: Table | None      # None → common field
    key: str

    def to_dict(self) -> dict:
        return {'table': list(self.table) if self.table else None, 'key': self.key}

    @classmethod
    def from_dict(cls, raw: dict) -> 'FieldRef':
        return cls(_table(raw.get('table')), str(raw['key']))


@dataclass(frozen=True)
class Dim:
    ref: FieldRef
    grain: str = ''

    def to_dict(self) -> dict:
        return {'ref': self.ref.to_dict(), 'grain': self.grain}

    @classmethod
    def from_dict(cls, raw: dict) -> 'Dim':
        return cls(FieldRef.from_dict(raw['ref']), str(raw.get('grain', '')))


@dataclass(frozen=True)
class Value:
    ref: FieldRef
    aggregation: str
    label: str = ''
    unit_to: str = ''

    def to_dict(self) -> dict:
        return {'ref': self.ref.to_dict(), 'aggregation': self.aggregation,
                'label': self.label, 'unit_to': self.unit_to}

    @classmethod
    def from_dict(cls, raw: dict) -> 'Value':
        return cls(FieldRef.from_dict(raw['ref']), str(raw['aggregation']),
                   str(raw.get('label', '')), str(raw.get('unit_to', '')))


@dataclass(frozen=True)
class Filter:
    ref: FieldRef
    op: str
    values: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {'ref': self.ref.to_dict(), 'op': self.op, 'values': list(self.values)}

    @classmethod
    def from_dict(cls, raw: dict) -> 'Filter':
        return cls(FieldRef.from_dict(raw['ref']), str(raw['op']),
                   tuple(str(v) for v in raw.get('values', ())))


@dataclass(frozen=True)
class ValueFilter:
    label: str
    op: str
    values: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {'label': self.label, 'op': self.op, 'values': list(self.values)}

    @classmethod
    def from_dict(cls, raw: dict) -> 'ValueFilter':
        return cls(str(raw['label']), str(raw['op']), tuple(str(v) for v in raw.get('values', ())))


@dataclass(frozen=True)
class Calc:
    name: str
    formula: str
    level: str               # 'row' (one table) | 'summary' (over value columns)
    table: Table | None = None

    def to_dict(self) -> dict:
        return {'name': self.name, 'formula': self.formula, 'level': self.level,
                'table': list(self.table) if self.table else None}

    @classmethod
    def from_dict(cls, raw: dict) -> 'Calc':
        return cls(str(raw['name']), str(raw['formula']), str(raw['level']),
                   _table(raw.get('table')))


@dataclass(frozen=True)
class ReportSpec:
    periods: tuple[str, ...] = ()
    rows: tuple[Dim, ...] = ()
    columns: tuple[Dim, ...] = ()
    values: tuple[Value, ...] = ()
    filters: tuple[Filter, ...] = ()
    value_filters: tuple[ValueFilter, ...] = ()
    calcs: tuple[Calc, ...] = ()

    def to_dict(self) -> dict:
        return {'schema': SCHEMA, 'periods': list(self.periods),
                'rows': [d.to_dict() for d in self.rows],
                'columns': [d.to_dict() for d in self.columns],
                'values': [v.to_dict() for v in self.values],
                'filters': [f.to_dict() for f in self.filters],
                'value_filters': [f.to_dict() for f in self.value_filters],
                'calcs': [c.to_dict() for c in self.calcs]}

    @classmethod
    def from_dict(cls, raw: dict) -> 'ReportSpec':
        return cls(tuple(str(p) for p in raw.get('periods', ())),
                   tuple(Dim.from_dict(d) for d in raw.get('rows', ())),
                   tuple(Dim.from_dict(d) for d in raw.get('columns', ())),
                   tuple(Value.from_dict(v) for v in raw.get('values', ())),
                   tuple(Filter.from_dict(f) for f in raw.get('filters', ())),
                   tuple(ValueFilter.from_dict(f) for f in raw.get('value_filters', ())),
                   tuple(Calc.from_dict(c) for c in raw.get('calcs', ())))

    def validate(self) -> list[str]:
        problems: list[str] = []
        if not self.periods:
            problems.append('En az bir dönem seçin.')
        if not self.values:
            problems.append('Değerler rafına en az bir ölçü ekleyin.')
        seen: set[FieldRef] = set()
        for dim in self.rows + self.columns:
            if dim.ref in seen:
                problems.append(f"'{dim.ref.key}' rafa iki kez eklenmiş.")
            seen.add(dim.ref)
            if dim.grain not in GRAINS:
                problems.append(f'Bilinmeyen zaman kademesi: {dim.grain}')
        if len(self.columns) > 1:
            problems.append('Sütunlar rafında en fazla bir alan olabilir.')
        labels: set[str] = set()
        for value in self.values:
            if value.aggregation not in AGGREGATIONS:
                problems.append(f'Bilinmeyen toplama: {value.aggregation}')
            if value.label and value.label in labels:
                problems.append(f"'{value.label}' adı iki değerde kullanılmış.")
            labels.add(value.label)
        for item in self.filters:
            if item.op not in FILTER_OPS:
                problems.append(f'Bilinmeyen filtre işlemi: {item.op}')
        for item in self.value_filters:
            if item.op not in VALUE_FILTER_OPS:
                problems.append(f'Bilinmeyen filtre işlemi: {item.op}')
        names: set[str] = set()
        for calc in self.calcs:
            if calc.name in labels:
                problems.append(f"'{calc.name}' hesaplanan alan adı bir değerle aynı.")
            elif calc.name in names:
                problems.append(f"'{calc.name}' hesaplanan alan adı iki kez kullanılmış.")
            names.add(calc.name)
            if calc.level == 'row' and calc.table is None:
                problems.append(f"'{calc.name}' satır düzeyi hesaplanan alan için tablo seçilmeli.")
            if calc.level not in ('row', 'summary'):
                problems.append(f"'{calc.name}' düzeyi geçersiz: {calc.level}")
        return problems


def default_label(value: Value, field, table_label: str) -> str:
    """'Σ Üretim (Ekran 1 · Aylık Üretim)' — the label shown on the chip and column."""
    return f'{AGG_SYMBOLS.get(value.aggregation, value.aggregation)} {field.label} ({table_label})'
