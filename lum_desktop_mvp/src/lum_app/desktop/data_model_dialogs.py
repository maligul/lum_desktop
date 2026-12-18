"""Dialogs of the Veri Modeli screen (v0.1.46)."""
from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QPlainTextEdit, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from lum_app.analysis.spec import KEY_RULES
from lum_app.storage.common_fields import CommonField, FieldPart

RULE_LABELS = {'': '(ortak alanın kuralı)', **KEY_RULES}


def _rule_combo(selected: str, *, allow_default: bool) -> QComboBox:
    combo = QComboBox()
    for rule, label in RULE_LABELS.items():
        if rule == '' and not allow_default:
            continue
        combo.addItem(label, rule)
    combo.setCurrentIndex(max(0, combo.findData(selected)))
    return combo


class BindingDialog(QDialog):
    """Bind one raw column to common fields (with part and rule) and/or mark it a label."""

    def __init__(self, column: str, bindings: list[dict[str, Any]], label_for: str,
                 fields: dict[str, CommonField], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f'Ortak alan bağları — {column}')
        self.fields = fields
        note = QLabel(
            'Bu sütun hangi ortak alanı taşıyor? Bileşik alanlarda (ör. Tesis grubu = VKN + '
            'Grup No) parçayı seçin. Kural boşsa ortak alanın kendi kuralı kullanılır.')
        note.setWordWrap(True)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(['Ortak alan', 'Parça', 'Kural'])
        self.table.horizontalHeader().setStretchLastSection(True)
        for binding in bindings:
            self.add_row(binding)
        add = QPushButton('Bağ ekle')
        remove = QPushButton('Seçili bağı kaldır')
        add.clicked.connect(lambda: self.add_row({}))
        remove.clicked.connect(lambda: self.table.removeRow(self.table.currentRow()))
        self.label_combo = QComboBox()
        self.label_combo.addItem('(etiket değil)', '')
        for key, field in sorted(fields.items(), key=lambda kv: kv[1].name):
            self.label_combo.addItem(f'{field.name} ({key})', key)
        self.label_combo.setCurrentIndex(max(0, self.label_combo.findData(label_for)))
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        row = QHBoxLayout()
        row.addWidget(add)
        row.addWidget(remove)
        row.addStretch(1)
        form = QFormLayout()
        form.addRow('Bu sütun şu ortak alanın etiketi (adı):', self.label_combo)
        layout = QVBoxLayout(self)
        layout.addWidget(note)
        layout.addWidget(self.table)
        layout.addLayout(row)
        layout.addLayout(form)
        layout.addWidget(buttons)
        self.resize(640, 360)

    def add_row(self, binding: dict[str, Any]) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        field_combo = QComboBox()
        for key, field in sorted(self.fields.items(), key=lambda kv: kv[1].name):
            field_combo.addItem(f'{field.name} ({key})', key)
        field_combo.setCurrentIndex(max(0, field_combo.findData(binding.get('field', ''))))
        part = QSpinBox()
        part.setRange(0, 4)
        part.setValue(int(binding.get('part', 0)))
        part.setPrefix('parça ')
        self.table.setCellWidget(row, 0, field_combo)
        self.table.setCellWidget(row, 1, part)
        self.table.setCellWidget(row, 2, _rule_combo(binding.get('rule', ''), allow_default=True))

    def bindings(self) -> list[dict[str, Any]]:
        result = []
        for row in range(self.table.rowCount()):
            field = self.table.cellWidget(row, 0).currentData()
            part = self.table.cellWidget(row, 1).value()
            parts = len(self.fields[field].parts) if field in self.fields else 1
            result.append({'field': field, 'part': min(part, parts - 1),
                           'rule': self.table.cellWidget(row, 2).currentData() or ''})
        return result

    def label_for(self) -> str:
        return self.label_combo.currentData() or ''


