"""Stream full diagnostic details to local disk; publish only completed reports."""
from __future__ import annotations

import csv
import json
import os
import shutil
import tempfile
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from lum_app.paths import normalize_period

_NUMERIC_KEYS = frozenset({
    'summary_rows', 'meter_rows', 'matched_summary_rows', 'unmatched_summary_rows',
    'merged_result_rows', 'multi_meter_summary_rows', 'summary_duplicate_key_groups',
    'meter_duplicate_key_groups', 'fanout_extra_rows', 'null_summary_key_rows',
    'null_meter_key_rows', 'null_summary_period_rows', 'null_meter_period_rows',
})
_PUBLIC_FIELDS = (
    'period', 'dataset', 'summary_run_id', 'meter_run_id', 'meter_dataset',
    'summary_meter_id', 'meter_meter_id',
)
_ALLOWED_WARNINGS = frozenset({'summary_run_partial', 'meter_run_partial',
                               'normalized_data_not_available'})
_SAMPLE_COLUMNS = (
    'diagnostic_row', 'raw_summary_meter_id', 'raw_summary_period', '_lum_source_id',
    'raw_alternative_id', 'classification', 'trim_ascii_flag', 'casefold_flag',
    'invisible_char_flag', 'leading_zero_or_type_flag', 'period_month_flag',
    'eic_40z_flag', 'alternative_id_column_flag', 'source_filter_flag',
    'period_mismatch_flag', 'duplicate_or_version_flag', 'ambiguous_flag',
)
_MASK_COLUMNS = frozenset({'raw_summary_meter_id', '_lum_source_id', 'raw_alternative_id'})


def _quote_sql(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _mask_identifier(value: Any) -> str:
    if value is None or value == '':
        return ''
    text = str(value)
    return '***' + text[-2:] if len(text) > 4 else '***'


def _public_summary(payload: dict[str, Any]) -> dict[str, Any]:
    baseline = payload.get('baseline') or {}
    hypotheses = payload.get('hypotheses') or {}
    return {
        **{name: payload[name] for name in _PUBLIC_FIELDS if name in payload},
        'baseline': {k: int(v) for k, v in baseline.items() if k in _NUMERIC_KEYS},
        'hypotheses': {k: int(v) for k, v in hypotheses.items()
                       if k.endswith('_rows') and isinstance(v, (int, float))},
        'warnings': [str(x) for x in payload.get('warnings', ()) if x in _ALLOWED_WARNINGS],
    }


def _replace_with_retry(source: Path, target: Path, attempts: int = 8) -> None:
    """os.replace that tolerates Windows briefly holding a freshly written file (WinError 5,
    antivirus / indexer). Tries for about 4 seconds in total, then raises the last error."""
    for attempt in range(attempts):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.1 * (attempt + 1))


def write_merge_diagnostic_reports(
    connection: Any,
    *,
    summary: dict[str, Any],
    details_sql: str,
    output_root: Path,
    sample_size: int = 30,
    mask_sample: bool = True,
) -> dict[str, Path]:
    """Atomically publish report after Parquet row count exactly matches baseline.

    Never reads source Parquet into Python memory. All data columns in the CSV
    are limited to selected diagnostic fields, with identifiers masked by default.
    """
    if not 20 <= sample_size <= 50:
        raise ValueError('CSV örnek sayısı 20 ile 50 arasında olmalı.')
    safe = _public_summary(summary)
    period = normalize_period(str(safe['period']))
    expected = int(safe['baseline']['unmatched_summary_rows'])
    output_root = Path(output_root)
    output_root.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix='.merge-incomplete-', dir=output_root))
    stamp = datetime.now(ZoneInfo('Europe/Istanbul')).strftime('%Y%m%dT%H%M%S')
    final_dir = output_root / f'{period}-{stamp}-{uuid.uuid4().hex[:8]}'
    try:
        details_file = staging / 'unmatched_details.parquet'
        connection.execute(
            'COPY (' + details_sql + ') TO ' + _quote_sql(str(details_file))
            + ' (FORMAT PARQUET, COMPRESSION ZSTD)'
        )
        detail_rows = int(connection.execute(
            'SELECT COUNT(*) FROM read_parquet(' + _quote_sql(str(details_file)) + ')'
        ).fetchone()[0])
        if detail_rows != expected:
            raise ValueError(
                f'Teşhis ayrıntısı satır sayısı uyuşmuyor: {detail_rows} != {expected}; '
                'rapor yayımlanmadı.'
            )
        sample_file = staging / 'examples.csv'
        # LIMIT is a validated integer; avoid pulling unlimited data into Python.
        columns = ', '.join(f'"{name}"' for name in _SAMPLE_COLUMNS)
        sample_sql = (
            'SELECT ' + columns + ' FROM (' + details_sql + ') AS details '
            'ORDER BY classification, raw_summary_meter_id, raw_summary_period, diagnostic_row '
            f'LIMIT {sample_size}'
        )
        cursor = connection.execute(sample_sql)
        names = [str(item[0]) for item in cursor.description]
        with sample_file.open('w', encoding='utf-8-sig', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=names, extrasaction='ignore')
            writer.writeheader()
            for record in cursor.fetchall():  # Never more than sample_size (<=50).
                row = dict(zip(names, record, strict=True))
                if mask_sample:
                    for name in _MASK_COLUMNS:
                        if name in row:
                            row[name] = _mask_identifier(row[name])
                writer.writerow(row)
        result = {
            'schema_version': 1,
            'status': 'complete',
            'created_at': datetime.now(ZoneInfo('Europe/Istanbul')).isoformat(),
            **safe,
            'detail_rows': detail_rows,
            'sample_rows': min(sample_size, detail_rows),
            'mask_sample': mask_sample,
            'files': {'details': details_file.name, 'examples': sample_file.name},
        }
        total = int(safe['baseline'].get('summary_rows', 0))
        matched = int(safe['baseline'].get('matched_summary_rows', 0))
        result['match_rate_percent'] = round(100.0 * matched / total, 4) if total else None
        # We publish the JSON only AFTER the Parquet count and CSV have succeeded.
        (staging / 'summary.json').write_text(
            json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True), encoding='utf-8'
        )
        _replace_with_retry(staging, final_dir)
        return {
            'directory': final_dir,
            'summary': final_dir / 'summary.json',
            'examples': final_dir / 'examples.csv',
            'details': final_dir / 'unmatched_details.parquet',
        }
    finally:
        # On any COPY/disk/CSV/COUNT/rename error there is no 'complete' report.
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
