"""Journaled, recoverable movement of entire LUM runs on one shared filesystem.

No production root is ever touched by this module implicitly. Callers pass a
RootLayout explicitly. Both UI and CLI must perform their own confirmation.
"""
from __future__ import annotations

import getpass
import json
import os
import shutil
import socket
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from collections.abc import Callable, Iterator
from typing import Any

from lum_app.atomic import FileLock, atomic_write_json, read_json
from lum_app.errors import DatasetLockedError
from lum_app.lock_guard import guard_file
from lum_app.paths import RootLayout
from lum_app.storage.run_use import _guard, _has_live_under_guard
from lum_app.storage.trash_inventory import (
    TrashSafetyError, _has_link, _manifest_files, _normalized_file_path,
    _read_manifest, _retained_manifests, _depends_on, _LinkScanner,
    _other_run_uses_link, _own_dirs, _reference_targets,
    build_deletion_inventory, valid_run_id,
)

_TERMINAL = {'trashed', 'restored'}
_RECOVER_MOVE = {'preparing', 'tombstoned', 'data_moved', 'manifest_moved'}


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _rename_exclusive(source: Path, target: Path) -> None:
    """Refuse either an absent source or an existing destination."""
    if not source.exists() or _has_link(source, source.parent.parent.parent):
        raise TrashSafetyError(f'Kaynak bulunamiyor veya guvensiz: {source}')
    if target.exists() or target.is_symlink():
        raise TrashSafetyError(f'Hedef daha once olusturulmus: {target}')
    target.parent.mkdir(parents=True, exist_ok=True)
    os.replace(source, target)