class CommonFieldDialog(QDialog):
    """Create or edit a common field (one or more parts with key rules)."""

    def __init__(self, field: CommonField | None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle('Ortak alan')
        self.key_edit = QLineEdit(field.key if field else '')
        self.key_edit.setPlaceholderText('ör. city (küçük harf, rakam, _)')
        self.key_edit.setEnabled(field is None)
        self.name_edit = QLineEdit(field.name if field else '')
        self.description_edit = QLineEdit(field.description if field else '')
        self.parts = QTableWidget(0, 2)
        self.parts.setHorizontalHeaderLabels(['Parça adı', 'Kural'])
        self.parts.horizontalHeader().setStretchLastSection(True)
        for part in (field.parts if field else (FieldPart('', 'text'),)):
            self.add_part(part)
        add = QPushButton('Parça ekle (bileşik alan)')
        remove = QPushButton('Seçili parçayı kaldır')
        add.clicked.connect(lambda: self.add_part(FieldPart('', 'text')))
        remove.clicked.connect(lambda: self.parts.removeRow(self.parts.currentRow()))
        form = QFormLayout()
        form.addRow('Anahtar:', self.key_edit)
        form.addRow('Ad:', self.name_edit)
        form.addRow('Açıklama:', self.description_edit)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        row = QHBoxLayout()
        row.addWidget(add)
        row.addWidget(remove)
        row.addStretch(1)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.parts)
        layout.addLayout(row)
        layout.addWidget(buttons)
        self.resize(560, 360)

    def add_part(self, part: FieldPart) -> None:
        row = self.parts.rowCount()
        self.parts.insertRow(row)
        self.parts.setItem(row, 0, QTableWidgetItem(part.name))
        self.parts.setCellWidget(row, 1, _rule_combo(part.rule, allow_default=False))

    def field(self) -> CommonField:
        name = self.name_edit.text().strip()
        parts = []
        for row in range(self.parts.rowCount()):
            item = self.parts.item(row, 0)
            part_name = (item.text().strip() if item else '') or name
            parts.append(FieldPart(part_name, self.parts.cellWidget(row, 1).currentData()))
        return CommonField(self.key_edit.text().strip(), name, tuple(parts),
                           self.description_edit.text().strip())


class HistoryDialog(QDialog):
    """History of one column with undo of a selected change."""

    def __init__(self, column: str, records: list[dict[str, Any]],
                 undo: Callable[[int], None], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f'Değişiklik geçmişi — {column}')
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(['Revizyon', 'Kullanıcı', 'İşlem', 'Zaman'])
        self.table.horizontalHeader().setStretchLastSection(True)
        for record in reversed(records):
            row = self.table.rowCount()
            self.table.insertRow(row)
            for col, value in enumerate((record['revision'], record['actor'],
                                         record['action'], record['timestamp'])):
                self.table.setItem(row, col, QTableWidgetItem(str(value)))
        undo_button = QPushButton('Seçili değişikliği geri al')
        undo_button.setToolTip('Eski kayıt silinmez; geri alma yeni bir revizyondur.')

        def run_undo() -> None:
            row = self.table.currentRow()
            if row >= 0:
                undo(int(self.table.item(row, 0).text()))
                self.accept()

        undo_button.clicked.connect(run_undo)
        close = QDialogButtonBox(QDialogButtonBox.Close)
        close.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.table)
        layout.addWidget(undo_button)
        layout.addWidget(close)
        self.resize(620, 360)


