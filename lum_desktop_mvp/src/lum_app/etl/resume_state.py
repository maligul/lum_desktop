"""Pure verification of persisted run identity and batch references."""
from __future__ import annotations

from pathlib import Path
from typing import Any


def validate_resume_identity(manifest: dict[str, Any], run_id: str, group: str,
                             period: str, parameters: dict[str, Any] | None) -> None:
    for name, expected in (('run_id', run_id), ('group', group), ('period', period)):
        if manifest.get(name) != expected:
            raise ValueError(f'Devam reddedildi: {name} uyusmuyor: {manifest.get(name)!r} != {expected!r}')
    if parameters is not None and manifest.get('parameters', {}) != parameters:
        raise ValueError('Devam reddedildi: cekim parametreleri farkli')


def valid_batch_files(root: Path, batch: dict[str, Any], *,
                      run_dir: Path | None = None) -> bool:
    """Do not trust a batch outcome if its referenced bytes are missing/unsafe."""
    try:
        root = root.resolve(strict=False)
        base = (run_dir or root).resolve(strict=False)
        files = batch.get('files', {})
        if not isinstance(files, dict):
            return False
        for dataset, entries in files.items():
            if not isinstance(entries, list):
                return False
            for entry in entries:
                raw = Path(entry['path'])
                if raw.is_absolute() or '..' in raw.parts:
                    return False
                path = (root / raw).resolve(strict=True)
                if not path.is_relative_to(base) or not path.is_file() or path.stat().st_size == 0:
                    return False
        for outcome in batch.get('outcomes', []):
            if outcome.get('status') == 'success' and int(outcome.get('row_count', 0)) > 0:
                if not files.get(str(outcome.get('dataset')), []):
                    return False
        return True
    except (OSError, ValueError, TypeError, KeyError):
        return False


def source_fingerprint(entries: list[dict[str, Any]] | list[str]) -> str:
    """Fingerprint immutable raw parts across batch and main manifest formats.

    Batch manifests store ``{'path': ..., 'rows': ...}``, while the main
    manifest stores only relative path strings. Normalize both to the
    stable set of immutable part paths; newly committed batches use new
    paths, so a resume invalidates old derived generations.
    """
    import hashlib
    import json
    paths = sorted(
        str(item['path']) if isinstance(item, dict) else str(item)
        for item in entries
    )
    encoded = json.dumps(paths, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()
