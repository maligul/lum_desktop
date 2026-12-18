"""Shared registry of common fields (conformed dimensions), v0.1.46.

A common field says "these columns in different tables mean the same thing"
and how their values are made comparable (a key rule from analysis.joins).
A field may have several parts (composite key), e.g. facility_group =
VKN + Grup No. Columns are bound to a field in the column dictionary
(``bindings``); this file only holds the registry. Stored next to the
dictionary with the same revision / guard / history discipline.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import datetime, timezone
import getpass
import re
from typing import Any

from lum_app.atomic import atomic_write_json, read_json
from lum_app.errors import LumError
from lum_app.lock_guard import guard_file
from lum_app.paths import RootLayout
from lum_app.storage.column_dictionary import BINDING_RULES, MAX_BINDING_PART


class CommonFieldError(LumError):
    """Invalid common field or registry file."""


class CommonFieldConflict(CommonFieldError):
    """Registry changed since it was read."""


_KEY = re.compile(r'[a-z][a-z0-9_]*')


@dataclass(frozen=True)
class FieldPart:
    name: str
    rule: str


@dataclass(frozen=True)
class CommonField:
    key: str
    name: str
    parts: tuple[FieldPart, ...]
    description: str = ''

    @property
    def composite(self) -> bool:
        return len(self.parts) > 1


def _single(key: str, name: str, rule: str, description: str = '') -> CommonField:
    return CommonField(key, name, (FieldPart(name, rule),), description)


# docs/lum-veri-bilgisi.md §3
DEFAULT_FIELDS: tuple[CommonField, ...] = (
    _single('meter_id', 'Sayaç', 'meter_id', 'ETSO kodu; Ekran 4/usulsüzlükte EIC\'den türetilir'),
    _single('eic', 'EIC', 'text'),
    _single('detail_id', 'Detay kaydı', 'text_id', 'Ekran 1 id ↔ Ekran 4 _lum_parent_detail_id'),
    _single('vkn', 'VKN', 'vkn'),
    CommonField('facility_group', 'Tesis grubu', (FieldPart('VKN', 'vkn'), FieldPart('Grup No', 'text_id')),
                'VKN + Grup No; dönem içinde bir sayaç tek gruptadır'),
    _single('reading_company', 'Sayaç okuyan kurum', 'text_id'),
    _single('retail_company', 'Perakende şirket', 'text_id', 'Ay içinde değişebilir (Ekran 2)'),
    _single('facility_type', 'Üretim tesis tipi', 'text', 'Yönetmelik 5/1 bendi'),
    _single('source_type', 'Kaynak türü', 'text'),
    _single('period_month', 'Dönem', 'month'),
    _single('hour', 'Saat', 'hour'),
)


def _to_record(field: CommonField) -> dict[str, Any]:
    return {'name': field.name, 'description': field.description,
            'parts': [{'name': p.name, 'rule': p.rule} for p in field.parts]}


def _from_record(key: str, record: dict[str, Any]) -> CommonField:
    return CommonField(key, str(record['name']),
                       tuple(FieldPart(str(p['name']), str(p['rule'])) for p in record['parts']),
                       str(record.get('description', '')))


def validate_field(field: CommonField) -> CommonField:
    if not isinstance(field.key, str) or _KEY.fullmatch(field.key) is None:
        raise CommonFieldError('Ortak alan anahtarı küçük harf, rakam ve _ olmalı (ör. meter_id)')
    if not isinstance(field.name, str) or not field.name.strip() or len(field.name) > 120:
        raise CommonFieldError('Ortak alan adı gerekli (en fazla 120 karakter)')
    if not 1 <= len(field.parts) <= MAX_BINDING_PART + 1:
        raise CommonFieldError(f'Ortak alan 1–{MAX_BINDING_PART + 1} parçadan oluşmalı')
    for part in field.parts:
        if not part.name.strip() or part.rule not in BINDING_RULES - {''}:
            raise CommonFieldError(f'Geçersiz parça: {part.name!r} / {part.rule!r}')
    if len(field.description) > 500:
        raise CommonFieldError('Açıklama en fazla 500 karakter')
    return CommonField(field.key, field.name.strip(),
                       tuple(FieldPart(p.name.strip(), p.rule) for p in field.parts),
                       field.description.strip())


# v0.1.48 meter card: tables whose per-period meter properties (reading company,
# retail company, facility group …) other tables may borrow, in priority order.
DEFAULT_METER_CARDS = (('monthly_summary', 'consumption'), ('monthly_summary', 'production'))


def _defaults_snapshot() -> dict[str, Any]:
    return {'schema_version': 1, 'revision': 0,
            'fields': {f.key: _to_record(f) for f in DEFAULT_FIELDS}, 'history': []}


class CommonFieldStore:
    def __init__(self, layout: RootLayout) -> None:
        self.layout = layout
        self.path = layout.root / 'metadata' / 'common_fields.json'
        self.guard_path = layout.locks / 'common_fields.guard'

    def read(self) -> dict[str, Any]:
        """Registry snapshot; built-in defaults (revision 0) when no file exists."""
        if not self.path.exists():
            return _defaults_snapshot()
        try:
            snapshot = read_json(self.path)
        except (OSError, ValueError, TypeError) as exc:
            raise CommonFieldError(f'Ortak alan dosyası okunamadı: {self.path}') from exc
        if (snapshot.get('schema_version') != 1 or type(snapshot.get('revision')) is not int
                or not isinstance(snapshot.get('fields'), dict)
                or not isinstance(snapshot.get('history'), list)
                or len(snapshot['history']) != snapshot['revision']):
            raise CommonFieldError('Ortak alan dosyasının yapısı geçersiz')
        cards = snapshot.get('meter_cards')
        if cards is not None and (not isinstance(cards, list) or not all(
                isinstance(c, list) and len(c) == 2 and all(isinstance(x, str) for x in c)
                for c in cards)):
            raise CommonFieldError('Ortak alan dosyasında sayaç kartı listesi bozuk')
        try:
            for key, record in snapshot['fields'].items():
                validate_field(_from_record(key, record))
        except (KeyError, TypeError) as exc:
            raise CommonFieldError('Ortak alan kaydı bozuk') from exc
        return snapshot

    @staticmethod
    def fields(snapshot: dict[str, Any]) -> dict[str, CommonField]:
        return {key: _from_record(key, record) for key, record in snapshot['fields'].items()}

    def _change(self, key: str, new: dict[str, Any] | None, *, expected_revision: int,
                actor: str | None) -> dict[str, Any]:
        with guard_file(self.guard_path, timeout_seconds=15.0):
            snapshot = self.read()
            if type(expected_revision) is not int or snapshot['revision'] != expected_revision:
                raise CommonFieldConflict(
                    f"Ortak alanlar değişti (şu an {snapshot['revision']}, beklenen "
                    f"{expected_revision}); yenileyip tekrar deneyin")
            before = copy.deepcopy(snapshot['fields'].get(key))
            if new is None and before is None:
                raise CommonFieldError(f'Ortak alan yok: {key}')
            if new is None:
                snapshot['fields'].pop(key)
            else:
                snapshot['fields'][key] = new
            revision = snapshot['revision'] + 1
            user = actor if actor is not None else getpass.getuser()
            snapshot['revision'] = revision
            snapshot['history'].append({
                'revision': revision, 'timestamp': datetime.now(timezone.utc).isoformat(),
                'actor': user or 'unknown', 'action': 'upsert' if new is not None else 'delete',
                'key': key, 'before': before, 'after': copy.deepcopy(new),
            })
            self.path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_json(self.path, snapshot)
            return snapshot

    def upsert(self, field: CommonField, *, expected_revision: int,
               actor: str | None = None) -> dict[str, Any]:
        field = validate_field(field)
        return self._change(field.key, _to_record(field), expected_revision=expected_revision,
                            actor=actor)

    def delete(self, key: str, *, expected_revision: int,
               actor: str | None = None) -> dict[str, Any]:
        return self._change(key, None, expected_revision=expected_revision, actor=actor)

    @staticmethod
    def meter_cards(snapshot: dict[str, Any]) -> list[tuple[str, str]]:
        cards = snapshot.get('meter_cards')
        if cards is None:
            return list(DEFAULT_METER_CARDS)
        return [(str(g), str(d)) for g, d in cards]

    def set_meter_cards(self, tables, *, expected_revision: int,
                        actor: str | None = None) -> dict[str, Any]:
        new = [[str(g), str(d)] for g, d in tables]
        with guard_file(self.guard_path, timeout_seconds=15.0):
            snapshot = self.read()
            if type(expected_revision) is not int or snapshot['revision'] != expected_revision:
                raise CommonFieldConflict(
                    f"Ortak alanlar değişti (şu an {snapshot['revision']}, beklenen "
                    f"{expected_revision}); yenileyip tekrar deneyin")
            before = [list(c) for c in self.meter_cards(snapshot)]
            snapshot['meter_cards'] = new
            revision = snapshot['revision'] + 1
            snapshot['revision'] = revision
            snapshot['history'].append({
                'revision': revision, 'timestamp': datetime.now(timezone.utc).isoformat(),
                'actor': (actor if actor is not None else getpass.getuser()) or 'unknown',
                'action': 'meter_cards', 'key': '', 'before': before, 'after': new,
            })
            self.path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_json(self.path, snapshot)
            return snapshot
