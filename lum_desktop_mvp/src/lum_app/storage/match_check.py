"""Match check for common fields (v0.1.46 Veri Modeli).

Answers "do these two tables really share this key?" on the newest run of a
period, using the dictionary bindings and the key rules of analysis.joins:
distinct keys on each side, how many match, how many are only on one side,
examples. ``rule_agreement`` checks a derivation rule inside ONE table row by
row (e.g. eic_to_meter_id(eic) == meterId).
"""
from __future__ import annotations

from dataclasses import dataclass, field as dc_field
from typing import Any

from lum_app.analysis.joins import key_sql
from lum_app.analysis.sources import build_source, resolve_run_ids
from lum_app.analysis.spec import SourceSpec
from lum_app.errors import DatasetNotFoundError
from lum_app.storage.common_fields import CommonField
from lum_app.storage.query import quote_identifier
from lum_app.storage.run_use import run_read_lease

SAMPLE_LIMIT = 10


def binding_columns(snapshot: dict[str, Any], fields: dict[str, CommonField], group: str,
                    dataset: str, field_key: str) -> list[tuple[int, str, str]]:
    """(part, raw column, rule) bound to ``field_key`` in one table, by part."""
    field = fields.get(field_key)
    if field is None:
        raise DatasetNotFoundError(f'Ortak alan tanımlı değil: {field_key}')
    columns = snapshot.get('entries', {}).get(group, {}).get(dataset, {})
    found: dict[int, tuple[int, str, str]] = {}
    for column, entry in columns.items():
        for binding in entry.get('bindings') or []:
            if binding.get('field') != field_key:
                continue
            part = int(binding.get('part', 0))
            if part < len(field.parts):
                rule = binding.get('rule') or field.parts[part].rule
                found[part] = (part, column, rule)
    return [found[index] for index in sorted(found)]


def _require_complete(parts, field: CommonField, group: str, dataset: str) -> None:
    missing = [field.parts[i].name for i in range(len(field.parts)) if i not in {p for p, _, _ in parts}]
    if missing:
        raise DatasetNotFoundError(
            f"{group}/{dataset} tablosunda '{field.name}' ortak alanı bağlı değil "
            f"(eksik: {', '.join(missing)}). Veri Modeli'nde sütun bağlayın.")


def key_expression(parts: list[tuple[int, str, str]], columns: dict[str, str]) -> str:
    """SQL key; composite parts joined with '|', NULL when any part is NULL."""
    pieces = []
    for _part, column, rule in parts:
        if column not in columns:
            raise DatasetNotFoundError(f"Bağlı sütun bu çekimde yok: {column}")
        pieces.append(key_sql(quote_identifier(column), columns[column], rule))
    if len(pieces) == 1:
        return pieces[0]
    nulls = ' OR '.join(f'({p}) IS NULL' for p in pieces)
    return f"CASE WHEN {nulls} THEN NULL ELSE concat_ws('|', {', '.join(pieces)}) END"


@dataclass
class MatchReport:
    field: str
    left_label: str
    right_label: str
    left_values: int
    right_values: int
    matched: int
    left_only: int
    right_only: int
    left_nulls: int
    right_nulls: int
    left_samples: list[str] = dc_field(default_factory=list)
    right_samples: list[str] = dc_field(default_factory=list)

    def describe(self) -> str:
        def pct(part: int, whole: int) -> str:
            return f'%{100 * part / whole:.1f}' if whole else '%0'
        lines = [
            f"Ortak alan: {self.field}",
            f"{self.left_label}: {self.left_values:,} farklı değer (boş anahtarlı satır {self.left_nulls:,})",
            f"{self.right_label}: {self.right_values:,} farklı değer (boş anahtarlı satır {self.right_nulls:,})",
            f"eşleşen {self.matched:,} — sol tarafın {pct(self.matched, self.left_values)}, "
            f"sağ tarafın {pct(self.matched, self.right_values)}",
            f"yalnız solda {self.left_only:,}, yalnız sağda {self.right_only:,}",
        ]
        if self.left_samples:
            lines.append('yalnız solda örnek: ' + ', '.join(self.left_samples))
        if self.right_samples:
            lines.append('yalnız sağda örnek: ' + ', '.join(self.right_samples))
        return '\n'.join(lines)


@dataclass
class RuleAgreement:
    rows: int
    both_present: int
    equal: int
    differ: int
    samples: list[tuple[str, str]] = dc_field(default_factory=list)

    def describe(self) -> str:
        rate = f'%{100 * self.equal / self.both_present:.1f}' if self.both_present else '-'
        lines = [f"{self.rows:,} satır; iki değer de dolu {self.both_present:,}; "
                 f"aynı {self.equal:,} ({rate}); farklı {self.differ:,}"]
        if self.samples:
            lines.append('farklı örnekler (sol → sağ): ' +
                         ', '.join(f'{a} → {b}' for a, b in self.samples))
        return '\n'.join(lines)


