"""Readable run selectors that keep their original technical IDs as item data."""
from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import TYPE_CHECKING

from lum_app.temporal import run_minute_key

if TYPE_CHECKING:
    from PySide6.QtWidgets import QComboBox
    from lum_app.storage.catalog import RunInfo


def labels_for_runs(runs: Sequence[RunInfo]) -> dict[str, str]:
    """Insert a distinctive token only when two runs share their visible minute."""
    counts = Counter(run_minute_key(run.extracted_at, run.run_id) for run in runs)
    labels: dict[str, str] = {}
    for run in runs:
        label = run.label
        if counts[run_minute_key(run.extracted_at, run.run_id)] > 1:
            label_time, separator, status = label.partition(' — ')
            suffix = run.run_id[-8:]
            label = f'{label_time} · {suffix}{separator}{status}'
        labels[run.run_id] = label
    # If two run IDs end in the same eight characters, use the complete ID
    # to keep the choices distinguishable without altering their identities.
    counter = Counter(labels.values())
    for run in runs:
        if counter[labels[run.run_id]] > 1:
            label_time, separator, status = run.label.partition(' — ')
            labels[run.run_id] = f'{label_time} · {run.run_id}{separator}{status}'
    return labels


def add_run_item(combo: QComboBox, run: RunInfo, *, label: str) -> None:
    from PySide6.QtCore import Qt

    combo.addItem(label, run.run_id)
    combo.setItemData(combo.count() - 1, run.run_id, Qt.ToolTipRole)


def copy_selected_run_id(combo: QComboBox) -> None:
    from PySide6.QtGui import QGuiApplication

    value = combo.currentData()
    if value and value not in {'__all__', '__current__'}:
        QGuiApplication.clipboard().setText(str(value))


def enable_run_id_copy_menu(combo: QComboBox) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QMenu

    if combo.property('_lum_run_copy_menu_enabled'):
        return
    combo.setProperty('_lum_run_copy_menu_enabled', True)
    combo.setContextMenuPolicy(Qt.CustomContextMenu)

    def show_menu(position):
        menu = QMenu(combo)
        action = menu.addAction('Tam Run ID kopyala')
        value = combo.currentData()
        action.setEnabled(bool(value) and value not in {'__all__', '__current__'})
        action.triggered.connect(lambda: copy_selected_run_id(combo))
        menu.exec(combo.mapToGlobal(position))

    combo.customContextMenuRequested.connect(show_menu)
