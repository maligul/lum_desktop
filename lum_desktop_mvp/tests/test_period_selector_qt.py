"""Run in Windows / installed PySide6 with QT_QPA_PLATFORM=offscreen."""
import pytest
pytest.importorskip('PySide6')
pytest.importorskip('duckdb')
pytest.importorskip('pyarrow')

from PySide6.QtCore import Qt, QPoint, QDate
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox
from lum_app.desktop.period_selector import PeriodDateEdit, populate_periods


def test_month_selector_keeps_backend_code():
    QApplication.instance() or QApplication([])
    widget = QComboBox()
    populate_periods(widget, ['2026-10', '2026-09'], selected='2026-09')
    assert widget.currentText() == 'Eylül 2026'
    assert widget.currentData() == '2026-09'
    assert widget.itemData(0) == '2026-10'
    widget.close()


def test_full_date_field_opens_calendar_without_arrow_click():
    app = QApplication.instance() or QApplication([])
    picker = PeriodDateEdit()
    picker.setDate(QDate(2026, 9, 1))
    picker.show()
    app.processEvents()
    QTest.mouseClick(picker, Qt.LeftButton, pos=QPoint(picker.width() // 2, picker.height() // 2))
    app.processEvents()
    assert picker.popup.isVisible()
    assert picker.calendar.locale().name() == 'tr_TR'
    picker.calendar.clicked.emit(QDate(2026, 10, 2))
    assert picker.date() == QDate(2026, 10, 2)
    assert not picker.popup.isVisible()
    picker.close()