class MatchDialog(QDialog):
    """Choose a match check; the page runs it in the background."""

    def __init__(self, tables: list[tuple[str, str, str]], fields: dict[str, CommonField],
                 periods: list[str], run: Callable[[dict[str, Any]], None], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle('Eşleşme kontrolü')
        self.run_callback = run
        self.mode = QComboBox()
        self.mode.addItem('İki tablo: ortak alan değerleri tutuyor mu?', 'tables')
        self.mode.addItem('Aynı tablo: iki sütun kuralla aynı mı? (ör. EIC → Sayaç ID)', 'rule')
        self.field = QComboBox()
        for key, field in sorted(fields.items(), key=lambda kv: kv[1].name):
            self.field.addItem(f'{field.name} ({key})', key)
        self.left = QComboBox()
        self.right = QComboBox()
        for group, dataset, label in tables:
            self.left.addItem(label, (group, dataset))
            self.right.addItem(label, (group, dataset))
        self.period = QComboBox()
        self.period.setEditable(True)
        for period in periods:
            self.period.addItem(period)
        self.left_column = QLineEdit()
        self.left_column.setPlaceholderText('sol sütun, ör. eic')
        self.left_rule = _rule_combo('eic_to_meter_id', allow_default=False)
        self.right_column = QLineEdit()
        self.right_column.setPlaceholderText('sağ sütun, ör. meterId')
        self.right_rule = _rule_combo('meter_id', allow_default=False)
        self.result = QPlainTextEdit()
        self.result.setReadOnly(True)
        form = QFormLayout()
        form.addRow('Kontrol:', self.mode)
        form.addRow('Dönem:', self.period)
        form.addRow('Ortak alan:', self.field)
        form.addRow('Sol tablo:', self.left)
        form.addRow('Sağ tablo:', self.right)
        form.addRow('Sol sütun / kural:', self._pair(self.left_column, self.left_rule))
        form.addRow('Sağ sütun / kural:', self._pair(self.right_column, self.right_rule))
        start = QPushButton('Kontrol et')
        start.clicked.connect(self._start)
        close = QDialogButtonBox(QDialogButtonBox.Close)
        close.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(start)
        layout.addWidget(self.result, 1)
        layout.addWidget(close)
        self.mode.currentIndexChanged.connect(self._mode_changed)
        self._mode_changed()
        self.resize(680, 560)

    @staticmethod
    def _pair(edit, combo):
        box = QHBoxLayout()
        box.addWidget(edit, 1)
        box.addWidget(combo)
        holder = QLabel()
        holder.setLayout(box)
        holder.setMinimumHeight(34)
        return holder

    def _mode_changed(self, *_args) -> None:
        tables = self.mode.currentData() == 'tables'
        self.field.setEnabled(tables)
        self.right.setEnabled(tables)
        for widget in (self.left_column, self.left_rule, self.right_column, self.right_rule):
            widget.setEnabled(not tables)

    def _start(self) -> None:
        self.result.setPlainText('Kontrol arka planda çalışıyor…')
        self.run_callback({
            'mode': self.mode.currentData(), 'period': self.period.currentText().strip(),
            'field': self.field.currentData(), 'left': self.left.currentData(),
            'right': self.right.currentData(),
            'left_pair': (self.left_column.text().strip(), self.left_rule.currentData()),
            'right_pair': (self.right_column.text().strip(), self.right_rule.currentData()),
        })

    def show_result(self, text: str) -> None:
        self.result.setPlainText(text)


class MeterCardDialog(QDialog):
    """Card tables in priority order: checked = used, order = priority (v0.1.48)."""

    def __init__(self, tables, current, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle('Sayaç kartı tabloları')
        from PySide6.QtWidgets import QListWidget, QListWidgetItem
        self.list = QListWidget()
        order = {tuple(t): i for i, t in enumerate(current)}
        for group, dataset, label in sorted(tables, key=lambda t: order.get((t[0], t[1]), 99)):
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, (group, dataset))
            item.setCheckState(Qt.Checked if (group, dataset) in order else Qt.Unchecked)
            self.list.addItem(item)
        up, down = QPushButton('▲ Yukarı'), QPushButton('▼ Aşağı')
        up.clicked.connect(lambda: self._move(-1))
        down.clicked.connect(lambda: self._move(1))
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel('İşaretli tablolar, dönemlik sayaç bilgisini (kurum, perakende, '
                                'tesis grubu …) taşımayan tablolara verir. Üstteki önce kullanılır.'))
        layout.addWidget(self.list)
        row = QHBoxLayout()
        row.addWidget(up)
        row.addWidget(down)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addWidget(buttons)

    def _move(self, step: int) -> None:
        row = self.list.currentRow()
        target = row + step
        if row < 0 or not 0 <= target < self.list.count():
            return
        item = self.list.takeItem(row)
        self.list.insertItem(target, item)
        self.list.setCurrentRow(target)

    def tables(self) -> list[tuple[str, str]]:
        return [tuple(self.list.item(i).data(Qt.UserRole)) for i in range(self.list.count())
                if self.list.item(i).checkState() == Qt.Checked]
