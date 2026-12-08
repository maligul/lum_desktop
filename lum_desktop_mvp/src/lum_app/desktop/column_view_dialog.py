"""'Sütunları Düzenle' dialog (v0.1.41, Paket D1). Presentation only."""
from __future__ import annotations

from collections.abc import Mapping, Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QPushButton, QVBoxLayout, QWidget,
)

from lum_app.storage.column_views import ColumnView, full_order


class ColumnViewDialog(QDialog):
    """Checkbox list in display order; returns a ColumnView on accept."""

    def __init__(self, columns: Sequence[str], view: ColumnView, labels: Mapping[str, str],
                 named: Mapping[str, ColumnView], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle('Sütunları Düzenle')
        self.resize(460, 560)
        self._columns = tuple(columns)
        self._labels = dict(labels)
        self._named = dict(named)
        self._named_changes: dict[str, ColumnView | None] = {}

        info = QLabel('İşaretli sütunlar tabloda ve Excel\'de bu sırayla gösterilir. '
                      'Filtreler gizli sütunlarda da çalışır; veriler değişmez.')
        info.setWordWrap(True)
        self.search = QLineEdit()
        self.search.setPlaceholderText('Sütun ara…')
        self.list = QListWidget()
        self.list.setSelectionMode(QListWidget.SingleSelection)

        self.top_button = QPushButton('En Üste')
        self.up_button = QPushButton('Yukarı')
        self.down_button = QPushButton('Aşağı')
        self.bottom_button = QPushButton('En Alta')
        self.all_button = QPushButton('Tümünü Göster')
        self.reset_button = QPushButton('Varsayılana Dön')
        side = QVBoxLayout()
        for button in (self.top_button, self.up_button, self.down_button, self.bottom_button):
            side.addWidget(button)
        side.addSpacing(12)
        side.addWidget(self.all_button)
        side.addWidget(self.reset_button)
        side.addStretch(1)
        middle = QHBoxLayout()
        middle.addWidget(self.list, 1)
        middle.addLayout(side)

        self.saved_combo = QComboBox()
        self.load_button = QPushButton('Uygula')
        self.save_button = QPushButton('Görünüm Olarak Kaydet…')
        self.delete_button = QPushButton('Sil')
        saved = QHBoxLayout()
        saved.addWidget(QLabel('Kayıtlı görünüm:'))
        saved.addWidget(self.saved_combo, 1)
        saved.addWidget(self.load_button)
        saved.addWidget(self.delete_button)
        self._refresh_saved()

        buttons = QDialogButtonBox()
        self.ok_button = buttons.addButton('Tamam', QDialogButtonBox.AcceptRole)
        buttons.addButton('Vazgeç', QDialogButtonBox.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        body = QVBoxLayout(self)
        body.addWidget(info)
        body.addWidget(self.search)
        body.addLayout(middle, 1)
        body.addLayout(saved)
        body.addWidget(self.save_button)
        body.addWidget(buttons)

        self.top_button.clicked.connect(self.move_top)
        self.up_button.clicked.connect(lambda: self._move(-1))
        self.down_button.clicked.connect(lambda: self._move(1))
        self.bottom_button.clicked.connect(self.move_bottom)
        self.all_button.clicked.connect(self.show_all)
        self.reset_button.clicked.connect(self.reset)
        self.load_button.clicked.connect(self.load_saved)
        self.save_button.clicked.connect(self.save_as)
        self.delete_button.clicked.connect(self.delete_saved)
        self.search.textChanged.connect(self._apply_search)
        self.list.itemChanged.connect(self._update_ok)
        self._fill(view)

    # ----------------------------------------------------------- list state
    def _fill(self, view: ColumnView) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        for name in full_order(view, self._columns):
            label = self._labels.get(name) or name
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, name)
            item.setToolTip(name)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Unchecked if name in view.hidden else Qt.Checked)
            self.list.addItem(item)
        self.list.blockSignals(False)
        self._apply_search()
        self._update_ok()

    def current_view(self) -> ColumnView:
        order, hidden = [], set()
        for row in range(self.list.count()):
            item = self.list.item(row)
            name = str(item.data(Qt.UserRole))
            order.append(name)
            if item.checkState() != Qt.Checked:
                hidden.add(name)
        if tuple(order) == self._columns and not hidden:
            return ColumnView()
        return ColumnView(tuple(order), frozenset(hidden))

    def named_changes(self) -> dict[str, ColumnView | None]:
        """Saved views added (view) or deleted (None) in this dialog."""
        return dict(self._named_changes)

    def _update_ok(self, *_args) -> None:
        any_checked = any(self.list.item(r).checkState() == Qt.Checked
                          for r in range(self.list.count()))
        self.ok_button.setEnabled(any_checked)

    def _apply_search(self, *_args) -> None:
        needle = self.search.text().strip().casefold()
        for row in range(self.list.count()):
            item = self.list.item(row)
            text = f'{item.text()} {item.toolTip()}'.casefold()
            item.setHidden(bool(needle) and needle not in text)

    # ------------------------------------------------------------ actions
    def _move_to(self, target: int) -> None:
        row = self.list.currentRow()
        if row < 0:
            return
        target = max(0, min(self.list.count() - 1, target))
        if target == row:
            return
        self.list.blockSignals(True)
        item = self.list.takeItem(row)
        self.list.insertItem(target, item)
        self.list.blockSignals(False)
        self.list.setCurrentRow(target)

    def _move(self, step: int) -> None:
        self._move_to(self.list.currentRow() + step)

    def move_top(self) -> None:
        self._move_to(0)

    def move_bottom(self) -> None:
        self._move_to(self.list.count() - 1)

    def show_all(self) -> None:
        self.list.blockSignals(True)
        for row in range(self.list.count()):
            self.list.item(row).setCheckState(Qt.Checked)
        self.list.blockSignals(False)
        self._update_ok()

    def reset(self) -> None:
        self._fill(ColumnView())

    # --------------------------------------------------------- saved views
    def _refresh_saved(self) -> None:
        self.saved_combo.clear()
        for name in sorted(self._named):
            self.saved_combo.addItem(name)
        has = self.saved_combo.count() > 0
        self.load_button.setEnabled(has)
        self.delete_button.setEnabled(has)

    def load_saved(self) -> None:
        name = self.saved_combo.currentText()
        if name in self._named:
            self._fill(self._named[name])

    def save_as(self) -> None:
        name, ok = QInputDialog.getText(self, 'Görünüm Olarak Kaydet', 'Görünüm adı:')
        name = (name or '').strip()
        if not ok or not name:
            return
        view = self.current_view()
        self._named[name] = view
        self._named_changes[name] = view
        self._refresh_saved()
        self.saved_combo.setCurrentIndex(self.saved_combo.findText(name))

    def delete_saved(self) -> None:
        name = self.saved_combo.currentText()
        if name in self._named:
            del self._named[name]
            self._named_changes[name] = None
            self._refresh_saved()
