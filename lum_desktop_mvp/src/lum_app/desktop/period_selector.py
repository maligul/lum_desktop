"""Turkish month selectors; raw YYYY-MM remains the stored Qt item data."""
from __future__ import annotations

from collections.abc import Iterable

from PySide6.QtCore import QPoint, Qt, QDate, QLocale
from PySide6.QtWidgets import (
    QAbstractSpinBox, QCalendarWidget, QComboBox, QDateEdit,
    QFrame, QVBoxLayout,
)

from lum_app.temporal import format_period_label


def populate_periods(
    combo: QComboBox, periods: Iterable[str], *, selected: str | None = None
) -> None:
    """Rebuild a month list without exposing formatted text as an API parameter."""
    if selected is None:
        selected = combo.currentData()
    combo.blockSignals(True)
    try:
        combo.clear()
        for period in periods:
            value = str(period)
            combo.addItem(format_period_label(value), value)
            combo.setItemData(combo.count() - 1, value, Qt.ToolTipRole)
        if selected:
            index = combo.findData(str(selected))
            if index >= 0:
                combo.setCurrentIndex(index)
        combo.setMinimumWidth(135)
        combo.setToolTip('Dönem seçin. Görünüm Türkçedir; kayıtlardaki dönem değişmez.')
    finally:
        combo.blockSignals(False)


class PeriodDateEdit(QDateEdit):
    """Read-only date field whose *whole surface* opens an anchored calendar."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        locale = QLocale(QLocale.Turkish, QLocale.Turkey)
        self.setLocale(locale)
        self.setDisplayFormat('dd.MM.yyyy')
        self.setCalendarPopup(True)
        self.setCalendarWidget(QCalendarWidget(self))
        self.calendarWidget().setLocale(locale)
        self.setReadOnly(True)
        self.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.setMinimumWidth(195)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip('Takvimi açmak için tarih alanının herhangi bir yerine tıklayın.')
        self.setStyleSheet(
            'QDateEdit {border: 1px solid #b6c8d6; border-radius: 7px; '
            'background: white; padding: 8px 10px; font-weight: 600;}'
            'QDateEdit:hover {border-color: #1f6f9f; background: #f3f9fd;}'
        )

        self.popup = QFrame(self, Qt.Popup)
        self.popup.setObjectName('lumPeriodPopup')
        self.popup.setStyleSheet(
            'QFrame#lumPeriodPopup {border: 1px solid #b6c8d6; background: white;}'
        )
        layout = QVBoxLayout(self.popup)
        layout.setContentsMargins(6, 6, 6, 6)
        self.calendar = QCalendarWidget(self.popup)
        self.calendar.setLocale(locale)
        self.calendar.setFirstDayOfWeek(Qt.Monday)
        self.calendar.setGridVisible(True)
        layout.addWidget(self.calendar)
        self.calendar.clicked.connect(self._date_picked)
        self.dateChanged.connect(self.calendar.setSelectedDate)

    def open_calendar(self) -> None:
        self.calendar.setSelectedDate(self.date())
        self.calendar.setCurrentPage(self.date().year(), self.date().month())
        self.popup.adjustSize()
        self.popup.move(self.mapToGlobal(QPoint(0, self.height())))
        self.popup.show()
        self.popup.raise_()

    def _date_picked(self, value: QDate) -> None:
        self.setDate(value)
        self.popup.hide()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.open_calendar()
            event.accept()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space, Qt.Key_Down):
            self.open_calendar()
            event.accept()
            return
        super().keyPressEvent(event)
