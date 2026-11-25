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


def _properties(properties: Mapping[str, Any]) -> dict[str, str]:
    if not isinstance(properties, Mapping) or set(properties) - set(PROPERTIES):
        raise ColumnDictionaryError('Unknown column property')
    result = {}
    for name in PROPERTIES:
        raw = properties.get(name, '')
        if not isinstance(raw, str) or len(raw) > (200 if name == 'display_name' else 120):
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
