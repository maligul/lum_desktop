"""Run identity checks for explicit Data Management resume selections."""
from __future__ import annotations

from typing import Any


_JOB_GROUPS = {
    'monthly': 'monthly_summary',
    'approved_meter': 'approved_meter',
    'hourly_production': 'hourly_detail',
    'hourly_consumption': 'hourly_detail',
    'hourly_irregularity': 'hourly_detail',
    'hourly_meter': 'approved_meter_hourly_other',
    'hourly_phase_meter': 'approved_meter_phase_hourly',
}
_HOURLY_DATASETS = {
    'hourly_production': ['production'],
    'hourly_consumption': ['consumption'],
    'hourly_irregularity': ['irregularity'],
    'hourly_meter': ['meter_hourly'],
    'hourly_phase_meter': ['meter_hourly'],
}


def group_for_job(job: str) -> str:
    try:
        return _JOB_GROUPS[job]
    except KeyError as exc:
        raise ValueError(f'Bilinmeyen işlem: {job}') from exc


def validate_resume_selection(
    run: Any, job: str, period: str, refresh_mode: str,
    parameters: dict[str, Any],
) -> None:
    """Fail closed if a selected old run cannot be resumed *without* changed inputs."""
    group = group_for_job(job)
    if run.group != group or run.period != period:
        raise ValueError('Seçilen çekimin grup veya dönem bilgileri uyuşmuyor')
    if run.status not in {'stopped_partial', 'stopped_empty', 'failed', 'partial', 'running'}:
        raise ValueError('Çekim devam ettirilebilir durumda değil')
    if parameters.get('pipeline') != group:
        raise ValueError('Orijinal pipeline bilgisi değişmiş veya eksik')
    if job == 'approved_meter':
        if refresh_mode != 'missing':
            raise ValueError('Sayaç çekimine devam etmek için eksik/hatalı yenileme modunu seçin')
        if parameters.get('request_source') != 'monthly_summary':
            raise ValueError('Bu çekimin kaynak çiftleri manuel verilmiş; UI devam girdisi yok')
        if not parameters.get('summary_run_id'):
            raise ValueError('Devam için sabitlenmiş özet kaynak Run ID eksik')
    if job in _HOURLY_DATASETS:
        expected_datasets = _HOURLY_DATASETS[job]
        if (parameters.get('refresh_mode') != refresh_mode or
                parameters.get('datasets') != expected_datasets):
            raise ValueError('Devam işleminde veri türü veya yenileme modu farklı')
        pins = parameters.get('source_run_ids')
        if (not isinstance(pins, dict) or set(pins) != set(expected_datasets) or
                not all(isinstance(item, str) and item for item in pins.values())):
            raise ValueError('Saatlik çekimde sabit kaynak Run ID bilgileri eksik')
