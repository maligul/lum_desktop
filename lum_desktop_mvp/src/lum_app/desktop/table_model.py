from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt

from lum_app.storage.query import PageResult
from lum_app.temporal import format_period_cell, format_temporal


def display_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (datetime, date)):
        return value.isoformat(sep=" ") if isinstance(value, datetime) else value.isoformat()
    if isinstance(value, (dict, list, tuple, set)):
        return json.dumps(value, ensure_ascii=False, default=str)
    return str(value)


class PageTableModel(QAbstractTableModel):
    def __init__(self) -> None:
        super().__init__()
        self._result: PageResult | None = None
        self._header_labels: dict[str, str] = {}

    @property
    def result(self) -> PageResult | None:
        return self._result

    def set_result(self, result: PageResult) -> None:
        self.beginResetModel()
        self._result = result
        self.endResetModel()

    def set_header_labels(self, labels: dict[str, str]) -> None:
        self._header_labels = dict(labels)
        if self._result and self._result.columns:
            self.headerDataChanged.emit(Qt.Horizontal, 0, len(self._result.columns) - 1)

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid() or self._result is None:
            return 0
        return len(self._result.rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid() or self._result is None:
            return 0
        return len(self._result.columns)

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole) -> Any:
        if not index.isValid() or self._result is None:
            return None
        value = self._result.rows[index.row()][index.column()]
        column = self._result.columns[index.column()]
        if role == Qt.DisplayRole:
            formatted = format_temporal(
                value, column_name=column.name, data_type=column.data_type
            )
            if formatted is not None:
                return formatted
            month_label = format_period_cell(value, column.name)
            return month_label if month_label is not None else display_value(value)
        if role == Qt.ToolTipRole:
            return display_value(value)
        if role == Qt.UserRole:
            return value
        if role == Qt.TextAlignmentRole and isinstance(value, (int, float)):
            return int(Qt.AlignRight | Qt.AlignVCenter)
        return None

    def headerData(
        self, section: int, orientation: Qt.Orientation, role: int = Qt.DisplayRole
    ) -> Any:
        if self._result is None:
            return None
        if orientation == Qt.Horizontal and 0 <= section < len(self._result.columns):
            raw = self._result.columns[section].name
            if role == Qt.DisplayRole:
                return self._header_labels.get(raw, raw)
            if role == Qt.ToolTipRole:
                return raw
        if orientation == Qt.Vertical and role == Qt.DisplayRole:
            return self._result.offset + section + 1
        return None
