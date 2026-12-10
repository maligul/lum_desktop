"""Turkish Excel-style formula language compiled to safe DuckDB SQL (v0.1.42).

Syntax (like Turkish Excel):
  * columns in brackets: ``[Okuma Tipi]`` (``]]`` for a literal ``]``)
  * argument separator ``;`` and decimal comma or point: ``YUVARLA([x]; 2)``, ``1,5``
  * operators ``+ - * / ^ &`` and ``= <> < <= > >=``
  * text in double quotes (``""`` inside), booleans ``DOĞRU`` / ``YANLIŞ``
  * function names are case-insensitive, with or without Turkish letters and
    with English aliases (``EĞER`` = ``EGER`` = ``IF``)

Safety: only whitelisted functions are translated and every column is a
quoted identifier, so a formula can never read or write files or run raw SQL.

Excel-like semantics kept on purpose: text comparison ignores case (Turkish
dotted/dotless i folded together); division by zero, an unparsable number or
date give a blank (NULL) instead of an error.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Callable, Sequence

from lum_app.storage.query import ColumnInfo, quote_identifier

TIMEZONE = 'Europe/Istanbul'


class FormulaError(ValueError):
    """A formula that cannot be compiled; message is for the end user."""


@dataclass(frozen=True)
class Compiled:
    sql: str
    type: str                     # number | text | boolean | time | date | any
    uses_window: bool = False
    columns_used: tuple[str, ...] = ()


@dataclass
class _Expr:
    sql: str
    type: str
    window: bool = False


# ------------------------------------------------------------------ tokens

_TOKEN = re.compile(r'''
    (?P<ws>\s+)
  | (?P<number>\d+(?:[.,]\d+)?(?:[eE][+-]?\d+)?)
  | (?P<op><=|>=|<>|[-+*/^&=<>();,])
  | (?P<name>[^\W\d][\w.]*)
''', re.VERBOSE | re.UNICODE)


@dataclass
class _Tok:
    kind: str
    value: str
    pos: int


def _tokenize(text: str) -> list[_Tok]:
    tokens: list[_Tok] = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == '[':
            j, buf = i + 1, []
            while True:
                if j >= len(text):
                    raise FormulaError(f'Kapanmamış sütun adı "[" (konum {i + 1})')
                if text[j] == ']':
                    if j + 1 < len(text) and text[j + 1] == ']':
                        buf.append(']')
                        j += 2
                        continue
                    break
                buf.append(text[j])
                j += 1
            tokens.append(_Tok('column', ''.join(buf), i))
            i = j + 1
            continue
        if ch == '"':
            j, buf = i + 1, []
            while True:
                if j >= len(text):
                    raise FormulaError(f'Kapanmamış metin (") (konum {i + 1})')
                if text[j] == '"':
                    if j + 1 < len(text) and text[j + 1] == '"':
                        buf.append('"')
                        j += 2
                        continue
                    break
                buf.append(text[j])
                j += 1
            tokens.append(_Tok('string', ''.join(buf), i))
            i = j + 1
            continue
        match = _TOKEN.match(text, i)
        if not match:
            raise FormulaError(f'Tanınmayan karakter "{ch}" (konum {i + 1})')
        kind = match.lastgroup
        if kind != 'ws':
            tokens.append(_Tok(kind, match.group(), i))
        i = match.end()
    tokens.append(_Tok('end', '', len(text)))
    return tokens


# ------------------------------------------------------------------ types

_NUMERIC = ('TINYINT', 'SMALLINT', 'INTEGER', 'BIGINT', 'HUGEINT', 'UTINYINT', 'USMALLINT',
            'UINTEGER', 'UBIGINT', 'UHUGEINT', 'FLOAT', 'DOUBLE', 'DECIMAL', 'REAL', 'INT')


def column_kind(data_type: str) -> str:
    t = data_type.upper()
    if t.startswith(_NUMERIC):
        return 'number'
    if t == 'BOOLEAN':
        return 'boolean'
    if t.startswith('TIMESTAMP') and ('TIME ZONE' in t or 'TZ' in t):
        return 'timestamptz'
    if t.startswith('TIMESTAMP'):
        return 'time'
    if t == 'DATE':
        return 'date'
    if t in ('VARCHAR', 'TEXT', 'STRING') or t.startswith('VARCHAR'):
        return 'text'
    return 'any'


def _fold(sql: str) -> str:
    # Excel ignores case; fold Turkish dotted/dotless i together.
    return f"replace(upper(CAST({sql} AS VARCHAR)), 'İ', 'I')"


def _num(e: _Expr) -> str:
    if e.type == 'number':
        return e.sql
    if e.type == 'boolean':
        return f'CAST({e.sql} AS INTEGER)'
    return f"TRY_CAST(replace(CAST({e.sql} AS VARCHAR), ',', '.') AS DOUBLE)"


def _text(e: _Expr) -> str:
    return e.sql if e.type == 'text' else f'CAST({e.sql} AS VARCHAR)'


def _bool(e: _Expr) -> str:
    if e.type == 'boolean':
        return e.sql
    if e.type == 'number':
        return f'(({e.sql}) <> 0)'
    raise FormulaError('Burada mantıksal bir koşul bekleniyor (ör. [Üretim] > 0)')


def _time(e: _Expr) -> str:
    if e.type == 'time':
        return e.sql
    if e.type == 'date':
        return f'CAST({e.sql} AS TIMESTAMP)'
    text = _text(e)
    # Values with an offset/Z are converted to Istanbul time; naive values are local.
    return (f"CASE WHEN regexp_matches({text}, '(Z|[+-][0-9]{{2}}:?[0-9]{{2}})$') "
            f"THEN timezone('{TIMEZONE}', TRY_CAST({text} AS TIMESTAMPTZ)) "
            f"ELSE TRY_CAST({text} AS TIMESTAMP) END")


def _unify(a: _Expr, b: _Expr) -> tuple[str, str, str]:
    if a.type == b.type:
        return a.sql, b.sql, a.type
    if {a.type, b.type} <= {'number', 'boolean'}:
        return _num(a), _num(b), 'number'
    if 'text' in (a.type, b.type):
        return _text(a), _text(b), 'text'
    if {a.type, b.type} <= {'time', 'date'}:
        return _time(a), _time(b), 'time'
    return a.sql, b.sql, 'any'


def _literal(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


# --------------------------------------------------------------- functions

_FN: dict[str, tuple[int, int | None, Callable[[list[_Expr]], _Expr]]] = {}


def _key(name: str) -> str:
    out = name.upper().replace('İ', 'I')
    for src, dst in (('Ğ', 'G'), ('Ü', 'U'), ('Ş', 'S'), ('Ö', 'O'), ('Ç', 'C')):
        out = out.replace(src, dst)
    return out


def _register(names: Sequence[str], low: int, high: int | None):
    def deco(fn):
        for name in names:
            _FN[_key(name)] = (low, high, fn)
        return fn
    return deco


def _window(args: list[_Expr], start: int) -> str:
    parts = ', '.join(a.sql for a in args[start:])
    return f'OVER (PARTITION BY {parts})' if parts else 'OVER ()'


@_register(('EĞER', 'IF'), 3, 3)
def _if(a):
    then, other, kind = _unify(a[1], a[2])
    return _Expr(f'CASE WHEN {_bool(a[0])} THEN {then} ELSE {other} END', kind)


@_register(('VE', 'AND'), 1, None)
def _and(a):
    return _Expr('(' + ' AND '.join(_bool(x) for x in a) + ')', 'boolean')


@_register(('YADA', 'OR'), 1, None)
def _or(a):
    return _Expr('(' + ' OR '.join(_bool(x) for x in a) + ')', 'boolean')


@_register(('DEĞİL', 'NOT'), 1, 1)
def _not(a):
    return _Expr(f'(NOT {_bool(a[0])})', 'boolean')


@_register(('DOĞRU', 'TRUE'), 0, 0)
def _true(a):
    return _Expr('TRUE', 'boolean')


@_register(('YANLIŞ', 'FALSE'), 0, 0)
def _false(a):
    return _Expr('FALSE', 'boolean')


@_register(('EBOŞSA', 'ISBLANK'), 1, 1)
def _isblank(a):
    return _Expr(f"({a[0].sql} IS NULL OR CAST({a[0].sql} AS VARCHAR) = '')", 'boolean')


@_register(('ESAYIYSA', 'ISNUMBER'), 1, 1)
def _isnumber(a):
    return _Expr(f'({_num(a[0])} IS NOT NULL)', 'boolean')


@_register(('EĞERHATA', 'IFERROR', 'BOŞSA', 'IFNULL'), 2, 2)
def _iferror(a):
    first, second, kind = _unify(a[0], a[1])
    return _Expr(f'COALESCE({first}, {second})', kind)


def _math1(names, template):
    @_register(names, 1, 1)
    def fn(a, template=template):
        return _Expr(template.format(x=_num(a[0])), 'number')
    return fn


_math1(('MUTLAK', 'ABS'), 'abs({x})')
_math1(('TAMSAYI', 'INT'), 'floor({x})')
_math1(('KAREKÖK', 'SQRT'), 'CASE WHEN {x} >= 0 THEN sqrt({x}) END')
_math1(('LN',), 'CASE WHEN {x} > 0 THEN ln({x}) END')
_math1(('LOG10',), 'CASE WHEN {x} > 0 THEN log10({x}) END')
_math1(('İŞARET', 'SIGN'), 'sign({x})')


@_register(('YUVARLA', 'ROUND'), 1, 2)
def _round(a):
    digits = f'CAST({_num(a[1])} AS INTEGER)' if len(a) > 1 else '0'
    return _Expr(f'round(CAST({_num(a[0])} AS DOUBLE), {digits})', 'number')


@_register(('KUVVET', 'POWER'), 2, 2)
def _power(a):
    return _Expr(f'power({_num(a[0])}, {_num(a[1])})', 'number')


@_register(('BÖL', 'DIVIDE'), 2, 2)
def _divide(a):
    return _Expr(f'({_num(a[0])} / NULLIF({_num(a[1])}, 0))', 'number')


@_register(('MOD',), 2, 2)
def _mod(a):
    return _Expr(f'({_num(a[0])} % NULLIF({_num(a[1])}, 0))', 'number')


@_register(('MAK', 'MAX'), 1, None)
def _max(a):
    return _Expr('greatest(' + ', '.join(_num(x) for x in a) + ')', 'number')


@_register(('MİN', 'MIN'), 1, None)
def _min(a):
    return _Expr('least(' + ', '.join(_num(x) for x in a) + ')', 'number')


@_register(('UZUNLUK', 'LEN'), 1, 1)
def _len(a):
    return _Expr(f'length({_text(a[0])})', 'number')


@_register(('BİRLEŞTİR', 'CONCAT'), 1, None)
def _concat(a):
    return _Expr('concat(' + ', '.join(_text(x) for x in a) + ')', 'text')


@_register(('İÇERİR', 'CONTAINS'), 2, 2)
def _contains(a):
    return _Expr(f'contains({_fold(a[0].sql)}, {_fold(a[1].sql)})', 'boolean')


@_register(('BÜYÜKHARF', 'UPPER'), 1, 1)
def _upper(a):
    return _Expr(f'upper({_text(a[0])})', 'text')


@_register(('KÜÇÜKHARF', 'LOWER'), 1, 1)
def _lower(a):
    return _Expr(f'lower({_text(a[0])})', 'text')


@_register(('KIRP', 'TRIM'), 1, 1)
def _trim(a):
    return _Expr(f'trim({_text(a[0])})', 'text')


@_register(('PARÇAAL', 'MID'), 3, 3)
def _mid(a):
    return _Expr(f'substr({_text(a[0])}, CAST({_num(a[1])} AS BIGINT), '
                 f'CAST({_num(a[2])} AS BIGINT))', 'text')


@_register(('SOLDAN', 'LEFT'), 1, 2)
def _left(a):
    n = f'CAST({_num(a[1])} AS BIGINT)' if len(a) > 1 else '1'
    return _Expr(f'left({_text(a[0])}, {n})', 'text')


@_register(('SAĞDAN', 'RIGHT'), 1, 2)
def _right(a):
    n = f'CAST({_num(a[1])} AS BIGINT)' if len(a) > 1 else '1'
    return _Expr(f'right({_text(a[0])}, {n})', 'text')


@_register(('METİN', 'TEXT'), 1, 1)
def _astext(a):
    return _Expr(_text(a[0]), 'text')


@_register(('SAYIYAÇEVİR', 'DEĞER', 'VALUE'), 1, 1)
def _value(a):
    return _Expr(f"TRY_CAST(replace({_text(a[0])}, ',', '.') AS DOUBLE)", 'number')


@_register(('TARİHSAAT', 'DATETIME'), 1, 1)
def _datetime(a):
    return _Expr(_time(a[0]), 'time')


@_register(('TARİH', 'DATE'), 1, 1)
def _date(a):
    return _Expr(f'CAST({_time(a[0])} AS DATE)', 'date')


def _part(names, part):
    @_register(names, 1, 1)
    def fn(a, part=part):
        return _Expr(f'{part}({_time(a[0])})', 'number')
    return fn


_part(('SAAT', 'HOUR'), 'hour')
_part(('DAKİKA', 'MINUTE'), 'minute')
_part(('GÜN', 'DAY'), 'day')
_part(('AY', 'MONTH'), 'month')
_part(('YIL', 'YEAR'), 'year')
_part(('HAFTANINGÜNÜ', 'WEEKDAY'), 'isodow')   # Pazartesi = 1 … Pazar = 7


def _group(names, aggregate):
    @_register(names, 1, None)
    def fn(a, aggregate=aggregate):
        value = a[0].sql if aggregate == 'count' else _num(a[0])
        return _Expr(f'{aggregate}({value}) {_window(a, 1)}', 'number', window=True)
    return fn


_group(('GRUPTOPLAM', 'GROUPSUM'), 'sum')
_group(('GRUPORTALAMA', 'GROUPAVG'), 'avg')
_group(('GRUPMİN', 'GROUPMIN'), 'min')
_group(('GRUPMAK', 'GROUPMAX'), 'max')
_group(('GRUPSAY', 'GROUPCOUNT'), 'count')
_group(('GRUPMEDYAN', 'GROUPMEDIAN'), 'median')
_group(('GRUPSTD', 'GROUPSTDEV'), 'stddev_samp')


@_register(('ZSKOR', 'ZSCORE'), 1, None)
def _zscore(a):
    x, w = _num(a[0]), _window(a, 1)
    return _Expr(f'(({x} - avg({x}) {w}) / NULLIF(stddev_samp({x}) {w}, 0))', 'number',
                 window=True)


def _shift(names, func):
    @_register(names, 2, None)
    def fn(a, func=func):
        parts = ', '.join(x.sql for x in a[2:])
        partition = f'PARTITION BY {parts} ' if parts else ''
        return _Expr(f'{func}({a[0].sql}) OVER ({partition}ORDER BY {a[1].sql})', a[0].type,
                     window=True)
    return fn


_shift(('ÖNCEKİ', 'PREVIOUS'), 'lag')
_shift(('SONRAKİ', 'NEXT'), 'lead')


# ------------------------------------------------------------------ parser

class _Parser:
    def __init__(self, text: str, columns: Sequence[ColumnInfo]) -> None:
        self.tokens = _tokenize(text)
        self.i = 0
        self.columns = {c.name: c for c in columns}
        self.folded: dict[str, list[str]] = {}
        for name in self.columns:
            self.folded.setdefault(name.casefold(), []).append(name)
        self.used: dict[str, None] = {}

    @property
    def tok(self) -> _Tok:
        return self.tokens[self.i]

    def take(self) -> _Tok:
        tok = self.tokens[self.i]
        self.i += 1
        return tok

    def is_op(self, *values: str) -> bool:
        return self.tok.kind == 'op' and self.tok.value in values

    def unexpected(self) -> FormulaError:
        tok = self.tok
        if tok.kind == 'end':
            return FormulaError('Formül beklenmeyen şekilde bitti; bir değer veya sütun eksik')
        return FormulaError(f'Burada beklenmeyen "{tok.value}" (konum {tok.pos + 1})')

    def parse(self) -> _Expr:
        if self.tok.kind == 'end':
            raise FormulaError('Formül boş')
        expr = self.comparison()
        if self.tok.kind != 'end':
            raise self.unexpected()
        return expr

    def comparison(self) -> _Expr:
        left = self.concat()
        while self.is_op('=', '<>', '<', '<=', '>', '>='):
            op = self.take().value
            right = self.concat()
            left = self._compare(left, op, right)
        return left

    def _compare(self, a: _Expr, op: str, b: _Expr) -> _Expr:
        if a.type == 'text' and b.type == 'text':
            sql = f'({_fold(a.sql)} {op} {_fold(b.sql)})'
        elif {a.type, b.type} & {'time', 'date'}:
            sql = f'({_time(a)} {op} {_time(b)})'
        elif a.type == 'boolean' and b.type == 'boolean':
            sql = f'({a.sql} {op} {b.sql})'
        else:
            sql = f'({_num(a)} {op} {_num(b)})'
        return _Expr(sql, 'boolean', a.window or b.window)

    def concat(self) -> _Expr:
        left = self.additive()
        while self.is_op('&'):
            self.take()
            right = self.additive()
            left = _Expr(f'concat({_text(left)}, {_text(right)})', 'text',
                         left.window or right.window)
        return left

    def additive(self) -> _Expr:
        left = self.term()
        while self.is_op('+', '-'):
            op = self.take().value
            right = self.term()
            left = _Expr(f'({_num(left)} {op} {_num(right)})', 'number',
                         left.window or right.window)
        return left

    def term(self) -> _Expr:
        left = self.power()
        while self.is_op('*', '/'):
            op = self.take().value
            right = self.power()
            sql = (f'({_num(left)} * {_num(right)})' if op == '*'
                   else f'({_num(left)} / NULLIF({_num(right)}, 0))')
            left = _Expr(sql, 'number', left.window or right.window)
        return left

    def power(self) -> _Expr:
        base = self.unary()
        if self.is_op('^'):
            self.take()
            exponent = self.power()
            return _Expr(f'power({_num(base)}, {_num(exponent)})', 'number',
                         base.window or exponent.window)
        return base

    def unary(self) -> _Expr:
        if self.is_op('-', '+'):
            op = self.take().value
            value = self.unary()
            return value if op == '+' else _Expr(f'(-{_num(value)})', 'number', value.window)
        return self.primary()

    def primary(self) -> _Expr:
        tok = self.tok
        if tok.kind == 'number':
            self.take()
            text = tok.value.replace(',', '.')
            if re.fullmatch(r'\d+', text):
                return _Expr(text, 'number')
            return _Expr(f'CAST({text} AS DOUBLE)', 'number')
        if tok.kind == 'string':
            self.take()
            return _Expr(_literal(tok.value), 'text')
        if tok.kind == 'column':
            self.take()
            return self._column(tok)
        if tok.kind == 'name':
            self.take()
            return self._call(tok)
        if self.is_op('('):
            self.take()
            inner = self.comparison()
            if not self.is_op(')'):
                raise FormulaError(f'Kapanmamış parantez "(" (konum {tok.pos + 1})')
            self.take()
            return _Expr(f'({inner.sql})', inner.type, inner.window)
        raise self.unexpected()

    def _column(self, tok: _Tok) -> _Expr:
        name = tok.value
        if name not in self.columns:
            matches = self.folded.get(name.casefold(), [])
            if len(matches) != 1:
                raise FormulaError(f'Bilinmeyen sütun: [{name}] (konum {tok.pos + 1})')
            name = matches[0]
        self.used[name] = None
        kind = column_kind(self.columns[name].data_type)
        sql = quote_identifier(name)
        if kind == 'timestamptz':
            return _Expr(f"timezone('{TIMEZONE}', {sql})", 'time')
        return _Expr(sql, kind)

    def _call(self, tok: _Tok) -> _Expr:
        key = _key(tok.value)
        has_parens = self.is_op('(')
        if not has_parens:
            if key in ('DOGRU', 'TRUE', 'YANLIS', 'FALSE'):
                return _FN[key][2]([])
            raise FormulaError(f'Bilinmeyen ad: {tok.value} (konum {tok.pos + 1}). '
                               'Sütun adları köşeli parantezle yazılır: [Ad]')
        if key not in _FN:
            raise FormulaError(f'Bilinmeyen işlev: {tok.value} (konum {tok.pos + 1})')
        low, high, handler = _FN[key]
        self.take()                              # (
        args: list[_Expr] = []
        if not self.is_op(')'):
            while True:
                args.append(self.comparison())
                if self.is_op(';'):
                    self.take()
                    continue
                if self.is_op(','):
                    raise FormulaError("İşlev bağımsız değişkenlerini ';' ile ayırın "
                                       f'(Türkçe Excel gibi) (konum {self.tok.pos + 1})')
                break
        if not self.is_op(')'):
            if self.tok.kind == 'end':
                raise FormulaError(f'{tok.value}( için kapanmamış parantez')
            raise self.unexpected()
        self.take()                              # )
        if len(args) < low:
            raise FormulaError(f'{tok.value} en az {low} bağımsız değişken ister ({len(args)} verildi)')
        if high is not None and len(args) > high:
            raise FormulaError(f'{tok.value} en fazla {high} bağımsız değişken alır ({len(args)} verildi)')
        result = handler(args)
        result.window = result.window or any(a.window for a in args)
        return result


def local_time_sql(sql: str, data_type: str) -> str:
    """Istanbul local TIMESTAMP for a column/expression of the given DuckDB type."""
    kind = column_kind(data_type)
    if kind == 'timestamptz':
        return f"timezone('{TIMEZONE}', {sql})"
    return _time(_Expr(sql, kind))


def folded_text_sql(sql: str) -> str:
    """Trimmed, case- and İ/I-insensitive text (for joining keys)."""
    return f"replace(upper(trim(CAST({sql} AS VARCHAR))), 'İ', 'I')"


def compile_formula(text: str, columns: Sequence[ColumnInfo]) -> Compiled:
    parser = _Parser(text, columns)
    expr = parser.parse()
    return Compiled(expr.sql, expr.type, expr.window, tuple(parser.used))


def function_names() -> list[str]:
    """Turkish display names for the formula help list."""
    return sorted({
        'EĞER', 'VE', 'YADA', 'DEĞİL', 'EBOŞSA', 'ESAYIYSA', 'EĞERHATA', 'MUTLAK', 'TAMSAYI',
        'KAREKÖK', 'LN', 'LOG10', 'İŞARET', 'YUVARLA', 'KUVVET', 'BÖL', 'MOD', 'MAK', 'MİN',
        'UZUNLUK', 'BİRLEŞTİR', 'İÇERİR', 'BÜYÜKHARF', 'KÜÇÜKHARF', 'KIRP', 'PARÇAAL', 'SOLDAN',
        'SAĞDAN', 'METİN', 'SAYIYAÇEVİR', 'TARİHSAAT', 'TARİH', 'SAAT', 'DAKİKA', 'GÜN', 'AY',
        'YIL', 'HAFTANINGÜNÜ', 'GRUPTOPLAM', 'GRUPORTALAMA', 'GRUPMİN', 'GRUPMAK', 'GRUPSAY',
        'GRUPMEDYAN', 'GRUPSTD', 'ZSKOR', 'ÖNCEKİ', 'SONRAKİ',
    })


FUNCTION_HELP: dict[str, str] = {
    'EĞER': 'EĞER(koşul; doğruysa; yanlışsa)',
    'VE': 'VE(koşul1; koşul2; …)', 'YADA': 'YADA(koşul1; koşul2; …)', 'DEĞİL': 'DEĞİL(koşul)',
    'EBOŞSA': 'EBOŞSA(değer) → boş mu', 'ESAYIYSA': 'ESAYIYSA(değer) → sayıya çevrilebilir mi',
    'EĞERHATA': 'EĞERHATA(değer; boşsa) → değer boşsa ikinciyi verir',
    'MUTLAK': 'MUTLAK(sayı)', 'TAMSAYI': 'TAMSAYI(sayı) → aşağı yuvarlar',
    'KAREKÖK': 'KAREKÖK(sayı)', 'LN': 'LN(sayı)', 'LOG10': 'LOG10(sayı)', 'İŞARET': 'İŞARET(sayı)',
    'YUVARLA': 'YUVARLA(sayı; basamak)', 'KUVVET': 'KUVVET(sayı; üs)',
    'BÖL': 'BÖL(pay; payda) → payda 0 ise boş', 'MOD': 'MOD(sayı; bölen)',
    'MAK': 'MAK(a; b; …) → satırdaki en büyük', 'MİN': 'MİN(a; b; …) → satırdaki en küçük',
    'UZUNLUK': 'UZUNLUK(metin)', 'BİRLEŞTİR': 'BİRLEŞTİR(a; b; …)',
    'İÇERİR': 'İÇERİR(metin; aranan) → büyük/küçük harf duyarsız',
    'BÜYÜKHARF': 'BÜYÜKHARF(metin)', 'KÜÇÜKHARF': 'KÜÇÜKHARF(metin)', 'KIRP': 'KIRP(metin)',
    'PARÇAAL': 'PARÇAAL(metin; başlangıç; uzunluk)', 'SOLDAN': 'SOLDAN(metin; adet)',
    'SAĞDAN': 'SAĞDAN(metin; adet)', 'METİN': 'METİN(değer)',
    'SAYIYAÇEVİR': 'SAYIYAÇEVİR(metin) → "12,5" → 12,5',
    'TARİHSAAT': 'TARİHSAAT(zaman) → İstanbul saati', 'TARİH': 'TARİH(zaman) → gün (İstanbul)',
    'SAAT': 'SAAT(zaman) → 0–23 (İstanbul)', 'DAKİKA': 'DAKİKA(zaman)', 'GÜN': 'GÜN(zaman)',
    'AY': 'AY(zaman)', 'YIL': 'YIL(zaman)', 'HAFTANINGÜNÜ': 'HAFTANINGÜNÜ(zaman) → Pazartesi=1',
    'GRUPTOPLAM': 'GRUPTOPLAM(değer; grup1; …) → satırın grubundaki toplam',
    'GRUPORTALAMA': 'GRUPORTALAMA(değer; grup1; …)', 'GRUPMİN': 'GRUPMİN(değer; grup1; …)',
    'GRUPMAK': 'GRUPMAK(değer; grup1; …)', 'GRUPSAY': 'GRUPSAY(değer; grup1; …)',
    'GRUPMEDYAN': 'GRUPMEDYAN(değer; grup1; …)', 'GRUPSTD': 'GRUPSTD(değer; grup1; …)',
    'ZSKOR': 'ZSKOR(değer; grup1; …) → grubun ortalamasından kaç std. sapma uzak',
    'ÖNCEKİ': 'ÖNCEKİ(değer; sıralama; grup1; …) → bir önceki satırın değeri',
    'SONRAKİ': 'SONRAKİ(değer; sıralama; grup1; …) → bir sonraki satırın değeri',
}
