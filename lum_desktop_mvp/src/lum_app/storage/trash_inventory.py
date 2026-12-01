"""Metadata-only, fail-closed inventory of data privately owned by one run.

No file mutation is performed here. In particular, a manifest is not proof
of file ownership: references are validated against the run directory and
other retained manifests are inspected before a run may be moved.
"""
from __future__ import annotations

import json
import os
import re
import stat
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Any, Callable, Iterator

from lum_app.atomic import read_json
from lum_app.paths import RootLayout, normalize_period

_RUN_ID = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,120}$")
_GROUP = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]{0,90}$")


class TrashSafetyError(ValueError):
    """A run cannot be deleted without stronger ownership guarantees."""


@dataclass(frozen=True)
class RunDeletionInventory:
    run_id: str
    group: str
    period: str
    run_dir: Path
    manifest_path: Path
    file_count: int
    total_bytes: int
    shared_references: tuple[str, ...]
    dependent_run_ids: tuple[str, ...]


def valid_run_id(run_id: str) -> str:
    if not isinstance(run_id, str) or not _RUN_ID.fullmatch(run_id):
        raise TrashSafetyError('Geçersiz teknik Run ID')
    return run_id


def _has_link(path: Path, stop: Path) -> bool:
    while True:
        if path.is_symlink() or (hasattr(path, 'is_junction') and path.is_junction()):
            return True
        if path == stop or path == path.parent:
            return False
        path = path.parent


_LINK_SCAN_WORKERS = 8


def _entry_is_link(entry: os.DirEntry) -> bool:
    # DirEntry answers from the directory listing itself (no extra SMB call).
    if entry.is_symlink():
        return True
    is_junction = getattr(entry, 'is_junction', None)
    return bool(is_junction and is_junction())


class _LinkScanner:
    """Directory-listing based link detection, memoized (v0.1.37 P3).

    Same fail-closed rule as ``_has_link``: no path component from a file up
    to the shared root may be a symlink/junction. Ancestors shared by many
    files are checked once; a run's own tree is listed once (one call per
    directory) and *any* link anywhere in it rejects the run, which is
    stricter than checking only the paths named in its manifest.
    """

    def __init__(self, root: Path) -> None:
        self.root = root
        self._lock = threading.Lock()
        self._ancestor: dict[Path, bool] = {}
        self._tree: dict[Path, bool] = {}

    def has_link(self, path: Path) -> bool:
        """Memoized equivalent of ``_has_link(path, root)``."""
        chain: list[Path] = []
        current = path
        result = False
        while True:
            with self._lock:
                known = self._ancestor.get(current)
            if known is not None:
                result = known
                break
            chain.append(current)
            if current.is_symlink() or (hasattr(current, 'is_junction') and current.is_junction()):
                result = True
                break
            if current == self.root or current == current.parent:
                break
            current = current.parent
        with self._lock:
            # Everything below a link inherits it; everything else is clean.
            for item in chain:
                self._ancestor[item] = result
        return result

    def _walk_has_link(self, top: Path) -> bool:
        pending = [top]
        while pending:
            directory = pending.pop()
            try:
                with os.scandir(directory) as entries:
                    for entry in entries:
                        if _entry_is_link(entry):
                            return True
                        if entry.is_dir(follow_symlinks=False):
                            pending.append(Path(entry.path))
            except FileNotFoundError:
                if directory == top:
                    return False  # e.g. archived run already moved to Trash
                raise
        return False

    def tree_has_link(self, top: Path) -> bool:
        with self._lock:
            known = self._tree.get(top)
        if known is None:
            known = self._walk_has_link(top)
            with self._lock:
                self._tree[top] = known
        return known

    def prefetch_trees(self, tops: set[Path]) -> None:
        todo = [top for top in tops if top not in self._tree]
        if len(todo) <= 1:
            for top in todo:
                self.tree_has_link(top)
            return
        # Listings are network waits: overlap them (GIL released in scandir).
        with ThreadPoolExecutor(max_workers=_LINK_SCAN_WORKERS,
                                thread_name_prefix='LUM-TrashScan') as pool:
            list(pool.map(self.tree_has_link, todo))


def _other_run_uses_link(layout: RootLayout, scanner: _LinkScanner,
                         other_id: str, other: dict[str, Any], paths: list[Path]) -> bool:
    try:
        own_dir = layout.run_data_dir(other['group'], other['period'], other_id)
    except (KeyError, TypeError, ValueError):
        own_dir = None
    for path in paths:
        if own_dir is not None and (path == own_dir or own_dir in path.parents):
            # Components above own_dir: memoized; below it: one tree listing.
            if scanner.has_link(own_dir) or scanner.tree_has_link(own_dir):
                return True
        elif scanner.has_link(path):
            return True
    return False


