"""Personal column views for data tables (v0.1.41, Paket D1).

A view is a user's *presentation* of a table: column order and hidden
columns. It never changes data, filters or sorting values. Views live in the
user's local cache (not the shared root) and are keyed by a screen scope such
as ``MonthlySummaryPage:production``.

Robustness rules:
* unknown names in a stored view are ignored (schema changed);
* columns the view has never seen are appended *visible*, so new data is
  never hidden silently;
* a view that would hide everything shows all columns instead;
* an unreadable store falls back to defaults and is rewritten on next save.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import threading
from typing import Any, Iterable

from lum_app.atomic import atomic_write_json

SCHEMA_VERSION = 1
FILE_NAME = 'column_views.json'


@dataclass(frozen=True)
class ColumnView:
    order: tuple[str, ...] = ()
    hidden: frozenset[str] = field(default_factory=frozenset)

    def to_json(self) -> dict[str, Any]:
        return {'order': list(self.order), 'hidden': sorted(self.hidden)}

    @classmethod
    def from_json(cls, value: object) -> 'ColumnView':
        if not isinstance(value, dict):
            return cls()
        order = value.get('order') or []
        hidden = value.get('hidden') or []
        if not isinstance(order, list) or not isinstance(hidden, list):
            return cls()
        return cls(tuple(str(name) for name in order), frozenset(str(name) for name in hidden))

    def is_default(self) -> bool:
        return not self.order and not self.hidden


def apply_view(view: ColumnView, available: Iterable[str]) -> tuple[str, ...]:
    """Visible column names in display order."""
    names = tuple(available)
    present = set(names)
    ordered = [name for name in dict.fromkeys(view.order) if name in present]
    seen = set(ordered)
    ordered += [name for name in names if name not in seen]
    visible = tuple(name for name in ordered if name not in view.hidden)
    return visible or names


def full_order(view: ColumnView, available: Iterable[str]) -> tuple[str, ...]:
    """All available names in the view's order (hidden ones included)."""
    names = tuple(available)
    present = set(names)
    ordered = [name for name in dict.fromkeys(view.order) if name in present]
    seen = set(ordered)
    return tuple(ordered + [name for name in names if name not in seen])


class ColumnViewStore:
    """Versioned JSON store in the local cache; thread-safe within a process."""

    _lock = threading.Lock()

    def __init__(self, cache_dir: Path) -> None:
        self.path = Path(cache_dir) / FILE_NAME

    def _read(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {'schema_version': SCHEMA_VERSION, 'scopes': {}}
        if not isinstance(data, dict) or not isinstance(data.get('scopes'), dict):
            return {'schema_version': SCHEMA_VERSION, 'scopes': {}}
        return data

    def _write(self, data: dict[str, Any]) -> None:
        data['schema_version'] = SCHEMA_VERSION
        self.path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(self.path, data)

    def _scope(self, data: dict[str, Any], scope: str) -> dict[str, Any]:
        entry = data['scopes'].get(scope)
        if not isinstance(entry, dict):
            entry = data['scopes'][scope] = {}
        if not isinstance(entry.get('named'), dict):
            entry['named'] = {}
        return entry

    def last(self, scope: str) -> ColumnView:
        with self._lock:
            entry = self._read()['scopes'].get(scope)
        return ColumnView.from_json(entry.get('last')) if isinstance(entry, dict) else ColumnView()

    def save_last(self, scope: str, view: ColumnView) -> None:
        with self._lock:
            data = self._read()
            self._scope(data, scope)['last'] = view.to_json()
            self._write(data)

    def named(self, scope: str) -> dict[str, ColumnView]:
        with self._lock:
            entry = self._read()['scopes'].get(scope)
        named = entry.get('named') if isinstance(entry, dict) else None
        if not isinstance(named, dict):
            return {}
        return {str(name): ColumnView.from_json(value) for name, value in sorted(named.items())}

    def save_named(self, scope: str, name: str, view: ColumnView) -> None:
        name = name.strip()
        if not name:
            raise ValueError('Görünüm adı boş olamaz')
        with self._lock:
            data = self._read()
            self._scope(data, scope)['named'][name] = view.to_json()
            self._write(data)

    def delete_named(self, scope: str, name: str) -> None:
        with self._lock:
            data = self._read()
            self._scope(data, scope)['named'].pop(name, None)
            self._write(data)
