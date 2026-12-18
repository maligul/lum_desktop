"""Widgets of the v0.1.47 analysis workspace: field tree, shelves, dialogs."""
from __future__ import annotations

import json
from typing import Callable

from PySide6.QtCore import QMimeData, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit,
    QListView, QListWidget, QPlainTextEdit, QTreeWidget, QVBoxLayout,
)

from lum_app.analysis.formula import FUNCTION_HELP
from lum_app.analysis.workspace.report import Calc, FieldRef

MIME = 'application/x-lum-field'
REF_ROLE = Qt.UserRole + 1

OP_LABELS = {
    'eq': 'eşittir', 'ne': 'eşit değil', 'in': 'şunlardan biri', 'not_in': 'şunlardan biri değil',
    'contains': 'içerir', 'gt': 'büyüktür', 'ge': 'büyük veya eşit', 'lt': 'küçüktür',
    'le': 'küçük veya eşit', 'between': 'arasında', 'empty': 'boş', 'not_empty': 'dolu',
}
NO_VALUE_OPS = ('empty', 'not_empty')


def ref_to_text(ref: FieldRef) -> str:
    return json.dumps(ref.to_dict(), ensure_ascii=False)


def ref_from_text(text: str) -> FieldRef:
    return FieldRef.from_dict(json.loads(text))


class FieldTree(QTreeWidget):
    """Field list; items carry a FieldRef (JSON) and can be dragged to a shelf."""

    def __init__(self) -> None:
        super().__init__()
        self.setHeaderHidden(True)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragOnly)
        self.setSelectionMode(QAbstractItemView.SingleSelection)

    def mimeData(self, items):  # noqa: N802 (Qt override)
        data = QMimeData()
        refs = [item.data(0, REF_ROLE) for item in items if item.data(0, REF_ROLE)]
        if refs:
            data.setData(MIME, refs[0].encode('utf-8'))
        return data

    def mimeTypes(self):  # noqa: N802
        return [MIME]


class Shelf(QListWidget):
    """One shelf (Satırlar / Sütunlar / Değerler / Filtre) shown as a row of chips."""

    def __init__(self, name: str, on_drop: Callable[[str, FieldRef], None]) -> None:
        super().__init__()
        self.name = name
        self._on_drop = on_drop
        self.setFlow(QListView.LeftToRight)
        self.setWrapping(True)
        self.setSpacing(3)
        self.setFixedHeight(34)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DropOnly)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.setStyleSheet('QListWidget::item { border: 1px solid #9aa7b8; border-radius: 6px; '
                           'padding: 1px 6px; background: #eef3f8; }')

    def dragEnterEvent(self, event):  # noqa: N802
        if event.mimeData().hasFormat(MIME):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):  # noqa: N802
        if event.mimeData().hasFormat(MIME):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):  # noqa: N802
        if not event.mimeData().hasFormat(MIME):
            event.ignore()
            return
        ref = ref_from_text(bytes(event.mimeData().data(MIME)).decode('utf-8'))
        event.acceptProposedAction()
        self._on_drop(self.name, ref)


def _buttons(dialog: QDialog) -> QDialogButtonBox:
    box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    box.accepted.connect(dialog.accept)
    box.rejected.connect(dialog.reject)
    return box


def split_values(text: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in text.split(',') if part.strip())


class FilterDialog(QDialog):
    """Operation + comma-separated values for one field (or value column)."""

    def __init__(self, title: str, ops: tuple[str, ...], parent=None, *, on_fetch=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f'Filtre: {title}')
        self.op = QComboBox()
        for op in ops:
            self.op.addItem(OP_LABELS[op], op)
        self.values = QLineEdit()
        self.values.setPlaceholderText('Değerler virgülle ayrılır; "arasında" için iki değer')
        form = QFormLayout(self)
        form.addRow('İşlem', self.op)
        form.addRow('Değer(ler)', self.values)
        if on_fetch is not None:
            from PySide6.QtWidgets import QPushButton
            self.fetch_button = QPushButton('Değerleri getir (en fazla 500)')
            self.fetch_button.clicked.connect(on_fetch)
            self.choices = QListWidget()
            self.choices.setSelectionMode(QAbstractItemView.ExtendedSelection)
            self.choices.setMaximumHeight(180)
            self.choices.itemSelectionChanged.connect(self._choices_changed)
            form.addRow(self.fetch_button)
            form.addRow('Seçin', self.choices)
        form.addRow(_buttons(self))

    def set_choices(self, values) -> None:
        self.choices.clear()
        self.choices.addItems(list(values))
        self.fetch_button.setText(f'{len(values)} değer' if values else 'Değer bulunamadı')

    def _choices_changed(self) -> None:
        chosen = [item.text() for item in self.choices.selectedItems()]
        if chosen:
            self.values.setText(', '.join(chosen))
            if len(chosen) > 1 and self.op.currentData() == 'eq':
                self.op.setCurrentIndex(self.op.findData('in'))

    def result_values(self) -> tuple[str, tuple[str, ...]]:
        op = self.op.currentData()
        return op, () if op in NO_VALUE_OPS else split_values(self.values.text())


class CalcDialog(QDialog):
    """Calculated field: summary level (over values) or row level (one table)."""

    def __init__(self, tables: list[tuple[tuple[str, str], str]], value_labels: list[str],
                 parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle('Hesaplanan alan')
        self.name = QLineEdit()
        self.level = QComboBox()
        self.level.addItem('Özet düzeyi (değerler üzerinde, tablolar arası)', 'summary')
        self.level.addItem('Satır düzeyi (tek tablo, sonra toplanır)', 'row')
        self.table = QComboBox()
        for key, label in tables:
            self.table.addItem(label, key)
        self.formula = QPlainTextEdit()
        self.formula.setPlaceholderText('Örnek: [Σ Üretim] - [Σ Onaylı]   ·   EĞER([Üretim] > 0; 1; 0)')
        hint = QLabel('Değerler: ' + ', '.join(f'[{v}]' for v in value_labels) if value_labels
                      else 'Satır düzeyinde tablonun alan adlarını [Ad] biçiminde kullanın.')
        hint.setWordWrap(True)
        functions = QLabel('İşlevler: ' + ' · '.join(sorted(FUNCTION_HELP)))
        functions.setWordWrap(True)
        form = QFormLayout(self)
        form.addRow('Ad', self.name)
        form.addRow('Düzey', self.level)
        form.addRow('Tablo (satır düzeyi)', self.table)
        form.addRow('Formül', self.formula)
        form.addRow(hint)
        form.addRow(functions)
        form.addRow(_buttons(self))

    def calc(self) -> Calc:
        level = self.level.currentData()
        return Calc(self.name.text().strip(), self.formula.toPlainText().strip(), level,
                    self.table.currentData() if level == 'row' else None)


class PublishDialog(QDialog):
    def __init__(self, topics: list[str], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle('Ortak klasöre yayınla')
        self.topic = QComboBox()
        self.topic.setEditable(True)
        self.topic.addItems(topics)
        self.name = QLineEdit()
        self.fmt = QComboBox()
        self.fmt.addItem('CSV', 'csv')
        self.fmt.addItem('Parquet', 'parquet')
        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.addRow('Konu', self.topic)
        form.addRow('Dosya adı', self.name)
        form.addRow('Biçim', self.fmt)
        layout.addLayout(form)
        layout.addWidget(_buttons(self))