def _reference_targets(layout: RootLayout, retained: list[tuple[str, dict[str, Any]]]
                       ) -> list[tuple[str, dict[str, Any], list[Path]]]:
    targets = []
    for other_id, other in retained:
        paths = [_normalized_file_path(layout, raw) for raw in _manifest_files(other)]
        targets.append((other_id, other, paths))
    return targets


def _own_dirs(layout: RootLayout, targets) -> set[Path]:
    dirs: set[Path] = set()
    for other_id, other, paths in targets:
        try:
            own = layout.run_data_dir(other['group'], other['period'], other_id)
        except (KeyError, TypeError, ValueError):
            continue
        if any(path == own or own in path.parents for path in paths):
            dirs.add(own)
    return dirs


def _normalized_file_path(layout: RootLayout, raw: object) -> Path:
    if not isinstance(raw, str) or not raw or '\\' in raw:
        raise TrashSafetyError('Manifestte dosya yolu belirsiz veya Windows ayirici iceriyor')
    candidate = Path(raw)
    if candidate.is_absolute() or PureWindowsPath(raw).is_absolute() or '..' in candidate.parts or '.' in candidate.parts:
        raise TrashSafetyError(f'Guvensiz manifest yolu: {raw!r}')
    if PureWindowsPath(raw).drive:
        raise TrashSafetyError(f'Guvensiz Windows manifest yolu: {raw!r}')
    return layout.root / candidate


def _manifest_files(manifest: dict[str, Any]) -> Iterator[str]:
    datasets = manifest.get('datasets', {})
    if not isinstance(datasets, dict):
        raise TrashSafetyError('Manifest datasets alani bozuk')
    for dataset in datasets.values():
        if not isinstance(dataset, dict):
            raise TrashSafetyError('Manifest dataset alani bozuk')
        entries = dataset.get('files', [])
        if not isinstance(entries, list):
            raise TrashSafetyError('Manifest files alani liste olmali')
        for entry in entries:
            raw = entry.get('path') if isinstance(entry, dict) else entry
            if not isinstance(raw, str):
                raise TrashSafetyError('Manifest dosya yolu metin olmali')
            yield raw


def _read_manifest(path: Path, *, expected_run_id: str | None = None,
                   link_checked: bool = False) -> dict[str, Any]:
    try:
        if not link_checked and _has_link(path, path.parent.parent.parent):
            raise TrashSafetyError(f'Sembol baglantili manifest: {path}')
        doc = read_json(path)
        run_id = valid_run_id(doc.get('run_id'))
        if expected_run_id is not None and run_id != expected_run_id:
            raise TrashSafetyError('Manifest Run ID ile dosya adi uyusmuyor')
        group = doc.get('group')
        if not isinstance(group, str) or not _GROUP.fullmatch(group):
            raise TrashSafetyError('Manifest grubu gecersiz')
        normalize_period(doc.get('period', ''))
        if not isinstance(doc.get('status'), str):
            raise TrashSafetyError('Manifest durumu eksik')
        tuple(_manifest_files(doc))
        return doc
    except (OSError, TypeError, ValueError, KeyError, json.JSONDecodeError) as exc:
        if isinstance(exc, TrashSafetyError):
            raise
        raise TrashSafetyError(f'Manifest guvenilir degil: {path}') from exc


def _retained_manifests(layout: RootLayout) -> Iterator[tuple[str, dict[str, Any]]]:
    if not layout.run_manifests.is_dir():
        return
    folder = layout.run_manifests
    # One listing gives every manifest's link flag; the shared ancestors
    # (runs/, manifests/, root) are checked once instead of per file.
    if _has_link(folder, folder.parent.parent):
        raise TrashSafetyError(f'Sembol baglantili manifest klasoru: {folder}')
    paths: list[Path] = []
    with os.scandir(folder) as entries:
        for entry in entries:
            if not entry.name.endswith('.json'):
                continue
            if _entry_is_link(entry):
                raise TrashSafetyError(f'Sembol baglantili manifest: {entry.path}')
            paths.append(Path(entry.path))
    paths.sort()

    def load(path: Path) -> dict[str, Any]:
        return _read_manifest(path, expected_run_id=path.stem, link_checked=True)
    # Reads are network waits (~35 ms each): overlap them, keep order.
    with ThreadPoolExecutor(max_workers=_LINK_SCAN_WORKERS,
                            thread_name_prefix='LUM-TrashRead') as pool:
        docs = list(pool.map(load, paths))
    for path, doc in zip(paths, docs):
        yield path.stem, doc
    if layout.trash.is_dir():
        for directory in layout.trash.iterdir():
            if directory.name in {'_tombstones', 'audit', '_pending_purges'}:
                continue
            if not directory.is_dir() or _has_link(directory, layout.trash):
                raise TrashSafetyError('Cop Kutusu kokunde guvensiz giris')
            journal = directory / 'journal.json'
            if not journal.is_file():
                pending = layout.trash / '_pending_purges' / f'{directory.name}.json'
                if pending.is_file() and not any(directory.iterdir()):
                    continue  # crash between journal handoff and empty-dir removal
                raise TrashSafetyError('Cop Kutusunda kayitsiz klasor var')
            try:
                state = read_json(journal).get('state')
            except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
                raise TrashSafetyError('Cop Kutusunda bozuk jurnal var') from exc
            manifest = directory / 'manifest.json'
            if manifest.exists():
                doc = _read_manifest(manifest)
                yield str(doc['run_id']), doc
            elif state not in {'preparing', 'tombstoned', 'data_moved', 'restored', 'purging'}:
                raise TrashSafetyError('Cop Kutusu manifesti eksik ve durum belirsiz')


