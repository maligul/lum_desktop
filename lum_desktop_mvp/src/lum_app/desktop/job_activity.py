"""Pure activity clock for long-running EPYS workers (no Qt dependency)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class JobActivity:
    start_at: float
    stage: str
    stage_at: float

    @classmethod
    def started(cls, *, at: float, stage: str) -> 'JobActivity':
        return cls(start_at=at, stage=stage, stage_at=at)

    def note(self, stage: str, *, at: float) -> None:
        self.stage = stage
        self.stage_at = at

    def describe(self, *, at: float) -> str:
        elapsed = max(0, int(at - self.start_at))
        silent = max(0, int(at - self.stage_at))
        suffix = f' · Son aşama güncellemesi {silent} sn önce' if silent >= 30 else ''
        return f'{self.stage} · {elapsed} sn{suffix}'


def finish_label(status: str | None) -> str:
    return {
        'success': 'Tamamlandı',
        'partial': 'Kısmi tamamlandı (hatalar var)',
        'failed': 'Başarısız',
        'stopped_partial': 'Durduruldu (kısmi)',
        'stopped_empty': 'Durduruldu (verisiz)',
    }.get(status, f'Beklenmeyen durum: {status}')