class TrashService:
    def __init__(self, layout: RootLayout) -> None:
        self.layout = layout

    def _folder(self, trash_id: str) -> Path:
        valid_run_id(trash_id)
        return self.layout.trash / trash_id

    def _tombstone(self, run_id: str) -> Path:
        return self.layout.trash / '_tombstones' / (valid_run_id(run_id) + '.json')

    def _pending_purge(self, trash_id: str) -> Path:
        return self.layout.trash / '_pending_purges' / (valid_run_id(trash_id) + '.json')

    def _read_pending_purge(self, path: Path) -> dict[str, Any]:
        try:
            if path.is_symlink():
                raise TrashSafetyError('Guvensiz kalici silme jurnali')
            doc = read_json(path)
            valid_run_id(doc['trash_id'])
            valid_run_id(doc['run_id'])
            if doc.get('trash_id') != path.stem or doc.get('state') != 'purging' or doc.get('schema_version') != 1:
                raise TrashSafetyError('Kalici silme jurnal kimligi veya durumu uyusmuyor')
            if doc.get('confirmed_run_id') != doc['run_id']:
                raise TrashSafetyError('Kalici silme onayi kayip')
            group, period = doc['group'], doc['period']
            from lum_app.paths import normalize_period
            normalize_period(period)
            if not isinstance(group, str) or not group or not all(
                letter.isascii() and (letter.isalnum() or letter == '_') for letter in group
            ):
                raise TrashSafetyError('Guvensiz jurnal grubu')
            expected_data = self.layout.run_data_dir(group, period, doc['run_id'])
            expected_manifest = self.layout.run_manifest_path(doc['run_id'])
            if (doc.get('data_path') != expected_data.relative_to(self.layout.root).as_posix()
                    or doc.get('manifest_path') != expected_manifest.relative_to(self.layout.root).as_posix()):
                raise TrashSafetyError('Kalici silme yolu degistirilmis')
            return doc
        except (OSError, TypeError, ValueError, KeyError, json.JSONDecodeError) as exc:
            if isinstance(exc, TrashSafetyError):
                raise
            raise TrashSafetyError(f'Kalici silme jurnali okunamiyor: {path}') from exc

    @contextmanager
    def _mutation(self, group: str, period: str) -> Iterator[None]:
        """Call only while holding the global guard. Reject active ETL writers."""
        path = self.layout.locks / f'{group}_{period}.lock'
        try:
            with FileLock(path, timedelta(hours=48)):
                yield
        except DatasetLockedError as exc:
            raise TrashSafetyError(
                f'Ayni donem/grup icin bir cekim halen calisiyor: {group}/{period}'
            ) from exc

    def _write_journal(self, folder: Path, doc: dict[str, Any], state: str,
                       *, error: str | None = None) -> dict[str, Any]:
        doc['state'] = state
        doc['updated_at'] = _now()
        if error is not None:
            doc['error'] = str(error)
        else:
            doc.pop('error', None)
        atomic_write_json(folder / 'journal.json', doc)
        return doc

    def _epoch_bump(self) -> None:
        path = self.layout.locks / 'catalog-trash-epoch.json'
        atomic_write_json(path, {'epoch': uuid.uuid4().hex, 'changed_at': _now()})
        from lum_app.storage.catalog import RunCatalog
        RunCatalog(self.layout).invalidate_cache()

    def _journal(self, folder: Path) -> dict[str, Any]:
        if not folder.is_dir() or _has_link(folder, self.layout.trash):
            raise TrashSafetyError('Cop Kutusunda guvensiz klasor')
        try:
            doc = read_json(folder / 'journal.json')
            run_id = valid_run_id(doc['run_id'])
            valid_run_id(doc['trash_id'])
            if doc['trash_id'] != folder.name or doc.get('schema_version') != 1:
                raise TrashSafetyError('Cop Kutusu jurnal kimligi uyusmuyor')
            group, period = doc['group'], doc['period']
            from lum_app.paths import normalize_period
            normalize_period(period)
            if not isinstance(group, str) or not group or not all(
                letter.isascii() and (letter.isalnum() or letter == '_') for letter in group
            ):
                raise TrashSafetyError('Cop Kutusu grubu guvensiz')
            original_manifest = self.layout.run_manifest_path(run_id)
            original_data = self.layout.run_data_dir(group, period, run_id)
            if doc.get('manifest_path') != original_manifest.relative_to(self.layout.root).as_posix():
                raise TrashSafetyError('Jurnal manifest yolu dogrulanamadi')
            if doc.get('data_path') != original_data.relative_to(self.layout.root).as_posix():
                raise TrashSafetyError('Jurnal data yolu dogrulanamadi')
            if doc.get('state') not in _RECOVER_MOVE | {
                'blocked', 'trashed', 'restoring', 'restored', 'purging'
            }:
                raise TrashSafetyError('Bilinmeyen Cop Kutusu jurnal durumu')
            return doc
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            if isinstance(exc, TrashSafetyError):
                raise
            raise TrashSafetyError(f'Cop Kutusu jurnali bozuk: {folder}') from exc

    def _paths(self, doc: dict[str, Any]) -> tuple[Path, Path, Path, Path]:
        original_manifest = self.layout.run_manifest_path(doc['run_id'])
        original_data = self.layout.run_data_dir(doc['group'], doc['period'], doc['run_id'])
        folder = self._folder(doc['trash_id'])
        return original_data, original_manifest, folder / 'data', folder / 'manifest.json'

    def _check_no_lease(self, run_id: str) -> None:
        if _has_live_under_guard(self.layout, run_id):
            raise TrashSafetyError(f'Bu cekim halen sorgulaniyor veya disari aktariliyor: {run_id}')

    def _check_retained_references(self, doc: dict[str, Any], *, for_purge: bool) -> None:
        base = self.layout.run_data_dir(doc['group'], doc['period'], doc['run_id'])
        target = doc['run_id']
        retained = [(oid, other) for oid, other in _retained_manifests(self.layout) if oid != target]
        targets = _reference_targets(self.layout, retained)
        scanner = _LinkScanner(self.layout.root)
        scanner.prefetch_trees(_own_dirs(self.layout, targets))
        for other_id, other, paths in targets:
            if for_purge and _depends_on(other.get('parameters', {}), target):
                raise TrashSafetyError(f'Diger cekim {other_id} bu cekime bagimli')
            if _other_run_uses_link(self.layout, scanner, other_id, other, paths):
                raise TrashSafetyError(f'Diger cekimde sembolik baglanti var: {other_id}')
            if any(path == base or base in path.parents for path in paths):
                raise TrashSafetyError(f'Diger cekim {other_id} ayni fiziksel veriyi kullaniyor')

    def move_to_trash(
        self,
        run_id: str,
        *,
        progress: Callable[[str, int], None] | None = None,
    ) -> dict[str, Any]:
        """Move a finished, exclusively owned run to shared recoverable Trash."""
        run_id = valid_run_id(run_id)
        def notify(stage: str, count: int) -> None:
            # UI status reporting is advisory, never part of the transaction.
            # A closed window must not strand a prepared deletion journal.
            if progress is not None:
                try:
                    progress(stage, count)
                except Exception:
                    pass

        if progress:
            notify('lock', 0)
        with guard_file(_guard(self.layout)):
            # Read only the manifest header to find the per-group writer lock.
            # The *full* ownership/dependency scan runs once inside both locks.
            # Scanning twice previously doubled remote SMB metadata requests.
            original = _read_manifest(self.layout.run_manifest_path(run_id),
                                      expected_run_id=run_id)
            if self._tombstone(run_id).exists():
                raise TrashSafetyError('Bu cekim icin bitmemis Cop Kutusu islemi var')
            with self._mutation(original['group'], original['period']):
                inventory = build_deletion_inventory(
                    self.layout, run_id, progress=notify if progress else None,
                )
                if (inventory.group != original['group'] or
                        inventory.period != original['period']):
                    raise TrashSafetyError('Manifest grup/donem bilgisi kilit alinirken degisti')
                if inventory.shared_references:
                    raise TrashSafetyError('Dosyalar diger cekimlerde kullaniliyor')
                manifest = _read_manifest(inventory.manifest_path, expected_run_id=run_id)
                if manifest['status'] == 'running':
                    raise TrashSafetyError('Calisan veya yarim kalmis aktif cekim silinemez')
                self._check_no_lease(run_id)
                self.layout.trash.mkdir(parents=True, exist_ok=True)
                trash_id = 't-' + datetime.now(UTC).strftime('%Y%m%dT%H%M%S') + '-' + uuid.uuid4().hex[:10]
                folder = self._folder(trash_id)
                folder.mkdir(mode=0o700)
                journal = {
                    'schema_version': 1, 'trash_id': trash_id,
                    'run_id': run_id, 'group': inventory.group,
                    'period': inventory.period, 'original_status': manifest['status'],
                    'file_count': inventory.file_count, 'total_bytes': inventory.total_bytes,
                    'dependent_run_ids': list(inventory.dependent_run_ids),
                    'manifest_path': inventory.manifest_path.relative_to(self.layout.root).as_posix(),
                    'data_path': inventory.run_dir.relative_to(self.layout.root).as_posix(),
                    'actor': getpass.getuser(), 'host': socket.gethostname(),
                    'created_at': _now(),
                }
                self._write_journal(folder, journal, 'preparing')
                if progress:
                    notify('moving', 0)
                result = self._complete_move_under_guard(journal)
                if progress:
                    notify('complete', 0)
                return result

    def _complete_move_under_guard(self, journal: dict[str, Any]) -> dict[str, Any]:
        folder = self._folder(journal['trash_id'])
        src_data, src_manifest, dst_data, dst_manifest = self._paths(journal)
        tombstone = self._tombstone(journal['run_id'])
        if tombstone.is_symlink():
            raise TrashSafetyError('Cop Kutusu isaretleyicisi sembolik baglanti')
        if not tombstone.is_file():
            atomic_write_json(tombstone, {'run_id': journal['run_id'], 'trash_id': journal['trash_id']})
        self._write_journal(folder, journal, 'tombstoned')
        # A rename succeeded but the following journal update failed? Infer
        # from filesystem positions, never overwrite either side.
        if src_data.exists() and dst_data.exists():
            raise TrashSafetyError('Veri dizini hem asil hem Cop Kutusunda var')
        if src_data.exists():
            _rename_exclusive(src_data, dst_data)
        if not dst_data.is_dir() or _has_link(dst_data, folder):
            raise TrashSafetyError('Cop Kutusunda veri dizini yok veya guvensiz')
        self._write_journal(folder, journal, 'data_moved')
        if src_manifest.exists() and dst_manifest.exists():
            raise TrashSafetyError('Manifest iki yerde var; cakisma')
        if src_manifest.exists():
            _rename_exclusive(src_manifest, dst_manifest)
        if not dst_manifest.is_file() or _has_link(dst_manifest, folder):
            raise TrashSafetyError('Cop Kutusunda manifest yok veya guvensiz')
        self._write_journal(folder, journal, 'manifest_moved')
        self._write_journal(folder, journal, 'trashed')
        tombstone.unlink(missing_ok=True)
        self._epoch_bump()
        return dict(journal)

    def list_items(self) -> list[dict[str, Any]]:
        if not self.layout.trash.is_dir():
            return []
        result = []
        for folder in self.layout.trash.iterdir():
            if folder.name.startswith('_') or folder.name == 'audit':
                continue
            if not folder.is_dir() or _has_link(folder, self.layout.trash):
                raise TrashSafetyError('Cop Kutusu kokunde guvensiz girdi')
            if not (folder / 'journal.json').is_file():
                pending = self._pending_purge(folder.name)
                if pending.is_file() and not any(folder.iterdir()):
                    continue
                raise TrashSafetyError('Cop Kutusunda jurnalsiz klasor')
            result.append(self._journal(folder))
        pending_dir = self.layout.trash / '_pending_purges'
        if pending_dir.exists():
            if pending_dir.is_symlink() or not pending_dir.is_dir():
                raise TrashSafetyError('Guvensiz kalici silme klasoru')
            for path in pending_dir.iterdir():
                if path.suffix != '.json':
                    raise TrashSafetyError('Kalici silme klasorunde bilinmeyen dosya')
                result.append(self._read_pending_purge(path))
        return sorted(result, key=lambda item: item['created_at'], reverse=True)

    def recover_incomplete(self) -> list[dict[str, Any]]:
        """On-demand recovery; never silently proceed through a collision."""
        results = []
        with guard_file(_guard(self.layout)):
            for journal in self.list_items():
                state = journal['state']
                if state in _TERMINAL:
                    continue
                folder = self._folder(journal['trash_id'])
                try:
                    with self._mutation(journal['group'], journal['period']):
                        self._check_no_lease(journal['run_id'])
                        if state in _RECOVER_MOVE:
                            self._complete_move_under_guard(journal)
                        elif state == 'restoring':
                            self._complete_restore_under_guard(journal)
                        elif state == 'purging':
                            self._complete_purge_under_guard(journal)
                        else:
                            continue
                except (OSError, ValueError) as exc:
                    # The final purge may have already removed the archive
                    # folder. Never recreate it just to log an error: the
                    # authorized pending journal is the recoverable source.
                    if state == 'purging' and not folder.exists() and self._pending_purge(journal['trash_id']).is_file():
                        journal['error'] = str(exc)
                    else:
                        self._write_journal(folder, journal, 'blocked', error=str(exc))
                results.append(dict(journal))
        return results

    def restore(self, trash_id: str) -> dict[str, Any]:
        """Restore the *same* original run ID and data, never overwrite."""
        folder = self._folder(trash_id)
        with guard_file(_guard(self.layout)):
            doc = self._journal(folder)
            if doc['state'] != 'trashed':
                raise TrashSafetyError('Yalniz Cop Kutusundaki tamamlanmis cekim geri alinabilir')
            with self._mutation(doc['group'], doc['period']):
                self._check_no_lease(doc['run_id'])
                original_data, original_manifest, archived_data, archived_manifest = self._paths(doc)
                if (original_data.exists() or original_data.is_symlink()
                        or original_manifest.exists() or original_manifest.is_symlink()):
                    raise TrashSafetyError('Geri yukleme hedefinde ayni Run ID var, uzerine yazilmaz')
                if not archived_data.is_dir() or not archived_manifest.is_file():
                    raise TrashSafetyError('Arsiv kaydi eksik; geri yukleme durduruldu')
                self._validate_purge_tree(folder)
                # A tombstone protects a reader against half-restored state.
                tombstone = self._tombstone(doc['run_id'])
                atomic_write_json(tombstone, {'run_id': doc['run_id'], 'trash_id': trash_id})
                self._write_journal(folder, doc, 'restoring')
                return self._complete_restore_under_guard(doc)

    def _complete_restore_under_guard(self, doc: dict[str, Any]) -> dict[str, Any]:
        original_data, original_manifest, archived_data, archived_manifest = self._paths(doc)
        folder = self._folder(doc['trash_id'])
        self._validate_purge_tree(folder)
        if original_data.exists() and archived_data.exists():
            raise TrashSafetyError('Geri yukleme cakismasi: veri klasoru iki konumda')
        if archived_data.exists():
            _rename_exclusive(archived_data, original_data)
        if not original_data.is_dir() or _has_link(original_data, self.layout.root):
            raise TrashSafetyError('Geri yuklemede veri klasoru kayip veya guvensiz')
        for path in original_data.rglob('*'):
            if _has_link(path, original_data) or not (path.is_file() or path.is_dir()):
                raise TrashSafetyError('Geri yuklenen veri klasorunde guvensiz dosya')
        if original_manifest.exists() and archived_manifest.exists():
            raise TrashSafetyError('Geri yukleme cakismasi: manifest iki konumda')
        if archived_manifest.exists():
            _rename_exclusive(archived_manifest, original_manifest)
        if not original_manifest.is_file() or original_manifest.is_symlink():
            raise TrashSafetyError('Geri yuklemede manifest kayip veya guvensiz')
        # Publish after data and manifest are both in their original paths.
        self._write_journal(folder, doc, 'restored')
        self._tombstone(doc['run_id']).unlink(missing_ok=True)
        self._epoch_bump()
        return dict(doc)

    def _validate_purge_tree(self, folder: Path) -> None:
        if not folder.is_dir() or _has_link(folder, self.layout.trash):
            raise TrashSafetyError('Cop Kutusu klasoru guvenli degil')
        for path in folder.rglob('*'):
            if _has_link(path, folder):
                raise TrashSafetyError('Cop Kutusu symlink/junction iceriyor, silinemez')
            if not path.is_file() and not path.is_dir():
                raise TrashSafetyError('Cop Kutusu bilinmeyen dosya turu iceriyor')

    def permanently_delete(self, trash_id: str, *, confirmed_run_id: str) -> None:
        """Irreversible action; UI must separately obtain exact run ID consent."""
        folder = self._folder(trash_id)
        with guard_file(_guard(self.layout)):
            doc = self._journal(folder)
            if doc['state'] != 'trashed' or confirmed_run_id != doc['run_id']:
                raise TrashSafetyError('Kalici silme icin asil teknik Run ID aynen girilmeli')
            with self._mutation(doc['group'], doc['period']):
                self._check_no_lease(doc['run_id'])
                self._check_retained_references(doc, for_purge=True)
                self._validate_purge_tree(folder)
                doc['confirmed_run_id'] = confirmed_run_id
                self._write_journal(folder, doc, 'purging')
                self._complete_purge_under_guard(doc)

    def _complete_purge_under_guard(self, doc: dict[str, Any]) -> None:
        if doc.get('confirmed_run_id') != doc['run_id'] or doc.get('state') != 'purging':
            raise TrashSafetyError('Kalici silme onayi jurnalden dogrulanamadi')
        folder = self._folder(doc['trash_id'])
        self._check_no_lease(doc['run_id'])
        self._check_retained_references(doc, for_purge=True)
        pending = self._pending_purge(doc['trash_id'])
        if folder.exists():
            self._validate_purge_tree(folder)
        elif pending.is_file():
            # Crash after final archive rmdir, but before writing the
            # completion audit or removing the pending journal.
            self._read_pending_purge(pending)
        else:
            raise TrashSafetyError('Kalici silme jurnali ve arsiv kayip')
        audit = self.layout.trash / 'audit'
        audit.mkdir(parents=True, exist_ok=True)
        receipt = audit / f"{doc['trash_id']}.json"
        if not receipt.exists():
            # Immutable authorization receipt: do not replace it, even on retry.
            content = json.dumps({
                'trash_id': doc['trash_id'], 'run_id': doc['run_id'],
                'confirmed_run_id': doc['confirmed_run_id'],
                'actor': getpass.getuser(), 'host': socket.gethostname(),
                'authorized_at': _now(), 'receipt_type': 'purge_authorized',
            }, ensure_ascii=False, indent=2).encode('utf-8')
            descriptor = os.open(receipt, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
        # Leave the journal until all data bytes are gone, then atomically
        # hand it to a separate pending-purges directory. A crash even in the
        # final rmdir leaves a recoverable transaction journal on disk.
        if folder.exists():
            for child in sorted(folder.iterdir()):
                if child.name == 'journal.json':
                    continue
                if child.is_dir():
                    shutil.rmtree(child)
                else:
                    child.unlink()
            journal_path = folder / 'journal.json'
            if journal_path.exists():
                pending.parent.mkdir(parents=True, exist_ok=True)
                _rename_exclusive(journal_path, pending)
            elif not pending.is_file():
                raise TrashSafetyError('Kalici silme jurnali iki yerde de bulunamadi')
            folder.rmdir()
        elif not pending.is_file():
            raise TrashSafetyError('Silme hedefi ve kalici jurnal bulunamadi')
        complete = audit / f"{doc['trash_id']}-complete.json"
        if not complete.exists():
            # Receipt exists only once the full tree has been removed.
            atomic_write_json(complete, {
                'trash_id': doc['trash_id'], 'run_id': doc['run_id'],
                'completed_at': _now(), 'receipt_type': 'purge_completed',
            })
        self._epoch_bump()
        pending.unlink(missing_ok=True)