def _path_key(path: Path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def _depends_on(value: object, needle: str) -> bool:
    if isinstance(value, str):
        return value == needle
    if isinstance(value, (list, tuple)):
        return any(_depends_on(item, needle) for item in value)
    if isinstance(value, dict):
        return any(_depends_on(item, needle) for item in value.values())
    return False


def build_deletion_inventory(
    layout: RootLayout,
    run_id: str,
    *,
    progress: Callable[[str, int], None] | None = None,
) -> RunDeletionInventory:
    run_id = valid_run_id(run_id)
    manifest_path = layout.run_manifest_path(run_id)
    if not manifest_path.is_file():
        raise TrashSafetyError(f'Cekim bulunamadi: {run_id}')
    manifest = _read_manifest(manifest_path, expected_run_id=run_id)
    group, period = manifest['group'], manifest['period']
    run_dir = layout.run_data_dir(group, period, run_id)
    base = run_dir.resolve(strict=False)
    try:
        if not run_dir.is_dir() or _has_link(run_dir, layout.root):
            raise TrashSafetyError('Cekim veri dizini yok veya baglanti iceriyor')
        file_count, total_bytes = 0, 0
        owned_files: set[str] = set()
        if progress:
            progress('files', 0)
        # scandir caches directory-entry metadata; rglob + repeated _has_link
        # stat-ed every ancestor for every file on a remote SMB share.
        # Each directory is vetted before descending, and links are never followed.
        pending = [run_dir]
        while pending:
            directory = pending.pop()
            with os.scandir(directory) as entries:
                for entry in entries:
                    path = Path(entry.path)
                    if entry.is_symlink() or (hasattr(path, 'is_junction') and path.is_junction()):
                        raise TrashSafetyError(f'Sembol baglantili veri: {path}')
                    metadata = entry.stat(follow_symlinks=False)
                    if stat.S_ISDIR(metadata.st_mode):
                        pending.append(path)
                    elif stat.S_ISREG(metadata.st_mode):
                        owned_files.add(_path_key(path))
                        file_count += 1
                        total_bytes += metadata.st_size
                        if progress and file_count % 128 == 0:
                            progress('files', file_count)
                    else:
                        raise TrashSafetyError(f'Bilinmeyen dosya turu: {path}')
        if progress:
            progress('files', file_count)
        # run_dir and its ancestors are link-free and its whole tree was just
        # listed without links, so a listed regular file *is* its resolved path.
        for raw in _manifest_files(manifest):
            path = _normalized_file_path(layout, raw)
            if run_dir not in path.parents or _path_key(path) not in owned_files:
                raise TrashSafetyError(f'Dosya kendi cekimine ait degil: {raw}')
    except (OSError, ValueError, TypeError) as exc:
        if isinstance(exc, TrashSafetyError):
            raise
        raise TrashSafetyError(f'Dosya sahipligi guvenilir degil: {exc}') from exc

    shared, dependent = set(), set()
    checked = 0
    if progress:
        progress('references', 0)
    all_retained = list(_retained_manifests(layout))
    retained = [(oid, doc) for oid, doc in all_retained if oid != run_id]
    checked = len(all_retained) - len(retained)   # own manifest counts as inspected
    targets = _reference_targets(layout, retained)
    scanner = _LinkScanner(layout.root)
    scanner.prefetch_trees(_own_dirs(layout, targets))
    for other_id, other, paths in targets:
        checked += 1
        if progress and checked % 64 == 0:
            progress('references', checked)
        if _depends_on(other.get('parameters', {}), run_id):
            dependent.add(other_id)
        # Other manifests are untrusted too: a link under their own folder
        # can silently point to our run's files.
        if _other_run_uses_link(layout, scanner, other_id, other, paths):
            raise TrashSafetyError(f'Diger cekim sembolik baglantili dosya kullaniyor: {other_id}')
        # Lexical comparison: archived runs may have moved their data already.
        if any(path == run_dir or run_dir in path.parents for path in paths):
            shared.add(other_id)
    if progress:
        progress('references', checked)
    return RunDeletionInventory(
        run_id, group, period, run_dir, manifest_path,
        file_count, total_bytes, tuple(sorted(shared)), tuple(sorted(dependent)),
    )
