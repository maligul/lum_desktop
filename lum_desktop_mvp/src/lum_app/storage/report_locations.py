"""Human-readable full paths for locally generated offline diagnostic reports."""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path


def diagnostic_report_location_lines(paths: Mapping[str, Path]) -> tuple[str, ...]:
    return (
        f'Rapor klasörü: {paths["directory"]}',
        f'Özet JSON dosyası: {paths["summary"]}',
        f'Maskeli örnek CSV dosyası: {paths["examples"]}',
        f'Tam ayrıntı (paylaşmayın): {paths["details"]}',
    )
