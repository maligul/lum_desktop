"""Display-only column captions and explicitly typed semantic conversions.

No function here changes SQL field names or infers join keys from captions.
"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime
import re
from typing import Any, Iterable, Mapping
from zoneinfo import ZoneInfo

ColumnSource = tuple[str, str, str]  # (SQL alias prefix, group, dataset)


def column_headers(columns: Iterable[Any], snapshot: Mapping[str, Any],
                   sources: Iterable[ColumnSource]) -> dict[str, str]:
    entries = snapshot.get('entries', {}) if snapshot else {}
    source_list = tuple(sources)
    labels = {}
    for column in columns:
        physical = str(column.name)
        caption = physical
        for prefix, group, dataset in source_list:
            if prefix and not physical.startswith(prefix):
                continue
            raw = physical[len(prefix):] if prefix else physical
            record = entries.get(group, {}).get(dataset, {}).get(raw, {})
            if isinstance(record, dict) and record.get('display_name'):
                caption = str(record['display_name'])
                break
        labels[physical] = caption
    counts = Counter(label.casefold() for label in labels.values())
    for raw, label in tuple(labels.items()):
        if counts[label.casefold()] > 1:
            labels[raw] = f'{label} [{raw}]'
    return labels


def normalize_canonical_value(value: Any, canonical_field: str) -> tuple[str | None, str]:
    """Return (normalized, status); unsupported mappings require later user approval.

    Only period_month and meter_id have explicit conversion contracts so far.
    This function never executes an automatic join.
    """
    if value is None:
        return None, 'null'
    if canonical_field == 'meter_id':
        text = str(value).strip()
        return (text, 'ok') if text else (None, 'null')
    if canonical_field != 'period_month':
        return None, 'requires_approval'
    try:
        if isinstance(value, datetime):
            parsed = value
        elif isinstance(value, date):
            return value.strftime('%Y-%m'), 'ok'
        elif isinstance(value, str):
            text = value.strip()
            if re.fullmatch(r'\d{4}-\d{2}', text):
                date.fromisoformat(text + '-01')
                return text, 'ok'
            parsed = datetime.fromisoformat(text.replace('Z', '+00:00'))
        else:
            return None, 'invalid'
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(ZoneInfo('Europe/Istanbul'))
        return parsed.strftime('%Y-%m'), 'ok'
    except (TypeError, ValueError, OverflowError):
        return None, 'invalid'
