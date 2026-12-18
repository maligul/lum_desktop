#!/usr/bin/env python3
"""Read-only: state of the shared data model (v0.1.46 Veri Modeli).

Reports, from the shared root only:
  * dictionary and common-field file revisions (common fields: file or defaults)
  * per table: saved definitions, how many differ from the proposal list
  * per common field: how many tables bind it
  * which columns differ from the proposal list, and in which properties
  * suspicious role / semantic / aggregation combinations
  * problems: composite field with a missing part in a table, the same field
    part bound to two columns of one table, bindings to unknown fields

No EPYS requests, no writes to the shared root. Output:
lum_health_reports/lum_data_model_<stamp>.txt (local).

Usage (project folder):
  .\\.venv\\Scripts\\python.exe scripts\\diagnose_data_model.py --config config.toml
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime
from pathlib import Path
import sys
from typing import Any


_TIME_SEMANTICS = {'period', 'date', 'datetime'}
_MEASURE_ONLY_SEMANTICS = {'measure', 'power', 'price', 'ratio'}
_NUMERIC_AGGREGATIONS = {'sum', 'avg', 'min', 'max'}


def _suspicious(entry: dict[str, Any]) -> list[str]:
    """Role/semantic/aggregation combinations that cannot both be meant."""
    role = entry.get('role') or ''
    semantic = entry.get('semantic_type') or ''
    aggregation = entry.get('default_aggregation') or ''
    found = []
    if role == 'time' and semantic and semantic not in _TIME_SEMANTICS:
        found.append(f"rol 'time' ama anlamsal tür {semantic!r}")
    if role and role != 'measure' and semantic in _MEASURE_ONLY_SEMANTICS:
        found.append(f"rol {role!r} ama anlamsal tür {semantic!r}")
    if role == 'measure' and semantic in _TIME_SEMANTICS | {'text', 'meter_id'}:
        found.append(f"rol 'measure' ama anlamsal tür {semantic!r}")
    if role and role != 'measure' and aggregation in _NUMERIC_AGGREGATIONS:
        found.append(f"rol {role!r} ama toplama {aggregation!r}")
    return list(dict.fromkeys(found))


def _short(value: Any, limit: int = 40) -> str:
    text = repr(value)
    return text if len(text) <= limit else text[:limit - 1] + '…'


def summarize(layout) -> list[str]:
    from lum_app.storage.column_dictionary import ALL_PROPERTIES, ColumnDictionaryStore
    from lum_app.storage.common_fields import CommonFieldStore
    from lum_app.storage.dictionary_proposals import proposal_for

    snapshot = ColumnDictionaryStore(layout).read()
    field_store = CommonFieldStore(layout)
    fields_snapshot = field_store.read()
    fields = field_store.fields(fields_snapshot)
    lines = [
        f"LUM veri modeli tanisi {datetime.now().isoformat(timespec='seconds')}",
        f"sözlük revizyonu {snapshot['revision']}, geçmiş kaydı {len(snapshot['history'])}",
        (f"ortak alan revizyonu {fields_snapshot['revision']}, {len(fields)} alan"
         if field_store.path.exists() else
         f"ortak alan dosyası yok (varsayılanlar, {len(fields)} alan)"),
        '',
        '== Tablolar ==',
    ]
    problems: list[str] = []
    diffs: list[str] = []
    suspicious: list[str] = []
    usage: dict[str, set[str]] = defaultdict(set)
    for group, datasets in sorted(snapshot['entries'].items()):
        for dataset, columns in sorted(datasets.items()):
            table = f'{group}/{dataset}'
            differs = 0
            bound: dict[tuple[str, int], list[str]] = defaultdict(list)
            for column, entry in sorted(columns.items()):
                proposal = proposal_for(group, dataset, column)
                saved = {k: entry.get(k, [] if k == 'bindings' else '') for k in ALL_PROPERTIES}
                changed = [] if proposal is None else [
                    k for k in ALL_PROPERTIES if k not in ('canonical_field', 'data_type')
                    and saved.get(k) != proposal.get(k, saved.get(k))]
                if proposal is None or changed:
                    differs += 1
                if proposal is None:
                    diffs.append(f'{table}.{column}: öneri yok (elle tanımlı)')
                elif changed:
                    diffs.append(f'{table}.{column}: ' + '; '.join(
                        f'{k} {_short(saved.get(k))} → öneri {_short(proposal.get(k))}'
                        for k in changed))
                for reason in _suspicious(entry):
                    suspicious.append(f'{table}.{column}: {reason}')
                for binding in entry.get('bindings') or []:
                    key = binding.get('field')
                    bound[(key, int(binding.get('part', 0)))].append(column)
                    usage[key].add(table)
                    if key not in fields:
                        problems.append(f"!! {table}: {column} bilinmeyen ortak alana bağlı: {key}")
            lines.append(f'{table}: kayıtlı {len(columns)}, öneriden farklı {differs}')
            for (key, part), names in sorted(bound.items()):
                if len(names) > 1:
                    problems.append(f"!! {table}: '{key}' parça {part} birden fazla sütunda: "
                                    f"{', '.join(sorted(names))}")
            for key in {k for k, _ in bound}:
                field = fields.get(key)
                if field is None or not field.composite:
                    continue
                missing = [p.name for i, p in enumerate(field.parts) if (key, i) not in bound]
                if missing:
                    problems.append(f"!! {table}: '{field.name}' eksik parça: {', '.join(missing)}")
    if not snapshot['entries']:
        lines.append('(kayıtlı tanım yok)')
    lines += ['', '== Ortak alan kullanımı ==']
    for key, field in sorted(fields.items()):
        lines.append(f'{key}: {len(usage.get(key, ()))} tablo ({field.name})')
    lines += ['', '== Öneriden farklı sütunlar ==']
    lines += diffs or ['(yok)']
    lines += ['', '== Şüpheli tanımlar ==']
    lines += suspicious or ['(yok)']
    lines += ['', '== Sorunlar ==']
    lines += problems or ['(yok)']
    return lines


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', default='config.toml')
    parser.add_argument('--output-dir', default='lum_health_reports')
    args = parser.parse_args()
    src = Path(__file__).resolve().parents[1] / 'src'
    if src.is_dir():
        sys.path.insert(0, str(src))
    from lum_app.config import load_config
    from lum_app.paths import RootLayout

    layout = RootLayout(load_config(args.config).common_root)   # no ensure(): read-only
    lines = summarize(layout)
    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    target = output / f"lum_data_model_{datetime.now():%Y%m%d_%H%M%S}.txt"
    target.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print('\n'.join(lines))
    print(f'\nRapor: {target}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
