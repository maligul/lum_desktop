"""Publish an analysis result to the shared folder by topic (v0.1.43).

For tools such as Oracle Analytics/DV: ``<root>/yayin/<Konu>/<Ad>.csv`` (or
.parquet) plus ``<Ad>.json`` describing what it is. Either a stable name
(replaced atomically, so DV can reload the same file) or a dated copy.
Never creates a missing shared root; never writes outside ``yayin/``.
"""
from __future__ import annotations

from datetime import datetime, timezone
import getpass
import json
import os
from pathlib import Path
import re
import socket
from typing import Any, Iterable, Sequence

from lum_app.analysis.results import export_result
from lum_app.atomic import atomic_write_json
from lum_app.errors import DatasetNotFoundError
from lum_app.paths import RootLayout
from lum_app.storage.query import FilterSpec, QueryCancel, QueryEngine

PUBLISH_DIR = 'yayin'
_SAFE = re.compile(r'[^0-9A-Za-zÇĞİÖŞÜçğıöşü _-]+')


def safe_name(text: str, what: str) -> str:
    cleaned = _SAFE.sub('', (text or '').strip()).strip(' .')
    cleaned = re.sub(r'\s+', ' ', cleaned)[:80]
    if not cleaned:
        raise ValueError(f'{what} boş olamaz (harf, rakam, boşluk, - ve _ kullanılabilir).')
    return cleaned


def publish_root(layout: RootLayout) -> Path:
    return layout.root / PUBLISH_DIR


def topics(layout: RootLayout) -> list[str]:
    folder = publish_root(layout)
    if not layout.root.is_dir() or not folder.is_dir():
        return []
    return sorted((p.name for p in folder.iterdir() if p.is_dir()), key=str.casefold)


def publish_result(engine: QueryEngine, layout: RootLayout, source_sql: str,
                   filters: Iterable[FilterSpec], *, topic: str, name: str, fmt: str,
                   stable: bool, description: dict[str, Any],
                   selected_columns: Sequence[str] | None = None,
                   cancel: QueryCancel | None = None) -> tuple[Path, int]:
    if not layout.root.is_dir():
        raise DatasetNotFoundError('Ortak klasöre erişilemiyor; yayınlanamadı.')
    if fmt not in ('csv', 'parquet'):
        raise ValueError(f'Desteklenmeyen biçim: {fmt}')
    folder = publish_root(layout) / safe_name(topic, 'Konu')
    base = safe_name(name, 'Dosya adı')
    if not stable:
        base = f'{base}_{datetime.now():%Y%m%d_%H%M}'
    folder.mkdir(parents=True, exist_ok=True)
    output = folder / f'{base}.{fmt}'
    rows = export_result(engine, source_sql, filters, output, fmt,
                         selected_columns=selected_columns, cancel=cancel)
    atomic_write_json(folder / f'{base}.json', {
        'schema_version': 1, 'file': output.name, 'format': fmt, 'rows': rows,
        'published_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'published_by': getpass.getuser(), 'host': socket.gethostname(),
        'csv_format': 'UTF-8, virgülle ayrılmış, ondalık nokta, ilk satır başlık' if fmt == 'csv' else None,
        **description,
    })
    return output, rows
