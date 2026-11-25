from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from lum_app.errors import ConfigurationError

PERIOD_PATTERN = re.compile(r"^(?P<year>20\d{2})-(?P<month>0[1-9]|1[0-2])$")


def normalize_period(value: str) -> str:
    value = value.strip()
    match = PERIOD_PATTERN.fullmatch(value)
    if not match:
        raise ConfigurationError("Dönem YYYY-AA biçiminde olmalı (örnek: 2026-08).")
    return value


def period_timestamp(period: str) -> str:
    return f"{normalize_period(period)}-01T00:00:00+03:00"


@dataclass(frozen=True, slots=True)
class RootLayout:
    root: Path

    @property
    def trash(self) -> Path:
        return self.root / ".trash"

    @property
    def run_leases(self) -> Path:
        return self.locks / "read_leases"

    @property
    def data(self) -> Path:
        return self.root / "data"

    @property
    def manifests(self) -> Path:
        return self.root / "manifests"

    @property
    def run_manifests(self) -> Path:
        return self.manifests / "runs"

    @property
    def jobs(self) -> Path:
        return self.root / "jobs"

    @property
    def locks(self) -> Path:
        return self.root / "locks"

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    @property
    def exports(self) -> Path:
        return self.root / "exports"

    def run_data_dir(self, group: str, period: str, run_id: str) -> Path:
        return self.data / group / f"period={normalize_period(period)}" / f"run_id={run_id}"

    def run_manifest_path(self, run_id: str) -> Path:
        return self.run_manifests / f"{run_id}.json"

    def ensure(self) -> None:
        for directory in (
            self.data,
            self.run_manifests,
            self.locks,
            self.logs,
            self.exports,
            self.jobs / "pending",
            self.jobs / "running",
            self.jobs / "completed",
            self.jobs / "failed",
        ):
            directory.mkdir(parents=True, exist_ok=True)
