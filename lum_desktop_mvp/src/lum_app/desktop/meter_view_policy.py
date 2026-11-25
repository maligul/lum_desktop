"""Pure selection policy shared by the approved-meter table and Excel export view."""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any


_VIEWS = (
    ("approved_meter_normalized", "Normalize kayıtlar (önerilen; sayaç/dönem başına tek satır)"),
    ("approved_meter", "Ham servis kayıtları (parçalı ve tekrarlanan aralıklar)"),
)


def available_meter_views(runs: Iterable[Any]) -> tuple[tuple[str, str], ...]:
    """List existing saved datasets, with normalized before raw when available."""
    snapshots = tuple(runs)
    result: list[tuple[str, str]] = []
    for dataset, label in _VIEWS:
        count = sum(int(run.datasets.get(dataset, {}).get("rows", 0)) for run in snapshots)
        if count > 0:
            result.append((dataset, f"{label} ({count:,} satır)"))
    return tuple(result)


def select_meter_view(
    views: Iterable[tuple[str, str]],
    explicitly_selected: str | None = None,
) -> str | None:
    """Default to normalized; preserve raw only when the user explicitly chose it."""
    names = [dataset for dataset, _ in views]
    if explicitly_selected in names:
        return explicitly_selected
    return names[0] if names else None


def describe_meter_view(dataset: str | None, *, all_runs: bool = False) -> str:
    """Explain clearly whether screen 2 and Excel will use raw or normalized rows."""
    if dataset == "approved_meter":
        explanation = (
            "Ham servis kayıtları gösteriliyor: aynı sayacın parçalı ve tam dönem "
            "kayıtları ayrı satırlardır. Excel de ham kayıtları dışa aktarır. "
            "Normalize kayıtlar varsa Görünüm alanından seçin."
        )
    elif dataset == "approved_meter_normalized":
        explanation = (
            "Normalize görünüm: aynı sayaç ve dönem tek satırda gösterilir. "
            "Excel dışa aktarımı da normalize sonuçları kullanır. "
            "Ham kayıtlar için Görünüm alanından Ham servis kayıtları seçilebilir."
        )
    else:
        explanation = "Seçilen çekimde kullanılabilir onaylı sayaç kaydı bulunamadı."
    if all_runs:
        explanation += (
            " UYARI: Tüm çekimler birlikte gösteriliyor; aynı sayaç farklı çekimlerde tekrar "
            "edebilir. Çekimler arası toplam almak mükerrer sayım doğurabilir."
        )
    return explanation
