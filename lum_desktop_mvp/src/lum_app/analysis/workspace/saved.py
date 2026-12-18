"""Saved workspace reports (v0.1.48): definition only, never data.

Personal reports live in ``<local_cache>/reports``, shared ones in
``<root>/shared/reports``; the v0.1.42 owner rules apply (only the owner
overwrites or deletes a shared report; a missing common root is never created).
"""
from __future__ import annotations

from dataclasses import replace
from typing import Mapping

from lum_app.analysis.templates import JsonDefinitionStore, TemplateInfo
from lum_app.analysis.workspace.fields import FieldCatalog
from lum_app.analysis.workspace.report import FieldRef, ReportSpec

ReportInfo = TemplateInfo


class ReportStore(JsonDefinitionStore):
    noun = 'rapor'
    noun_accusative = 'raporu'
    noun_possessive = 'raporunu'
    folder_name = 'reports'
    shared_folder = 'reports'
    schema = 2

    def save(self, name: str, spec: ReportSpec, chart: dict, *, shared: bool) -> None:
        self._save(name, {'report': spec.to_dict(), 'chart': dict(chart or {})}, shared=shared)

    def load(self, name: str, *, shared: bool) -> tuple[ReportSpec, dict]:
        doc = self._load(name, shared=shared)
        return ReportSpec.from_dict(doc.get('report') or {}), dict(doc.get('chart') or {})


def prune_spec(spec: ReportSpec, catalog: FieldCatalog,
               common_fields: Mapping) -> tuple[ReportSpec, list[str]]:
    """Drop chips whose field no longer exists; say which ones."""
    row_calcs = {(c.table, c.name) for c in spec.calcs if c.level == 'row'}
    missing: list[str] = []

    def exists(ref: FieldRef) -> bool:
        if ref.table is None:
            ok = ref.key in common_fields and bool(catalog.bound_tables(ref.key))
        else:
            ok = (ref.table, ref.key) in row_calcs or _has(catalog, ref)
        if not ok and ref.key not in missing:
            missing.append(ref.key)
        return ok

    rows = tuple(d for d in spec.rows if exists(d.ref))
    columns = tuple(d for d in spec.columns if exists(d.ref))
    values = tuple(v for v in spec.values if exists(v.ref))
    filters = tuple(f for f in spec.filters if exists(f.ref))
    labels = {v.label for v in values} | {c.name for c in spec.calcs}
    value_filters = tuple(f for f in spec.value_filters if f.label in labels)
    pruned = replace(spec, rows=rows, columns=columns, values=values, filters=filters,
                     value_filters=value_filters)
    return pruned, [f"'{key}' artık yok; raftan çıkarıldı" for key in missing]


def _has(catalog: FieldCatalog, ref: FieldRef) -> bool:
    try:
        catalog.find(ref.table, ref.key)
        return True
    except KeyError:
        return False
