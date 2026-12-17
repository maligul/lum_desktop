"""Revisioned, shared column metadata. Never mutates Parquet or SQL columns.

All edit operations hold the same stable OS guard across machines while
checking the revision, writing the new snapshot, and appending audit history.
"""
from __future__ import annotations

import copy
import getpass
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from lum_app.atomic import atomic_write_json, read_json
from lum_app.errors import LumError
from lum_app.lock_guard import guard_file
from lum_app.paths import RootLayout


class ColumnDictionaryError(LumError):
    """Invalid dictionary, unsupported metadata or invalid edit."""


class ColumnDictionaryConflict(ColumnDictionaryError):
    """Dictionary revision or selected audit action no longer matches."""


PROPERTIES = (
    'display_name', 'canonical_field', 'data_type', 'semantic_type',
    'unit', 'default_aggregation',
)
SEMANTIC_TYPES = frozenset({
    '', 'period', 'date', 'datetime', 'meter_id', 'measure',
    'power', 'price', 'ratio', 'text', 'number',
})
AGGREGATIONS = frozenset({
    '', 'none', 'sum', 'avg', 'min', 'max',
    'count', 'distinct_count', 'first', 'last',
})
# v0.1.46 data model. Extra keys stay readable by v0.1.45 (its read() only
# checks display_name), so the file keeps schema_version 1.
ROLES = ('', 'dimension', 'measure', 'time', 'text', 'technical')
TEXT_PROPERTIES = ('role', 'description', 'label_for')
ALL_PROPERTIES = PROPERTIES + TEXT_PROPERTIES + ('bindings',)
# Must equal lum_app.analysis.spec.KEY_RULES keys plus '' (= common field rule);
# kept here to avoid importing the analysis package from storage.
BINDING_RULES = frozenset({
    '', 'raw', 'number', 'text', 'hour', 'day', 'month',
    'meter_id', 'vkn', 'text_id', 'eic_to_meter_id', 'eic',
})
MAX_BINDING_PART = 4
_FIELD_KEY = re.compile(r'[a-z][a-z0-9_]*')


def _empty() -> dict[str, Any]:
    return {'schema_version': 1, 'revision': 0, 'entries': {}, 'history': []}


def _identity(group: str, dataset: str, column: str) -> tuple[str, str, str]:
    for name, item in (('group', group), ('dataset', dataset)):
        if not isinstance(item, str) or re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,99}', item) is None:
            raise ColumnDictionaryError(f'Invalid {name}: {item!r}')
    if not isinstance(column, str) or not column.strip() or len(column) > 255:
        raise ColumnDictionaryError('Physical column name is required (max 255 chars)')
    if '..' in column or '\\' in column or any(ord(ch) < 32 for ch in column):
        raise ColumnDictionaryError('Physical column name contains unsafe characters')
    return group, dataset, column


def _bindings(raw: Any) -> list[dict[str, Any]]:
    if raw in (None, ''):
        return []
    if not isinstance(raw, list) or len(raw) > 8:
        raise ColumnDictionaryError('Bindings must be a list (max 8)')
    result, seen = [], set()
    for item in raw:
        if not isinstance(item, Mapping) or set(item) - {'field', 'part', 'rule'}:
            raise ColumnDictionaryError('Invalid binding')
        field = item.get('field')
        part = item.get('part', 0)
        rule = item.get('rule', '') or ''
        if not isinstance(field, str) or _FIELD_KEY.fullmatch(field) is None:
            raise ColumnDictionaryError('Binding field must be lowercase snake_case')
        if type(part) is not int or not 0 <= part <= MAX_BINDING_PART:
            raise ColumnDictionaryError('Binding part must be 0-4')
        if rule not in BINDING_RULES:
            raise ColumnDictionaryError(f'Unsupported binding rule: {rule}')
        if (field, part) in seen:
            raise ColumnDictionaryError('Duplicate binding')
        seen.add((field, part))
        result.append({'field': field, 'part': part, 'rule': rule})
    return result


