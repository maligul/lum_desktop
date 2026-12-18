"""Saved analyses: personal (local cache) and shared (common root) (v0.1.42).

Only the analysis definition is stored (source, formulas, summary), never data.
A shared template may be overwritten or deleted only by its owner; saving a
shared template never creates a missing common root.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import getpass
import hashlib
import json
from pathlib import Path
import re
import socket

from lum_app.analysis.spec import AnalysisSpec
from lum_app.atomic import atomic_write_json
from lum_app.paths import RootLayout

SCHEMA_VERSION = 1


class TemplateError(ValueError):
    """Template cannot be saved, loaded or deleted; message is for the user."""


@dataclass(frozen=True)
class TemplateInfo:
    name: str
    shared: bool
    owner: str
    saved_at: str


class JsonDefinitionStore:
    """Personal (local) + shared (common root) JSON definitions with owner rules.

    ``noun`` is used in the Turkish messages ("analiz", "rapor"); ``payload``
    holds the definition-specific keys of a document.
    """

    noun = 'analiz'
    noun_accusative = 'analizi'          # "… analizi bulunamadı"
    noun_possessive = 'analizini'        # "… analizini yalnız sahibi silebilir"
    folder_name = 'analyses'
    shared_folder = 'analysis_templates'
    schema = SCHEMA_VERSION

    def __init__(self, cache_dir: Path, layout: RootLayout, *, user: str | None = None) -> None:
        self.personal_dir = Path(cache_dir) / self.folder_name
        self.layout = layout
        self.shared_dir = layout.root / 'shared' / self.shared_folder
        self.user = user or getpass.getuser()

    def _file_name(self, name: str) -> str:
        ascii_part = re.sub(r'[^A-Za-z0-9]+', '-', name).strip('-')[:40] or self.noun
        digest = hashlib.sha1(name.casefold().encode('utf-8')).hexdigest()[:10]
        return f'{ascii_part}-{digest}.json'

    def _folder(self, shared: bool) -> Path:
        if not shared:
            return self.personal_dir
        if not self.layout.root.is_dir():
            raise TemplateError('Ortak klasöre erişilemiyor; paylaşılan şablon kullanılamaz.')
        return self.shared_dir

    def _read(self, path: Path) -> dict | None:
        try:
            doc = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return None
        if not isinstance(doc, dict) or doc.get('schema_version') != self.schema:
            return None
        return doc

    def list(self) -> list[TemplateInfo]:
        found: list[TemplateInfo] = []
        for shared in (False, True):
            if shared and not self.layout.root.is_dir():
                continue
            folder = self.shared_dir if shared else self.personal_dir
            if not folder.is_dir():
                continue
            for path in folder.glob('*.json'):
                doc = self._read(path)
                if doc and isinstance(doc.get('name'), str):
                    found.append(TemplateInfo(doc['name'], shared, str(doc.get('owner', '')),
                                              str(doc.get('saved_at', ''))))
        return sorted(found, key=lambda t: (t.shared, t.name.casefold()))

    def _save(self, name: str, payload: dict, *, shared: bool) -> None:
        name = (name or '').strip()
        if not name:
            raise TemplateError(f'{self.noun.capitalize()} adı boş olamaz.')
        folder = self._folder(shared)
        path = folder / self._file_name(name)
        existing = self._read(path) if path.exists() else None
        if shared and existing and existing.get('owner') not in (None, self.user):
            raise TemplateError(f'"{name}" paylaşılan {self.noun_accusative} {existing.get("owner")} kullanıcısına '
                                'ait; farklı bir ad verin.')
        folder.mkdir(parents=True, exist_ok=True)
        atomic_write_json(path, {
            'schema_version': self.schema, 'name': name, 'owner': self.user,
            'host': socket.gethostname(),
            'saved_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
            **payload,
        })

    def _load(self, name: str, *, shared: bool) -> dict:
        doc = self._read(self._folder(shared) / self._file_name(name))
        if doc is None:
            raise TemplateError(f'"{name}" {self.noun_accusative} bulunamadı veya okunamadı.')
        return doc

    def delete(self, name: str, *, shared: bool) -> None:
        path = self._folder(shared) / self._file_name(name)
        doc = self._read(path)
        if doc is None:
            raise TemplateError(f'"{name}" {self.noun_accusative} bulunamadı.')
        if shared and doc.get('owner') != self.user:
            raise TemplateError(f'"{name}" paylaşılan {self.noun_possessive} yalnız sahibi '
                                f'({doc.get("owner")}) silebilir.')
        path.unlink()


class AnalysisTemplateStore(JsonDefinitionStore):
    def save(self, name: str, spec: AnalysisSpec, *, shared: bool) -> None:
        self._save(name, {'spec': spec.to_json()}, shared=shared)

    def load(self, name: str, *, shared: bool) -> AnalysisSpec:
        return AnalysisSpec.from_json(self._load(name, shared=shared).get('spec'))
