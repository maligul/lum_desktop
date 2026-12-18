"""Chart tab of the analysis workspace (v0.1.48, QtCharts).

X axis: the row dimensions (their name column when there is one); series:
every numeric value column. Capped at 500 categories and 12 series so a big
result never freezes the window.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCharts import (
    QBarCategoryAxis, QBarSeries, QBarSet, QChart, QChartView, QLineSeries, QValueAxis,
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

MAX_CATEGORIES = 500
MAX_SERIES = 12


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class ChartView(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.kind = 'bar'
        self.message = ''
        self._series: list[str] = []
        self._categories: list[str] = []
        self.chart = QChart()
        self.chart.legend().setAlignment(Qt.AlignBottom)
        self.view = QChartView(self.chart)
        self.view.setRenderHint(QPainter.Antialiasing)
        self.note = QLabel('')
        self.note.setStyleSheet('color: #9a5b00;')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.note)
        layout.addWidget(self.view, 1)

    def series_names(self) -> list[str]:
        return list(self._series)

    def categories(self) -> list[str]:
        return list(self._categories)

    def clear(self) -> None:
        self.chart.removeAllSeries()
        for axis in list(self.chart.axes()):
            self.chart.removeAxis(axis)
        self._series, self._categories = [], []

    def show_result(self, columns, rows, *, kind: str, dims: int) -> None:
        self.clear()
        self.kind = kind
        columns = list(columns)
        dim_columns: list[int] = []
        shown: list[int] = []
        index = 0
        for _ in range(dims):
            if index >= len(columns):
                break
            dim_columns.append(index)
            if index + 1 < len(columns) and columns[index + 1] == f'{columns[index]} adı':
                shown.append(index + 1)
                dim_columns.append(index + 1)
                index += 2
            else:
                shown.append(index)
                index += 1
        values = [i for i in range(len(columns)) if i not in dim_columns
                  and any(_is_number(row[i]) for row in rows)]
        notes: list[str] = []
        if not values:
            self._set_note('Grafik için sayısal değer yok')
            return
        if len(values) > MAX_SERIES:
            notes.append(f'ilk {MAX_SERIES} seri gösteriliyor')
            values = values[:MAX_SERIES]
        if len(rows) > MAX_CATEGORIES:
            notes.insert(0, f'Grafikte ilk {MAX_CATEGORIES} değer gösteriliyor')
            rows = rows[:MAX_CATEGORIES]
        if dims == 0:
            self._categories = ['Toplam'] * min(len(rows), 1)
            rows = rows[:1]
        else:
            self._categories = [' · '.join('' if row[i] is None else str(row[i]) for i in shown)
                                for row in rows]
        axis_x = QBarCategoryAxis()
        axis_x.append(self._categories)
        axis_y = QValueAxis()
        self.chart.addAxis(axis_x, Qt.AlignBottom)
        self.chart.addAxis(axis_y, Qt.AlignLeft)
        numbers = [[float(row[i]) if _is_number(row[i]) else 0.0 for row in rows] for i in values]
        low = min(0.0, min(min(n) for n in numbers))
        high = max(max(n) for n in numbers)
        axis_y.setRange(low, high if high > low else low + 1)
        if kind == 'line':
            for i, series_values in zip(values, numbers):
                line = QLineSeries()
                line.setName(columns[i])
                for x, y in enumerate(series_values):
                    line.append(x, y)
                self.chart.addSeries(line)
                line.attachAxis(axis_x)
                line.attachAxis(axis_y)
        else:
            bars = QBarSeries()
            for i, series_values in zip(values, numbers):
                bar_set = QBarSet(columns[i])
                bar_set.append(series_values)
                bars.append(bar_set)
            self.chart.addSeries(bars)
            bars.attachAxis(axis_x)
            bars.attachAxis(axis_y)
        self._series = [columns[i] for i in values]
        self._set_note(' · '.join(notes))

    def _set_note(self, text: str) -> None:
        self.message = text
        self.note.setText(text)
        self.note.setVisible(bool(text))

    def save_png(self, path: Path) -> bool:
        return self.view.grab().save(str(path), 'PNG')
