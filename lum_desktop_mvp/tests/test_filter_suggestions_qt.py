"""Qt searchable suggestions preserve original identity."""
import pytest
pytest.importorskip('PySide6')
from PySide6.QtWidgets import QApplication
from lum_app.desktop.filter_widget import FilterWidget
from lum_app.storage.query import ColumnInfo


def test_dropdown_uses_friendly_label_but_filter_value_is_original():
    app = QApplication.instance() or QApplication([])
    widget = FilterWidget()
    widget.set_columns((ColumnInfo('effectiveDate', 'VARCHAR'),))
    widget.operator_combo.setCurrentIndex(widget.operator_combo.findData('equals'))
    observed = []
    widget.suggestions_requested.connect(lambda col, term: observed.append((col, term)))
    widget._open_suggestions()
    assert observed == [('effectiveDate', '')]
    widget.set_suggestions(('2026-10-01T00:00:00+03:00',), 'effectiveDate', 'VARCHAR')
    dialog = widget._suggestion_dialog
    assert dialog.results.item(0).text() == '01.10.2026 - 00.00'
    dialog.results.setCurrentRow(0)
    dialog._choose()
    assert widget.value_edit.text() == '01.10.2026 - 00.00'
    widget._add_filter()
    assert widget.filters()[0].value == '2026-10-01T00:00:00+03:00'
    widget.close()


def test_manual_edit_invalidates_original_identity():
    app = QApplication.instance() or QApplication([])
    widget = FilterWidget()
    widget.set_columns((ColumnInfo('effectiveDate', 'VARCHAR'),))
    widget._apply_suggestion('2026-10-01T00:00:00+03:00', '01.10.2026 - 00.00')
    widget.value_edit.textEdited.emit('01.10.2026')
    widget.value_edit.setText('01.10.2026')
    widget._add_filter()
    assert widget.filters()[0].value == '01.10.2026'
    widget.close()


def test_contains_selected_datetime_uses_readable_fragment_not_str_of_raw_datetime():
    QApplication.instance() or QApplication([])
    widget = FilterWidget()
    widget.set_columns((ColumnInfo('version', 'TIMESTAMP'),))
    widget.operator_combo.setCurrentIndex(widget.operator_combo.findData('contains'))
    from datetime import datetime
    widget._apply_suggestion(datetime(2026, 10, 1, 13, 20), '01.10.2026 - 13.20')
    widget._add_filter()
    assert widget.filters()[0].value == '01.10.2026 - 13.20'
    widget.close()
