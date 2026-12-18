"""Combine an analysis' tables: join any table to any other, or stack them (v0.1.43).

* With joins, every column is prefixed with its table alias (``Özet.meterId``)
  so identical names from different sources never collide.
* Keys are compared through a rule (number, trimmed/case-insensitive text,
  Istanbul hour/day/month) because the same field is stored differently
  across screens (e.g. ``meterId`` BIGINT vs VARCHAR, ``+03:00`` vs ``Z``).
* ``audit_join`` counts matched/unmatched rows and duplicate keys *before*
  the result is built, so silent row multiplication (inflated totals) can be
  shown to the user and must be confirmed.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Mapping, Sequence

from lum_app.analysis.formula import FormulaError, folded_text_sql, local_time_sql
from lum_app.analysis.spec import JOIN_KINDS, KEY_RULES, AnalysisSpec, JoinStep
from lum_app.storage.query import ColumnInfo, quote_identifier

TABLE_COLUMN = '_lum_tablo'


@dataclass(frozen=True)
class JoinPlan:
    step: JoinStep
    left_sql: str
    right_sql: str
    left_keys: tuple[str, ...]     # SQL expressions over alias ``l``
    right_keys: tuple[str, ...]    # SQL expressions over alias ``r``


@dataclass(frozen=True)
class Combined:
    sql: str
    columns: tuple[ColumnInfo, ...]
    steps: tuple[JoinPlan, ...]


@dataclass(frozen=True)
class JoinAudit:
    how: str
    left_rows: int
    right_rows: int
    left_matched: int
    right_matched: int
    left_duplicate_keys: int
    right_duplicate_keys: int
    joined_rows: int               # rows produced by the matching part

    @property
    def left_unmatched(self) -> int:
        return self.left_rows - self.left_matched

    @property
    def right_unmatched(self) -> int:
        return self.right_rows - self.right_matched

    @property
    def multiplies_rows(self) -> bool:
        if self.how == 'anti':
            return False
        return self.joined_rows > self.left_matched or self.joined_rows > self.right_matched

    def describe(self, left: str, right: str) -> str:
        lines = [
            f'{JOIN_KINDS.get(self.how, self.how)}: {left} ⟷ {right}',
            f'  {left}: {self.left_rows:,} satır · eşleşen {self.left_matched:,} · '
            f'eşleşmeyen {self.left_unmatched:,}',
            f'  {right}: {self.right_rows:,} satır · eşleşen {self.right_matched:,} · '
            f'eşleşmeyen {self.right_unmatched:,}',
            f'  Eşleşmeden oluşan satır: {self.joined_rows:,}',
        ]
        if self.right_duplicate_keys:
            lines.append(f'  ⚠ {right} tarafında {self.right_duplicate_keys:,} anahtar tekrar ediyor: '
                         f'{left} satırları çoğalır, {left} toplamları şişer.')
        if self.left_duplicate_keys:
            lines.append(f'  ⚠ {left} tarafında {self.left_duplicate_keys:,} anahtar tekrar ediyor: '
                         f'{right} satırları çoğalır, {right} toplamları şişer.')
        return '\n'.join(lines)


def _text_id_sql(reference: str) -> str:
    """Identifier as trimmed text; numbers lose a trailing '.0' (12345.0 -> '12345')."""
    text = f"trim(CAST({reference} AS VARCHAR))"
    return f"NULLIF(regexp_replace({text}, '\\.0+$', ''), '')"


def key_sql(reference: str, data_type: str, rule: str) -> str:
    if rule == 'raw':
        return reference
    if rule == 'number':
        return f"TRY_CAST(replace(trim(CAST({reference} AS VARCHAR)), ',', '.') AS DOUBLE)"
    if rule == 'text':
        return folded_text_sql(reference)
    if rule in ('meter_id', 'text_id'):
        return _text_id_sql(reference)
    if rule == 'vkn':
        text = _text_id_sql(reference)
        return (f"CASE WHEN regexp_full_match({text}, '[0-9]{{1,9}}') "
                f"THEN lpad({text}, 10, '0') ELSE {text} END")
    if rule == 'eic':
        # Mixed columns (uniqueId) hold an EIC or an installation number; only
        # values starting with 40 are EICs, the rest get no key and never match.
        # An EIC is 16 characters: office code 40, a type letter (Z, X, W …)
        # and 13 more; 10-digit installation numbers like 4000799438 also
        # start with 40 and must not pass (18.12 match report).
        eic = f"upper(trim(CAST({reference} AS VARCHAR)))"
        return f"CASE WHEN regexp_full_match({eic}, '40[A-Z][0-9A-Z-]{{13}}') THEN {eic} END"
    if rule == 'eic_to_meter_id':
        # EIC: drop the 4-char prefix (40Z, 40X, 40Z1 …), leading zeros and the
        # check character; anything that is not then all digits is no meter id.
        eic = f"upper(trim(CAST({reference} AS VARCHAR)))"
        core = f"ltrim(substr({eic}, 5, length({eic}) - 5), '0')"
        return (f"CASE WHEN starts_with({eic}, '40') AND regexp_full_match({core}, '[0-9]+') "
                f"THEN {core} END")
    time = local_time_sql(reference, data_type)
    if rule == 'hour':
        return f"date_trunc('hour', {time})"
    if rule == 'day':
        return f'CAST({time} AS DATE)'
    if rule == 'month':
        # Period text 'YYYY-MM' (_lum_period) is not a timestamp: keep it as is.
        text = f"trim(CAST({reference} AS VARCHAR))"
        return (f"CASE WHEN regexp_full_match({text}, '[0-9]{{4}}-[0-9]{{2}}') THEN {text} "
                f"ELSE strftime({time}, '%Y-%m') END")
    raise FormulaError(f'Bilinmeyen anahtar kuralı: {rule}')


def _literal(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def _prefixed(alias: str, sql: str, columns: Sequence[ColumnInfo]) -> tuple[str, list[ColumnInfo]]:
    parts = ', '.join(f'{quote_identifier(c.name)} AS {quote_identifier(f"{alias}.{c.name}")}'
                      for c in columns)
    return (f'SELECT {parts} FROM ({sql}) AS _lum_t',
            [ColumnInfo(f'{alias}.{c.name}', c.data_type) for c in columns])


def _resolve(columns: Sequence[ColumnInfo], name: str, side: str) -> ColumnInfo:
    for column in columns:
        if column.name == name:
            return column
    suffix = [c for c in columns if c.name.endswith('.' + name)]
    if len(suffix) == 1:
        return suffix[0]
    raise FormulaError(f'{side} anahtar sütunu bulunamadı: {name}')


def _validate(spec: AnalysisSpec, tables: Mapping[str, tuple]) -> None:
    aliases = [t.alias.strip() for t in spec.tables]
    if not aliases:
        raise FormulaError('En az bir tablo ekleyin.')
    for alias in aliases:
        if not alias:
            raise FormulaError('Tablo adı boş olamaz.')
        if any(ch in alias for ch in '.[]'):
            raise FormulaError(f'Tablo adında . [ ] kullanılamaz: {alias}')
    folded = [a.casefold() for a in aliases]
    duplicates = sorted({a for a in aliases if folded.count(a.casefold()) > 1})
    if duplicates:
        raise FormulaError(f'Tablo adı tekrar ediyor: {", ".join(duplicates)}')
    kinds = {j.how for j in spec.joins}
    if 'union' in kinds and kinds - {'union'}:
        raise FormulaError('Alt alta ekleme ile birleştirme aynı analizde kullanılamaz; '
                           'önce birini seçin (sonraki sürümde birlikte desteklenecek).')
    used = []
    for join in spec.joins:
        if join.how not in JOIN_KINDS:
            raise FormulaError(f'Bilinmeyen birleştirme türü: {join.how}')
        if join.right == aliases[0]:
            raise FormulaError(f'{join.right} ilk tablo; birleştirmenin sağ tarafı başka bir tablo olmalı.')
        if join.right not in aliases:
            raise FormulaError(f'Birleştirmedeki tablo bulunamadı: {join.right}')
        if join.right in used:
            raise FormulaError(f'{join.right} tablosu birden çok kez birleştirilmiş.')
        used.append(join.right)
        if join.how != 'union' and not join.keys:
            raise FormulaError(f'{join.right} birleştirmesi için en az bir anahtar çifti seçin.')
        for key in join.keys:
            if key.rule not in KEY_RULES:
                raise FormulaError(f'Bilinmeyen anahtar kuralı: {key.rule}')
    unused = [a for a in aliases[1:] if a not in used]
    if unused:
        raise FormulaError(f'{", ".join(unused)} tablosu hiçbir birleştirmede kullanılmıyor.')
    missing = [a for a in aliases if a not in tables]
    if missing:
        raise FormulaError(f'Tablo verisi hazırlanamadı: {", ".join(missing)}')


def combine_tables(spec: AnalysisSpec,
                   tables: Mapping[str, tuple[str, Sequence[ColumnInfo]]]) -> Combined:
    """tables: alias → (source SQL, columns). Returns the combined SQL and its plan."""
    _validate(spec, tables)
    first = spec.tables[0].alias
    sql, columns = tables[first][0], list(tables[first][1])
    if not spec.joins:
        return Combined(sql, tuple(columns), ())
    if all(j.how == 'union' for j in spec.joins):
        parts = [f'SELECT *, {_literal(first)} AS {quote_identifier(TABLE_COLUMN)} FROM ({sql}) AS _lum_u0']
        names = {c.name: c for c in columns}
        for index, join in enumerate(spec.joins, start=1):
            right_sql, right_cols = tables[join.right]
            parts.append(f'SELECT *, {_literal(join.right)} AS {quote_identifier(TABLE_COLUMN)} '
                         f'FROM ({right_sql}) AS _lum_u{index}')
            for column in right_cols:
                if column.name in names and names[column.name].data_type != column.data_type:
                    names[column.name] = ColumnInfo(column.name, 'VARCHAR')
                names.setdefault(column.name, column)
        merged = list(names.values()) + [ColumnInfo(TABLE_COLUMN, 'VARCHAR')]
        return Combined(' UNION ALL BY NAME '.join(parts), tuple(merged), ())

    sql, columns = _prefixed(first, sql, columns)
    plans = []
    for join in spec.joins:
        right_raw_sql, right_raw_cols = tables[join.right]
        right_sql, right_cols = _prefixed(join.right, right_raw_sql, right_raw_cols)
        left_keys, right_keys = [], []
        for key in join.keys:
            left = _resolve(columns, key.left, 'Sol')
            right = _resolve(right_cols, key.right if key.right.startswith(join.right + '.')
                             else f'{join.right}.{key.right}', 'Sağ')
            left_keys.append(key_sql(f'l.{quote_identifier(left.name)}', left.data_type, key.rule))
            right_keys.append(key_sql(f'r.{quote_identifier(right.name)}', right.data_type, key.rule))
        condition = ' AND '.join(f'{a} = {b}' for a, b in zip(left_keys, right_keys))
        plans.append(JoinPlan(join, sql, right_sql, tuple(left_keys), tuple(right_keys)))
        if join.how == 'anti':
            sql = f'SELECT l.* FROM ({sql}) AS l ANTI JOIN ({right_sql}) AS r ON {condition}'
            continue
        kind = {'inner': 'INNER JOIN', 'left': 'LEFT JOIN', 'full': 'FULL OUTER JOIN'}[join.how]
        sql = f'SELECT l.*, r.* FROM ({sql}) AS l {kind} ({right_sql}) AS r ON {condition}'
        columns += right_cols
    return Combined(sql, tuple(columns), tuple(plans))


def audit_join(fetchone: Callable[[str], tuple], plan: JoinPlan) -> JoinAudit:
    """One query that counts matched/unmatched rows and duplicate keys."""
    n = len(plan.left_keys)
    keys = [f'k{i}' for i in range(n)]
    left_select = ', '.join(f'{expr} AS k{i}' for i, expr in enumerate(plan.left_keys))
    right_select = ', '.join(f'{expr} AS k{i}' for i, expr in enumerate(plan.right_keys))
    on = ' AND '.join(f'lk.{k} = rk.{k}' for k in keys)
    not_null = ' AND '.join(f'{k} IS NOT NULL' for k in keys)
    sql = f'''
        WITH lk AS (SELECT {left_select}, count(*) AS c FROM ({plan.left_sql}) AS l GROUP BY ALL),
             rk AS (SELECT {right_select}, count(*) AS c FROM ({plan.right_sql}) AS r GROUP BY ALL),
             m AS (SELECT lk.c AS lc, rk.c AS rc FROM lk JOIN rk ON {on})
        SELECT (SELECT coalesce(sum(c), 0) FROM lk), (SELECT coalesce(sum(c), 0) FROM rk),
               (SELECT coalesce(sum(lc), 0) FROM m), (SELECT coalesce(sum(rc), 0) FROM m),
               (SELECT count(*) FROM lk WHERE c > 1 AND {not_null}),
               (SELECT count(*) FROM rk WHERE c > 1 AND {not_null}),
               (SELECT coalesce(sum(lc * rc), 0) FROM m)
    '''
    row = fetchone(sql)
    return JoinAudit(plan.step.how, *(int(v) for v in row))