def _properties(properties: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(properties, Mapping) or set(properties) - set(ALL_PROPERTIES):
        raise ColumnDictionaryError('Unknown column property')
    result: dict[str, Any] = {}
    for name in PROPERTIES + TEXT_PROPERTIES:
        raw = properties.get(name, '')
        limit = 200 if name == 'display_name' else 500 if name == 'description' else 120
        if not isinstance(raw, str) or len(raw) > limit:
            raise ColumnDictionaryError(f'Invalid {name}')
        result[name] = raw.strip()
    if not result['display_name']:
        raise ColumnDictionaryError('Display name is required; delete the override to reset')
    canonical = result['canonical_field']
    if canonical and re.fullmatch(r'[a-z][a-z0-9_]*', canonical) is None:
        raise ColumnDictionaryError('Canonical field must be lowercase snake_case')
    if result['semantic_type'] not in SEMANTIC_TYPES:
        raise ColumnDictionaryError('Unsupported semantic type')
    if result['default_aggregation'] not in AGGREGATIONS:
        raise ColumnDictionaryError('Unsupported aggregation')
    if result['role'] not in ROLES:
        raise ColumnDictionaryError('Unsupported role')
    if result['label_for'] and _FIELD_KEY.fullmatch(result['label_for']) is None:
        raise ColumnDictionaryError('label_for must be a common field key')
    result['bindings'] = _bindings(properties.get('bindings'))
    if not result['canonical_field'] and result['bindings']:
        # Screen 3 still reads canonical_field (meter_id / period_month).
        result['canonical_field'] = result['bindings'][0]['field']
    return result


def _entry(snapshot: dict, group: str, dataset: str, column: str) -> dict | None:
    return snapshot['entries'].get(group, {}).get(dataset, {}).get(column)


def _set_entry(snapshot: dict, group: str, dataset: str, column: str, value: dict | None) -> None:
    if value is not None:
        snapshot['entries'].setdefault(group, {}).setdefault(dataset, {})[column] = value
    else:
        group_data = snapshot['entries'].get(group, {})
        dataset_data = group_data.get(dataset, {})
        dataset_data.pop(column, None)
        if not dataset_data:
            group_data.pop(dataset, None)
        if not group_data:
            snapshot['entries'].pop(group, None)


class ColumnDictionaryStore:
    def __init__(self, layout: RootLayout) -> None:
        self.layout = layout
        self.path = layout.root / 'metadata' / 'column_dictionary.json'
        self.guard_path = layout.locks / 'column_dictionary.guard'

    def read(self) -> dict[str, Any]:
        if self.path.is_symlink() or self.path.parent.is_symlink():
            raise ColumnDictionaryError('Dictionary path must not be a symbolic link')
        if not self.path.exists():
            return _empty()
        try:
            snapshot = read_json(self.path)
        except (OSError, ValueError, TypeError) as exc:
            raise ColumnDictionaryError(f'Cannot read shared dictionary: {self.path}') from exc
        if (snapshot.get('schema_version') != 1
                or type(snapshot.get('revision')) is not int
                or snapshot['revision'] < 0
                or not isinstance(snapshot.get('entries'), dict)
                or not isinstance(snapshot.get('history'), list)
                or len(snapshot['history']) != snapshot['revision']):
            raise ColumnDictionaryError('Shared dictionary schema or history is invalid')
        for group, datasets in snapshot['entries'].items():
            if not isinstance(group, str) or not isinstance(datasets, dict):
                raise ColumnDictionaryError('Invalid dictionary group')
            for dataset, columns in datasets.items():
                if not isinstance(dataset, str) or not isinstance(columns, dict):
                    raise ColumnDictionaryError('Invalid dictionary dataset')
                for name, entry in columns.items():
                    if not isinstance(name, str) or not isinstance(entry, dict):
                        raise ColumnDictionaryError('Invalid dictionary column record')
                    if not isinstance(entry.get('display_name'), str):
                        raise ColumnDictionaryError('Invalid dictionary column label')
        for index, change in enumerate(snapshot['history'], 1):
            if (not isinstance(change, dict)
                    or change.get('revision') != index
                    or not all(key in change for key in (
                        'group', 'dataset', 'column', 'before', 'after',
                        'actor', 'action', 'timestamp'
                    ))):
                raise ColumnDictionaryError('Invalid dictionary revision history')
        return snapshot

    def _change(self, group: str, dataset: str, column: str, new: dict | None, *,
                expected_revision: int, actor: str | None, action: str,
                target_revision: int | None = None) -> dict:
        with guard_file(self.guard_path, timeout_seconds=15.0):
            snapshot = self.read()
            if type(expected_revision) is not int or snapshot['revision'] != expected_revision:
                raise ColumnDictionaryConflict(
                    f"Dictionary changed: current={snapshot['revision']}, expected={expected_revision}; reload before saving"
                )
            before = copy.deepcopy(_entry(snapshot, group, dataset, column))
            if action == 'delete' and before is None:
                raise ColumnDictionaryError('No override to delete')
            if action == 'undo' and before != new.get('__expected_before__'):
                raise ColumnDictionaryConflict('This field was edited again; refresh history')
            if action == 'undo':
                new = new['__restore__']
            revision = snapshot['revision'] + 1
            timestamp = datetime.now(timezone.utc).isoformat()
            user = actor if actor is not None else getpass.getuser()
            if not isinstance(user, str) or not user.strip():
                user = 'unknown'
            if new is not None:
                new = copy.deepcopy(new)
                new.update({'revision': revision, 'updated_at': timestamp, 'updated_by': user})
            _set_entry(snapshot, group, dataset, column, new)
            snapshot['revision'] = revision
            record = {
                'revision': revision, 'timestamp': timestamp, 'actor': user,
                'action': action, 'group': group, 'dataset': dataset,
                'column': column, 'before': before, 'after': copy.deepcopy(new),
            }
            if target_revision is not None:
                record['target_revision'] = target_revision
            snapshot['history'].append(record)
            atomic_write_json(self.path, snapshot)
            return snapshot

    def upsert(self, group: str, dataset: str, column: str,
               properties: Mapping[str, Any], *, expected_revision: int,
               actor: str | None = None) -> dict:
        group, dataset, column = _identity(group, dataset, column)
        return self._change(group, dataset, column, _properties(properties),
                            expected_revision=expected_revision, actor=actor,
                            action='upsert')

    def upsert_many(self, changes, *, expected_revision: int,
                    actor: str | None = None) -> dict:
        """Write many column changes under ONE guard; all or nothing.

        ``changes``: (group, dataset, column, properties | None); None deletes.
        Every change gets its own revision and history record, so the file
        stays readable by older versions (len(history) == revision).
        """
        prepared = []
        for group, dataset, column, properties in changes:
            identity = _identity(group, dataset, column)
            prepared.append((*identity, None if properties is None else _properties(properties)))
        if not prepared:
            return self.read()
        with guard_file(self.guard_path, timeout_seconds=15.0):
            snapshot = self.read()
            if type(expected_revision) is not int or snapshot['revision'] != expected_revision:
                raise ColumnDictionaryConflict(
                    f"Dictionary changed: current={snapshot['revision']}, expected={expected_revision}; reload before saving"
                )
            user = actor if actor is not None else getpass.getuser()
            if not isinstance(user, str) or not user.strip():
                user = 'unknown'
            timestamp = datetime.now(timezone.utc).isoformat()
            for group, dataset, column, new in prepared:
                before = copy.deepcopy(_entry(snapshot, group, dataset, column))
                if new is None and before is None:
                    continue
                revision = snapshot['revision'] + 1
                if new is not None:
                    new = copy.deepcopy(new)
                    new.update({'revision': revision, 'updated_at': timestamp, 'updated_by': user})
                _set_entry(snapshot, group, dataset, column, new)
                snapshot['revision'] = revision
                snapshot['history'].append({
                    'revision': revision, 'timestamp': timestamp, 'actor': user,
                    'action': 'upsert' if new is not None else 'delete',
                    'group': group, 'dataset': dataset, 'column': column,
                    'before': before, 'after': copy.deepcopy(new),
                })
            if snapshot['revision'] != expected_revision:
                atomic_write_json(self.path, snapshot)
            return snapshot

    def delete(self, group: str, dataset: str, column: str, *,
               expected_revision: int, actor: str | None = None) -> dict:
        group, dataset, column = _identity(group, dataset, column)
        return self._change(group, dataset, column, None,
                            expected_revision=expected_revision, actor=actor,
                            action='delete')

    def undo(self, change_revision: int, *, expected_revision: int,
             actor: str | None = None) -> dict:
        # Compute the intended inverse without holding the lock, then re-check
        # both global revision and the selected field under the same guard.
        snapshot = self.read()
        item = next((item for item in snapshot['history']
                     if item['revision'] == change_revision), None)
        if item is None:
            raise ColumnDictionaryError('Audit revision not found')
        group, dataset, column = _identity(item['group'], item['dataset'], item['column'])
        return self._change(
            group, dataset, column,
            {'__expected_before__': item['after'], '__restore__': item['before']},
            expected_revision=expected_revision, actor=actor, action='undo',
            target_revision=change_revision,
        )
