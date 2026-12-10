"""Dialogs of the analysis screen (v0.1.42): formula editor, measure, templates."""
from __future__ import annotations

from collections.abc import Mapping, Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget,
)

from lum_app.analysis.formula import (
    FUNCTION_HELP, FormulaError, column_kind, compile_formula, function_names,
)
from lum_app.analysis.spec import AGGREGATIONS, Measure
from lum_app.analysis.templates import TemplateInfo
from lum_app.storage.query import ColumnInfo

KIND_LABELS = {'number': 'sayı', 'text': 'metin', 'boolean': 'doğru/yanlış', 'time': 'zaman',
               'timestamptz': 'zaman', 'date': 'tarih', 'any': 'diğer'}


class FormulaDialog(QDialog):
    """Formula editor with column/function pickers and live validation."""

    def __init__(self, columns: Sequence[ColumnInfo], labels: Mapping[str, str], *,
                 title: str, name: str | None = None, formula: str = '',
                 require_boolean: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(820, 560)
        self._columns = tuple(columns)
        self._require_boolean = require_boolean
        self.name_edit = QLineEdit(name or '')
        self.name_edit.setPlaceholderText('Yeni sütunun adı, ör. Kayıp Oranı')
        self.name_edit.setVisible(name is not None)
        self.formula_edit = QPlainTextEdit(formula)
        self.formula_edit.setPlaceholderText(
            'Ör. EĞER([Üretim] > 0; [Kayıp] / [Üretim]; 0)   ·   ayraç ;   ·   ondalık 1,5')
        self.status = QLabel()
        self.status.setWordWrap(True)

        self.column_search = QLineEdit()
        self.column_search.setPlaceholderText('Sütun ara…')
        self.column_list = QListWidget()
        for column in self._columns:
            label = labels.get(column.name) or column.name
            kind = KIND_LABELS.get(column_kind(column.data_type), '')
            item = QListWidgetItem(f'{label}  ({kind})' if label == column.name
                                   else f'{label}  [{column.name}] ({kind})')
            item.setData(Qt.UserRole, column.name)
            item.setToolTip(f'{column.name} · {column.data_type}')
            self.column_list.addItem(item)
        self.function_list = QListWidget()
        for fn in function_names():
            item = QListWidgetItem(fn)
            item.setToolTip(FUNCTION_HELP.get(fn, fn))
            self.function_list.addItem(item)
        self.function_help = QLabel('Bir işlev seçin; çift tıklayınca formüle eklenir.')
        self.function_help.setWordWrap(True)

        left = QVBoxLayout()
        left.addWidget(QLabel('Sütunlar (çift tık: ekle)'))
        left.addWidget(self.column_search)
        left.addWidget(self.column_list, 1)
        right = QVBoxLayout()
        right.addWidget(QLabel('İşlevler (çift tık: ekle)'))
        right.addWidget(self.function_list, 1)
        right.addWidget(self.function_help)
        pickers = QHBoxLayout()
        pickers.addLayout(left, 3)
        pickers.addLayout(right, 2)

        self.validate_button = QPushButton('Doğrula')
        buttons = QDialogButtonBox()
        self.ok_button = buttons.addButton('Tamam', QDialogButtonBox.AcceptRole)
        buttons.addButton('Vazgeç', QDialogButtonBox.RejectRole)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)

        body = QVBoxLayout(self)
        if name is not None:
            form = QFormLayout()
            form.addRow('Sütun adı:', self.name_edit)
            body.addLayout(form)
        body.addWidget(QLabel('Formül:'))
        body.addWidget(self.formula_edit, 1)
        row = QHBoxLayout()
        row.addWidget(self.validate_button)
        row.addWidget(self.status, 1)
        body.addLayout(row)
        body.addLayout(pickers, 2)
        body.addWidget(buttons)

        self.column_list.itemDoubleClicked.connect(self._insert_column)
        self.function_list.itemDoubleClicked.connect(self._insert_function)
        self.function_list.currentItemChanged.connect(self._show_help)
        self.column_search.textChanged.connect(self._filter_columns)
        self.validate_button.clicked.connect(self.validate)

    def name(self) -> str:
        return self.name_edit.text().strip()

    def formula(self) -> str:
        return self.formula_edit.toPlainText().strip()

    def _insert(self, text: str) -> None:
        cursor = self.formula_edit.textCursor()
        cursor.insertText(text)
        self.formula_edit.setFocus()

    def _insert_column(self, item: QListWidgetItem) -> None:
        raw = str(item.data(Qt.UserRole)).replace(']', ']]')
        self._insert(f'[{raw}]')

    def _insert_function(self, item: QListWidgetItem) -> None:
        self._insert(f'{item.text()}(')

    def _show_help(self, item, _previous=None) -> None:
        if item is not None:
            self.function_help.setText(FUNCTION_HELP.get(item.text(), item.text()))

    def _filter_columns(self, text: str) -> None:
        needle = text.strip().casefold()
        for row in range(self.column_list.count()):
            item = self.column_list.item(row)
            item.setHidden(bool(needle) and needle not in f'{item.text()} {item.toolTip()}'.casefold())

    def validate(self) -> bool:
        try:
            compiled = compile_formula(self.formula(), self._columns)
        except FormulaError as exc:
            self.status.setText(f'⚠ {exc}')
            return False
        if self._require_boolean and compiled.type != 'boolean':
            self.status.setText('⚠ Filtre bir koşul olmalı (ör. [Üretim] > 0)')
            return False
        extra = ' · grup/pencere işlevi içerir' if compiled.uses_window else ''
        self.status.setText(f'✓ Geçerli · sonuç türü: {KIND_LABELS.get(compiled.type, compiled.type)}{extra}')
        return True

    def _accept(self) -> None:
        if self.name_edit.isVisible() and not self.name():
            self.status.setText('⚠ Sütun adı boş olamaz')
            return
        if self.formula() or not self._require_boolean:
            if not self.validate():
                return
        self.accept()


