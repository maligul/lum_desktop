"""Discover physical column names from existing manifest schemas without I/O."""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any


def fields_from_manifests(runs: Iterable[Any], dataset: str) -> dict[str, str]:
    """Union complete manifests; the newest run's data type wins on conflicts."""
    fields: dict[str, str] = {}
    for run in runs:
        metadata = run.datasets.get(dataset, {})
        if not isinstance(metadata, dict) or metadata.get('schema_complete') is not True:
            continue
        columns = metadata.get('columns')
        if not isinstance(columns, list):
            continue
        for item in columns:
            if not isinstance(item, dict) or not item.get('name'):
                continue
            name = str(item['name'])
            if name not in fields:
                fields[name] = str(item.get('data_type', 'VARCHAR'))
    return fields