def _spec(group: str, dataset: str, period: str) -> SourceSpec:
    return SourceSpec('dataset', group, dataset, (period,))


def _source(engine, catalog, config, spec: SourceSpec) -> tuple[str, dict[str, str]]:
    sql, _runs = build_source(spec, catalog, engine, config)
    return sql, {c.name: c.data_type for c in engine.columns(sql)}


def match_tables(engine, catalog, config, layout, snapshot: dict[str, Any],
                 fields: dict[str, CommonField], field_key: str, left: tuple[str, str],
                 right: tuple[str, str], period: str) -> MatchReport:
    field = fields.get(field_key)
    if field is None:
        raise DatasetNotFoundError(f'Ortak alan tanımlı değil: {field_key}')
    left_parts = binding_columns(snapshot, fields, *left, field_key)
    right_parts = binding_columns(snapshot, fields, *right, field_key)
    _require_complete(left_parts, field, *left)
    _require_complete(right_parts, field, *right)
    left_spec, right_spec = _spec(*left, period), _spec(*right, period)
    run_ids = tuple(dict.fromkeys(resolve_run_ids(left_spec, catalog)
                                  + resolve_run_ids(right_spec, catalog)))
    with run_read_lease(layout, run_ids):
        left_sql, left_columns = _source(engine, catalog, config, left_spec)
        right_sql, right_columns = _source(engine, catalog, config, right_spec)
        left_key = key_expression(left_parts, left_columns)
        right_key = key_expression(right_parts, right_columns)
        sql = f"""
            WITH lraw AS (SELECT {left_key} AS k FROM ({left_sql}) AS a),
                 rraw AS (SELECT {right_key} AS k FROM ({right_sql}) AS b),
                 l AS (SELECT DISTINCT k FROM lraw WHERE k IS NOT NULL),
                 r AS (SELECT DISTINCT k FROM rraw WHERE k IS NOT NULL)
            SELECT (SELECT count(*) FROM l), (SELECT count(*) FROM r),
                   (SELECT count(*) FROM l JOIN r USING (k)),
                   (SELECT count(*) FROM lraw WHERE k IS NULL),
                   (SELECT count(*) FROM rraw WHERE k IS NULL),
                   (SELECT list(k ORDER BY k) FROM (SELECT k FROM l ANTI JOIN r USING (k)
                                                    ORDER BY k LIMIT {SAMPLE_LIMIT})),
                   (SELECT list(k ORDER BY k) FROM (SELECT k FROM r ANTI JOIN l USING (k)
                                                    ORDER BY k LIMIT {SAMPLE_LIMIT}))
        """
        connection = engine.connect()
        try:
            lv, rv, matched, lnull, rnull, lsamples, rsamples = connection.execute(sql).fetchone()
        finally:
            connection.close()
    return MatchReport(field.name, f'{left[0]}/{left[1]}', f'{right[0]}/{right[1]}',
                       int(lv), int(rv), int(matched), int(lv) - int(matched),
                       int(rv) - int(matched), int(lnull), int(rnull),
                       [str(v) for v in lsamples or []], [str(v) for v in rsamples or []])


def rule_agreement(engine, catalog, config, layout, group: str, dataset: str, period: str,
                   left: tuple[str, str], right: tuple[str, str]) -> RuleAgreement:
    """Row-by-row: key_sql(left column, rule) vs key_sql(right column, rule)."""
    spec = _spec(group, dataset, period)
    with run_read_lease(layout, resolve_run_ids(spec, catalog)):
        sql, columns = _source(engine, catalog, config, spec)
        for column, _rule in (left, right):
            if column not in columns:
                raise DatasetNotFoundError(f"Sütun bu çekimde yok: {column}")
        a = key_sql(quote_identifier(left[0]), columns[left[0]], left[1])
        b = key_sql(quote_identifier(right[0]), columns[right[0]], right[1])
        query = f"""
            WITH t AS (SELECT {a} AS a, {b} AS b FROM ({sql}) AS s)
            SELECT count(*),
                   count(*) FILTER (WHERE a IS NOT NULL AND b IS NOT NULL),
                   count(*) FILTER (WHERE a IS NOT NULL AND b IS NOT NULL AND a = b),
                   (SELECT list([a, b] ORDER BY a) FROM (SELECT DISTINCT a, b FROM t
                     WHERE a IS NOT NULL AND b IS NOT NULL AND a <> b ORDER BY a LIMIT {SAMPLE_LIMIT}))
            FROM t
        """
        connection = engine.connect()
        try:
            rows, both, equal, samples = connection.execute(query).fetchone()
        finally:
            connection.close()
    return RuleAgreement(int(rows), int(both), int(equal), int(both) - int(equal),
                         [(str(x[0]), str(x[1])) for x in samples or []])