class MeasureDialog(QDialog):
    """Pick a column and how to summarise it; warns where summing is not meaningful."""

    def __init__(self, columns: Sequence[ColumnInfo], labels: Mapping[str, str],
                 metadata: Mapping[str, Mapping[str, str]], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle('Ölçü Ekle')
        self._metadata = metadata
        self.column_combo = QComboBox()
        self.column_combo.addItem('(Satır sayısı)', '')
        for column in columns:
            self.column_combo.addItem(labels.get(column.name) or column.name, column.name)
        self.aggregation_combo = QComboBox()
        for key, label in AGGREGATIONS.items():
            if key != 'rows':
                self.aggregation_combo.addItem(label, key)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText('Boş bırakılırsa otomatik ad')
        self.warning = QLabel()
        self.warning.setWordWrap(True)
        form = QFormLayout()
        form.addRow('Sütun:', self.column_combo)
        form.addRow('İşlem:', self.aggregation_combo)
        form.addRow('Ad:', self.name_edit)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        body = QVBoxLayout(self)
        body.addLayout(form)
        body.addWidget(self.warning)
        body.addWidget(buttons)
        self.column_combo.currentIndexChanged.connect(self._column_changed)
        self.aggregation_combo.currentIndexChanged.connect(self._update_warning)
        self._column_changed()

    def _column_changed(self, *_args) -> None:
        column = self.column_combo.currentData()
        self.aggregation_combo.setEnabled(bool(column))
        default = (self._metadata.get(column or '', {}) or {}).get('default_aggregation', '')
        mapped = {'distinct_count': 'count_distinct'}.get(default, default)
        index = self.aggregation_combo.findData(mapped)
        if index >= 0:
            self.aggregation_combo.setCurrentIndex(index)
        self._update_warning()

    def _update_warning(self, *_args) -> None:
        record = self._metadata.get(self.column_combo.currentData() or '', {}) or {}
        semantic = record.get('semantic_type', '')
        aggregation = self.aggregation_combo.currentData()
        text = ''
        if aggregation == 'sum' and semantic in ('power', 'price', 'ratio'):
            text = (f'⚠ Sütun sözlüğünde bu sütun "{semantic}" olarak işaretli; toplamı anlamlı '
                    'olmayabilir (güç/fiyat/oran). Ortalama, min. veya maks. düşünün.')
        elif aggregation == 'sum' and record.get('default_aggregation') == 'none':
            text = '⚠ Sütun sözlüğünde bu sütun için toplama önerilmiyor.'
        self.warning.setText(text)

    def measure(self) -> Measure:
        column = self.column_combo.currentData() or ''
        if not column:
            return Measure('', 'rows', self.name_edit.text().strip())
        return Measure(column, self.aggregation_combo.currentData(), self.name_edit.text().strip())


class SaveAnalysisDialog(QDialog):
    def __init__(self, name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle('Analizi Kaydet')
        self.name_edit = QLineEdit(name)
        self.shared_check = QCheckBox('Ortak klasörde paylaş (herkes görür; yalnız siz değiştirebilirsiniz)')
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form = QFormLayout()
        form.addRow('Analiz adı:', self.name_edit)
        body = QVBoxLayout(self)
        body.addLayout(form)
        body.addWidget(self.shared_check)
        body.addWidget(QLabel('Yalnız tanım (kaynak, formüller, özet) kaydedilir; veri kaydedilmez.'))
        body.addWidget(buttons)


class OpenAnalysisDialog(QDialog):
    def __init__(self, templates: Sequence[TemplateInfo], user: str,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle('Analiz Aç')
        self.resize(520, 380)
        self.delete_requested: TemplateInfo | None = None
        self.list = QListWidget()
        for template in templates:
            scope = f'Paylaşılan · {template.owner}' if template.shared else 'Kişisel'
            item = QListWidgetItem(f'{template.name}   ({scope})')
            item.setData(Qt.UserRole, template)
            self.list.addItem(item)
        self.open_button = QPushButton('Aç')
        self.delete_button = QPushButton('Sil')
        cancel = QPushButton('Vazgeç')
        row = QHBoxLayout()
        row.addWidget(self.delete_button)
        row.addStretch(1)
        row.addWidget(self.open_button)
        row.addWidget(cancel)
        body = QVBoxLayout(self)
        body.addWidget(self.list, 1)
        body.addLayout(row)
        self.open_button.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        self.delete_button.clicked.connect(self._delete)
        self.list.itemDoubleClicked.connect(lambda _item: self.accept())
        self._user = user
        if self.list.count():
            self.list.setCurrentRow(0)

    def selected(self) -> TemplateInfo | None:
        item = self.list.currentItem()
        return item.data(Qt.UserRole) if item else None

    def _delete(self) -> None:
        self.delete_requested = self.selected()
        if self.delete_requested is not None:
            self.done(2)


# --------------------------------------------------------------- v0.1.43
from PySide6.QtWidgets import QHeaderView, QRadioButton, QTableWidget  # noqa: E402

from lum_app.analysis.formula import column_kind as _kind  # noqa: E402
from lum_app.analysis.spec import (  # noqa: E402
    JOIN_KINDS, KEY_RULES, JoinStep, KeyPair, SourceSpec, TableSpec,
)


class TableDialog(QDialog):
    """One analysis table: a short name, a source and its periods."""

    def __init__(self, options: Sequence, periods_for, table: TableSpec | None,
                 suggested_alias: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle('Tablo')
        self.resize(560, 460)
        self._periods_for = periods_for
        self.alias_edit = QLineEdit(table.alias if table else suggested_alias)
        self.alias_edit.setPlaceholderText('Kısa ad, ör. Özet, Sayaç, Ekim')
        self.source_combo = QComboBox()
        self.source_combo.addItem('— Kaynak seçin —', None)
        for option in options:
            self.source_combo.addItem(option.label, f'{option.kind}|{option.group}|{option.dataset}')
        self.period_list = QListWidget()
        all_button, none_button = QPushButton('Tümünü Seç'), QPushButton('Temizle')
        form = QFormLayout()
        form.addRow('Tablo adı:', self.alias_edit)
        form.addRow('Kaynak:', self.source_combo)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        self.status = QLabel()
        row = QHBoxLayout()
        row.addWidget(all_button)
        row.addWidget(none_button)
        row.addStretch(1)
        body = QVBoxLayout(self)
        body.addLayout(form)
        body.addWidget(QLabel('Dönemler (birden çok seçilirse alt alta eklenir):'))
        body.addWidget(self.period_list, 1)
        body.addLayout(row)
        body.addWidget(self.status)
        body.addWidget(buttons)
        self.source_combo.currentIndexChanged.connect(lambda _i: self._fill([]))
        all_button.clicked.connect(lambda: self._check(True))
        none_button.clicked.connect(lambda: self._check(False))
        if table is not None:
            key = f'{table.source.kind}|{table.source.group}|{table.source.dataset}'
            self.source_combo.blockSignals(True)
            self.source_combo.setCurrentIndex(max(0, self.source_combo.findData(key)))
            self.source_combo.blockSignals(False)
            self._fill(list(table.source.periods))
        else:
            self._fill([])

    def _fill(self, wanted: list[str]) -> None:
        self.period_list.clear()
        data = self.source_combo.currentData()
        if not data:
            return
        periods = self._periods_for(*str(data).split('|', 2))
        chosen = set(wanted) or ({periods[0]} if periods else set())
        for period in periods:
            item = QListWidgetItem(period)
            item.setData(Qt.UserRole, period)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if period in chosen else Qt.Unchecked)
            self.period_list.addItem(item)

    def _check(self, state: bool) -> None:
        for row in range(self.period_list.count()):
            self.period_list.item(row).setCheckState(Qt.Checked if state else Qt.Unchecked)

    def table(self) -> TableSpec:
        data = self.source_combo.currentData()
        kind, group, dataset = str(data).split('|', 2) if data else ('', '', '')
        periods = tuple(self.period_list.item(r).data(Qt.UserRole) for r in range(self.period_list.count())
                        if self.period_list.item(r).checkState() == Qt.Checked)
        return TableSpec(self.alias_edit.text().strip(), SourceSpec(kind, group, dataset, periods))

    def _accept(self) -> None:
        table = self.table()
        if not table.alias or any(ch in table.alias for ch in '.[]'):
            self.status.setText('⚠ Tablo adı boş olamaz; . [ ] kullanılamaz.')
            return
        if not table.source.kind or not table.source.periods:
            self.status.setText('⚠ Kaynak ve en az bir dönem seçin.')
            return
        self.accept()


def suggest_rule(left: ColumnInfo, right: ColumnInfo) -> str:
    kinds = {_kind(left.data_type), _kind(right.data_type)}
    names = f'{left.name} {right.name}'.lower()
    if any(word in names for word in ('date', 'tarih', 'time', 'saat')):
        return 'hour'
    if 'number' in kinds and kinds != {'number'}:
        return 'number'
    if kinds == {'text'}:
        return 'text'
    return 'raw'


class JoinDialog(QDialog):
    """Join (or stack) one more table onto the current result."""

    def __init__(self, left_columns: Sequence[ColumnInfo], tables: Mapping[str, Sequence[ColumnInfo]],
                 step: JoinStep | None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle('Birleştirme')
        self.resize(760, 480)
        self._left = tuple(left_columns)
        self._tables = dict(tables)
        self.right_combo = QComboBox()
        for alias in self._tables:
            self.right_combo.addItem(alias, alias)
        self.how_combo = QComboBox()
        for key, label in JOIN_KINDS.items():
            self.how_combo.addItem(label, key)
        self.keys = QTableWidget(0, 3)
        self.keys.setHorizontalHeaderLabels(['Sol sütun (mevcut sonuç)', 'Sağ sütun', 'Eşitleme'])
        self.keys.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        add_key, remove_key = QPushButton('Anahtar Ekle'), QPushButton('Anahtarı Sil')
        self.allow_check = QCheckBox('Tekrar eden anahtarlar satırları çoğaltsa da devam et')
        self.status = QLabel()
        self.status.setWordWrap(True)
        form = QFormLayout()
        form.addRow('Eklenecek tablo:', self.right_combo)
        form.addRow('Tür:', self.how_combo)
        row = QHBoxLayout()
        row.addWidget(add_key)
        row.addWidget(remove_key)
        row.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        body = QVBoxLayout(self)
        body.addLayout(form)
        body.addWidget(QLabel('Anahtarlar (hepsi aynı anda eşit olmalı). "Eşitleme" farklı biçimleri '
                              'eşitler: sayı/metin olarak saklanan numara, +03:00 / Z saat, büyük/küçük harf.'))
        body.addWidget(self.keys, 1)
        body.addLayout(row)
        body.addWidget(self.allow_check)
        body.addWidget(self.status)
        body.addWidget(buttons)
        add_key.clicked.connect(lambda: self.add_key_row())
        remove_key.clicked.connect(self._remove_key)
        self.how_combo.currentIndexChanged.connect(self._how_changed)
        self.right_combo.currentIndexChanged.connect(self._right_changed)
        if step is not None:
            self.right_combo.setCurrentIndex(max(0, self.right_combo.findData(step.right)))
            self.how_combo.setCurrentIndex(max(0, self.how_combo.findData(step.how)))
            self.allow_check.setChecked(step.allow_duplicates)
            for key in step.keys:
                self.add_key_row(key)
        self._how_changed()

    def _right_columns(self) -> tuple[ColumnInfo, ...]:
        return tuple(self._tables.get(self.right_combo.currentData(), ()))

    def add_key_row(self, key: KeyPair | None = None) -> None:
        row = self.keys.rowCount()
        self.keys.insertRow(row)
        left, right, rule = QComboBox(), QComboBox(), QComboBox()
        for column in self._left:
            left.addItem(column.name, column.name)
        for column in self._right_columns():
            right.addItem(column.name, column.name)
        for value, label in KEY_RULES.items():
            rule.addItem(label, value)
        if key is not None:
            left.setCurrentIndex(max(0, left.findData(key.left)))
            right.setCurrentIndex(max(0, right.findData(key.right)))
            rule.setCurrentIndex(max(0, rule.findData(key.rule)))
        else:
            # Pre-select a same-named column on the right, then suggest a rule.
            def sync(*_args):
                l_name = left.currentData() or ''
                short = l_name.split('.', 1)[-1]
                index = right.findData(short)
                if index >= 0 and right.currentData() != short:
                    right.setCurrentIndex(index)
                self._suggest(row)
            left.currentIndexChanged.connect(sync)
            right.currentIndexChanged.connect(lambda *_a: self._suggest(row))
            sync()
        self.keys.setCellWidget(row, 0, left)
        self.keys.setCellWidget(row, 1, right)
        self.keys.setCellWidget(row, 2, rule)
        if key is None:
            self._suggest(row)

    def _suggest(self, row: int) -> None:
        widgets = [self.keys.cellWidget(row, c) for c in range(3)]
        if None in widgets:
            return
        left = next((c for c in self._left if c.name == widgets[0].currentData()), None)
        right = next((c for c in self._right_columns() if c.name == widgets[1].currentData()), None)
        if left and right:
            widgets[2].setCurrentIndex(max(0, widgets[2].findData(suggest_rule(left, right))))

    def _remove_key(self) -> None:
        row = self.keys.currentRow()
        if row < 0:
            row = self.keys.rowCount() - 1
        if row >= 0:
            self.keys.removeRow(row)

    def _right_changed(self, *_args) -> None:
        self.keys.setRowCount(0)
        self._how_changed()

    def _how_changed(self, *_args) -> None:
        union = self.how_combo.currentData() == 'union'
        self.keys.setEnabled(not union)
        self.allow_check.setEnabled(not union)
        if not union and self.keys.rowCount() == 0 and self._left and self._right_columns():
            self.add_key_row()

    def step(self) -> JoinStep:
        how = self.how_combo.currentData()
        keys = []
        if how != 'union':
            for row in range(self.keys.rowCount()):
                left, right, rule = (self.keys.cellWidget(row, c) for c in range(3))
                keys.append(KeyPair(left.currentData(), right.currentData(), rule.currentData()))
        return JoinStep(self.right_combo.currentData(), how, keys, self.allow_check.isChecked())

    def _accept(self) -> None:
        step = self.step()
        if not step.right:
            self.status.setText('⚠ Eklenecek tablo seçin.')
            return
        if step.how != 'union' and not step.keys:
            self.status.setText('⚠ En az bir anahtar ekleyin.')
            return
        self.accept()


class PublishDialog(QDialog):
    """Ortak klasöre yayınla: yayin/<Konu>/<Ad>.csv|.parquet (+ .json)."""

    def __init__(self, topics: Sequence[str], name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle('Ortak Klasöre Yayınla')
        self.topic_combo = QComboBox()
        self.topic_combo.setEditable(True)
        self.topic_combo.addItems(list(topics))
        self.topic_combo.setCurrentText(topics[0] if topics else 'Genel')
        self.name_edit = QLineEdit(name or 'LUM analiz')
        self.format_combo = QComboBox()
        self.format_combo.addItem('CSV (Oracle DV / Excel / her araç)', 'csv')
        self.format_combo.addItem('Parquet (büyük veri, Python/ML)', 'parquet')
        self.stable_radio = QRadioButton('Sabit adla güncelle (DV aynı dosyayı yeniler)')
        self.dated_radio = QRadioButton('Tarihli yeni kopya')
        self.stable_radio.setChecked(True)
        form = QFormLayout()
        form.addRow('Konu (klasör):', self.topic_combo)
        form.addRow('Dosya adı:', self.name_edit)
        form.addRow('Biçim:', self.format_combo)
        info = QLabel('Sonuç, tablodaki filtreler ve görünür sütunlarla ortak klasörde '
                      '"yayin\\<Konu>\\" altına yazılır; yanına analiz tanımını içeren bir .json konur. '
                      'DV için özet sonuçlar önerilir (saatlik ham veri çok büyük olabilir).')
        info.setWordWrap(True)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        body = QVBoxLayout(self)
        body.addLayout(form)
        body.addWidget(self.stable_radio)
        body.addWidget(self.dated_radio)
        body.addWidget(info)
        body.addWidget(buttons)
