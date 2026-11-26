"""Free-text filters with optional on-demand localized distinct-value chooser."""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping

from time import monotonic

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox, QDialog, QHBoxLayout, QLabel, QListWidget, QLineEdit,
    QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from lum_app.storage.filter_localization import display_filter_value
from lum_app.storage.query import ColumnInfo, FilterSpec

OPERATOR_LABELS = {
    'contains': 'İçerir',
    'equals': 'Eşittir',
    'not_equals': 'Eşit değildir',
    'greater': 'Büyüktür',
    'greater_equal': 'Büyük/eşit',
    'less': 'Küçüktür',
    'less_equal': 'Küçük/eşit',
    'between': 'Arasında',
    'in': 'Listede (virgülle)',
    'is_null': 'Boş',
    'not_null': 'Boş değil',
}


class FilterSuggestionDialog(QDialog):
    """Non-modal picker. Original Python values never enter Qt's text variants."""

    search_requested = Signal(str)
    value_selected = Signal(object, str)
    cancel_requested = Signal()

    def __init__(self, initial_search: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle('Değerleri Bul ve Seç')
        self.resize(520, 460)
        self.search_edit = QLineEdit(initial_search)
        self.search_edit.setPlaceholderText('Arama yazın (örn. 01.10.2026)')
        self.search_button = QPushButton('Ara')
        self.results = QListWidget()
        self.status = QLabel('Sonuçlar hazırlanıyor…')
        self.status.setWordWrap(True)
        self.choose_button = QPushButton('Seçili Değeri Filtreye Aktar')
        self.cancel_button = QPushButton('İptal')
        self.cancel_button.setToolTip('Süren aramayı durdurur')
        self.cancel_button.setEnabled(False)
        self.elapsed_timer = QTimer(self)
        self.elapsed_timer.setInterval(1000)
        self.elapsed_timer.timeout.connect(self._tick)
        self._busy_started = 0.0
        self._raw_values: list[object] = []
        self._display_labels: list[str] = []

        toolbar = QHBoxLayout()
        toolbar.addWidget(self.search_edit, 1)
        toolbar.addWidget(self.search_button)
        toolbar.addWidget(self.cancel_button)
        body = QVBoxLayout(self)
        hint = QLabel(
            'En fazla 100 farklı değer listelenir. Listeye girmeyen değerleri '
            'filtre alanına elle yazabilirsiniz.'
        )
        hint.setWordWrap(True)
        body.addWidget(hint)
        body.addLayout(toolbar)
        body.addWidget(self.results, 1)
        body.addWidget(self.status)
        body.addWidget(self.choose_button)
        self.search_button.clicked.connect(self._request)
        self.search_edit.returnPressed.connect(self._request)
        self.choose_button.clicked.connect(self._choose)
        self.cancel_button.clicked.connect(self._cancel)
        self.results.itemDoubleClicked.connect(lambda _item: self._choose())

    def _request(self) -> None:
        self.set_busy()
        self.search_requested.emit(self.search_edit.text().strip())

    def set_busy(self) -> None:
        self.search_button.setEnabled(False)
        self.search_edit.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self._busy_started = monotonic()
        self.elapsed_timer.start()
        self.status.setText('Seçili veri setinde aranıyor… 0 sn')

    def is_busy(self) -> bool:
        return self.elapsed_timer.isActive()

    def _tick(self) -> None:
        elapsed = monotonic() - self._busy_started
        self.status.setText(f'Seçili veri setinde aranıyor… {elapsed:.0f} sn '
                            '(büyük veri setlerinde uzun sürebilir; İptal ile durdurabilirsiniz)')

    def _idle(self) -> None:
        self.elapsed_timer.stop()
        self.cancel_button.setEnabled(False)
        self.search_button.setEnabled(True)
        self.search_edit.setEnabled(True)

    def _cancel(self) -> None:
        if not self.is_busy():
            return
        self._idle()
        self.status.setText('Arama iptal edildi.')
        self.cancel_requested.emit()

    def reject(self) -> None:
        # Closing the window (X / Esc) while searching stops the query too.
        self._cancel()
        super().reject()

    def set_error(self, text: str) -> None:
        self._idle()
        self.search_button.setEnabled(True)
        self.search_edit.setEnabled(True)
        self.status.setText('Değer listesi alınamadı: ' + text)

    def set_values(self, values: tuple[object, ...], column: str, dtype: str) -> None:
        self._idle()
        self._raw_values = list(values)
        labels = [display_filter_value(value, column, dtype) for value in values]
        duplicates = {label for label, count in Counter(labels).items() if count > 1}
        self._display_labels = labels
        self.results.clear()
        for value, label in zip(values, labels):
            # Same minute may contain different seconds. Display original as disambiguator.
            visible = f'{label}  [{value}]' if label in duplicates else label
            self.results.addItem(visible)
            self.results.item(self.results.count() - 1).setToolTip(str(value))
        self.search_button.setEnabled(True)
        self.search_edit.setEnabled(True)
        self.status.setText(
            f'{len(values)} farklı değer'
            + (' (ilk 100 sonuç; daraltmak için arayın)' if len(values) == 100 else '')
        )

    def _choose(self) -> None:
        row = self.results.currentRow()
        if row < 0 or row >= len(self._raw_values):
            return
        self.value_selected.emit(self._raw_values[row], self._display_labels[row])
        self.accept()


class FilterWidget(QWidget):
    filters_changed = Signal()
    suggestions_requested = Signal(str, str)
    suggestions_cancelled = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.column_combo = QComboBox()
        self.column_combo.setMinimumWidth(210)
        self.column_combo.setEnabled(False)
        self.operator_combo = QComboBox()
        for key, label in OPERATOR_LABELS.items():
            self.operator_combo.addItem(label, key)
        self.value_edit = QLineEdit()
        self.value_edit.setPlaceholderText('Değer (örn. 01.10.2026)')
        self.suggest_button = QPushButton('Değerleri Listele')
        self.suggest_button.setToolTip(
            'Seçilen sütun için, isteğiniz üzerine en fazla 100 değer arar. '
            'Milyonlarca satır içeren kaynaklarda tarama zaman alabilir.'
        )
        self.suggest_button.setEnabled(False)
        self._suggestion_dialog: FilterSuggestionDialog | None = None
        self._selected_raw: object | None = None
        self._selected_label: str | None = None
        self._header_labels: dict[str, str] = {}
        self.second_value_edit = QLineEdit()
        self.second_value_edit.setPlaceholderText('İkinci değer')
        self.add_button = QPushButton('Filtre Ekle')
        self.clear_button = QPushButton('Tümünü Temizle')

        editor = QHBoxLayout()
        editor.addWidget(QLabel('Sütun:'))
        editor.addWidget(self.column_combo)
        editor.addWidget(QLabel('Koşul:'))
        editor.addWidget(self.operator_combo)
        editor.addWidget(self.value_edit, 1)
        editor.addWidget(self.suggest_button)
        editor.addWidget(self.second_value_edit, 1)
        editor.addWidget(self.add_button)
        editor.addWidget(self.clear_button)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(['Sütun', 'Koşul', 'Değer', ''])
        self.table.setMaximumHeight(150)
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.setColumnWidth(0, 260)
        self.table.setColumnWidth(1, 140)
        self.table.setColumnWidth(2, 300)
        self.table.setColumnWidth(3, 70)
        overall = QVBoxLayout(self)
        overall.setContentsMargins(0, 0, 0, 0)
        overall.addLayout(editor)
        overall.addWidget(self.table)

        self.operator_combo.currentIndexChanged.connect(self._update_value_fields)
        self.column_combo.currentIndexChanged.connect(self._clear_selected_raw)
        self.value_edit.textEdited.connect(self._clear_selected_raw)
        self.suggest_button.clicked.connect(self._open_suggestions)
        self.add_button.clicked.connect(self._add_filter)
        self.clear_button.clicked.connect(self.clear)
        self._update_value_fields()

    def set_columns(self, columns: tuple[ColumnInfo, ...], *,
                    labels: Mapping[str, str] | None = None) -> None:
        current = self.column_combo.currentData()
        self._header_labels = dict(labels or {})
        self.column_combo.blockSignals(True)
        self.column_combo.clear()
        for column in columns:
            caption = self._header_labels.get(column.name, column.name)
            self.column_combo.addItem(f'{caption}  [{column.data_type}]', column.name)
            self.column_combo.setItemData(self.column_combo.count() - 1, column.name, Qt.ToolTipRole)
        if current:
            index = self.column_combo.findData(current)
            if index >= 0:
                self.column_combo.setCurrentIndex(index)
        self.column_combo.blockSignals(False)
        self.column_combo.setEnabled(bool(columns))
        self.suggest_button.setEnabled(bool(columns) and self.value_edit.isEnabled())
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is not None:
                condition = item.data(Qt.UserRole)
                if isinstance(condition, FilterSpec):
                    item.setText(self._header_labels.get(condition.column, condition.column))

    def clear_columns(self) -> None:
        self.column_combo.blockSignals(True)
        self.column_combo.clear()
        self.column_combo.blockSignals(False)
        self.column_combo.setEnabled(False)
        self.suggest_button.setEnabled(False)
        self._clear_selected_raw()
        if self._suggestion_dialog is not None:
            self._suggestion_dialog.close()
            self._suggestion_dialog = None

    def _update_value_fields(self) -> None:
        operator = self.operator_combo.currentData()
        has_value = operator not in {'is_null', 'not_null'}
        self.value_edit.setEnabled(has_value)
        self.suggest_button.setEnabled(has_value and self.column_combo.isEnabled())
        self.second_value_edit.setVisible(operator == 'between')

    def _clear_selected_raw(self, *_args) -> None:
        self._selected_raw = None
        self._selected_label = None

    def _apply_suggestion(self, raw: object, label: str) -> None:
        self.value_edit.setText(label)
        self._selected_raw = raw
        self._selected_label = label

    def _open_suggestions(self) -> None:
        column = self.column_combo.currentData()
        if not column:
            return
        if self._suggestion_dialog is not None:
            self._suggestion_dialog.close()
        dialog = FilterSuggestionDialog(self.value_edit.text().strip(), self)
        dialog.value_selected.connect(self._apply_suggestion)
        dialog.cancel_requested.connect(self.suggestions_cancelled.emit)
        dialog.search_requested.connect(
            lambda query, col=str(column): self.suggestions_requested.emit(col, query)
        )
        self._suggestion_dialog = dialog
        dialog.set_busy()
        dialog.show()
        self.suggestions_requested.emit(str(column), self.value_edit.text().strip())

    def set_suggestions(self, values: tuple[object, ...], column: str, dtype: str) -> None:
        if self._suggestion_dialog is not None and self._suggestion_dialog.isVisible():
            self._suggestion_dialog.set_values(values, column, dtype)

    def suggestions_failed(self, message: str) -> None:
        if self._suggestion_dialog is not None and self._suggestion_dialog.isVisible():
            self._suggestion_dialog.set_error(message)

    def suggestions_busy(self) -> None:
        if self._suggestion_dialog is not None and self._suggestion_dialog.isVisible():
            self._suggestion_dialog.set_busy()

    def _add_filter(self) -> None:
        column = self.column_combo.currentData()
        operator = self.operator_combo.currentData()
        if not column:
            QMessageBox.information(self, 'Filtre', 'Önce veriyi sorgulayarak sütunları yükleyin.')
            return
        if operator not in {'is_null', 'not_null'} and not self.value_edit.text().strip():
            QMessageBox.warning(self, 'Filtre', 'Filtre değeri boş olamaz.')
            return
        if operator == 'between' and not self.second_value_edit.text().strip():
            QMessageBox.warning(self, 'Filtre', 'Arasında koşulu için iki değer girin.')
            return
        original_selected = self._selected_label == self.value_edit.text()
        value = (
            (self._selected_label if operator == 'contains' else self._selected_raw)
            if original_selected else self.value_edit.text().strip()
        )
        condition = FilterSpec(
            column=str(column),
            operator=str(operator),
            value=value,
            second_value=self.second_value_edit.text().strip(),
        )
        row = self.table.rowCount()
        self.table.insertRow(row)
        heading = QTableWidgetItem(self._header_labels.get(condition.column, condition.column))
        heading.setData(Qt.UserRole, condition)
        self.table.setItem(row, 0, heading)
        self.table.setItem(row, 1, QTableWidgetItem(OPERATOR_LABELS[condition.operator]))
        label = self._selected_label if original_selected else str(value or '')
        if condition.operator == 'between':
            label += f' — {condition.second_value}'
        self.table.setItem(row, 2, QTableWidgetItem(label))
        remove = QPushButton('Sil')
        remove.clicked.connect(lambda _checked=False, button=remove: self._remove_button(button))
        self.table.setCellWidget(row, 3, remove)
        self.value_edit.clear()
        self.second_value_edit.clear()
        self._clear_selected_raw()
        self.filters_changed.emit()

    def _remove_button(self, button: QPushButton) -> None:
        for row in range(self.table.rowCount()):
            if self.table.cellWidget(row, 3) is button:
                self.table.removeRow(row)
                self.filters_changed.emit()
                return

    def filters(self) -> tuple[FilterSpec, ...]:
        result: list[FilterSpec] = []
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is not None:
                value = item.data(Qt.UserRole)
                if isinstance(value, FilterSpec):
                    result.append(value)
        return tuple(result)

    def clear(self) -> None:
        if self.table.rowCount():
            self.table.setRowCount(0)
            self.filters_changed.emit()
