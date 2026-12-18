"""Veri Modeli screen (v0.1.46): table-wide column grid + common fields.

Replaces the one-column-at-a-time Sütun Sözlüğü form. Every file and DuckDB
operation runs in FunctionWorker threads. Edits are kept per table until one
"Kaydet" writes them all with ColumnDictionaryStore.upsert_many.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import Qt, QThreadPool, QTimer, Signal
from shiboken6 import isValid
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QHBoxLayout, QLabel, QMessageBox, QPushButton,
    QSplitter, QStackedWidget, QTableWidget, QTableWidgetItem, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

from lum_app.config import AppConfig
from lum_app.desktop.data_model_dialogs import (
    BindingDialog, CommonFieldDialog, HistoryDialog, MatchDialog, RULE_LABELS,
)
from lum_app.analysis.workspace.tables import TABLES, TableRef
from lum_app.desktop.workers import FunctionWorker
from lum_app.paths import RootLayout
from lum_app.storage.catalog import RunCatalog
from lum_app.storage.column_dictionary import (
    AGGREGATIONS, ALL_PROPERTIES, ROLES, SEMANTIC_TYPES, ColumnDictionaryConflict,
    ColumnDictionaryStore,
)
from lum_app.storage.column_discovery import fields_from_manifests
from lum_app.storage.common_fields import CommonField, CommonFieldConflict, CommonFieldStore
from lum_app.storage.dictionary_proposals import proposal_for
from lum_app.storage.match_check import match_tables, rule_agreement
from lum_app.storage.query import QueryEngine
from lum_app.storage.run_use import run_read_lease


class _GridComboBox(QComboBox):
    """Grid cell combo that ignores the mouse wheel.

    A plain QComboBox changes its value when the wheel turns over it, so
    scrolling the grid silently rewrote roles and aggregations (17.12 report).
    The ignored event goes to the grid, which scrolls instead.
    """

    def wheelEvent(self, event) -> None:  # noqa: N802 (Qt override)
        event.ignore()



ROLE_LABELS = {'': '—', 'dimension': 'Boyut', 'measure': 'Ölçü', 'time': 'Zaman',
               'text': 'Metin/Not', 'technical': 'Teknik (gizli)'}
SEMANTIC_LABELS = {'': '—', 'period': 'Dönem', 'date': 'Tarih', 'datetime': 'Tarih-saat',
                   'meter_id': 'Sayaç kimliği', 'measure': 'Miktar', 'power': 'Güç',
                   'price': 'Fiyat', 'ratio': 'Oran', 'text': 'Metin', 'number': 'Sayı'}
AGGREGATION_LABELS = {'': '—', 'none': 'Özetlenmez', 'sum': 'Toplam', 'avg': 'Ortalama',
                      'min': 'En küçük', 'max': 'En büyük', 'count': 'Satır sayısı',
                      'distinct_count': 'Farklı sayısı', 'first': 'İlk', 'last': 'Son'}
STATE_SAVED, STATE_PROPOSAL, STATE_PENDING, STATE_REMOVE, STATE_NONE = (
    'kayıtlı', 'öneri', 'değişti', 'kaldırılacak', '—')

_EMPTY_TEXT = {name: '' for name in ALL_PROPERTIES if name != 'bindings'}


def _clean(entry: dict[str, Any] | None, column: str) -> dict[str, Any]:
    base = dict(_EMPTY_TEXT, display_name=column, bindings=[])
    if entry:
        for name in ALL_PROPERTIES:
            if name in entry:
                base[name] = [dict(b) for b in entry[name]] if name == 'bindings' else str(entry[name] or '')
    if not base['display_name']:
        base['display_name'] = column
    return base


class DataModelPage(QWidget):
    dictionary_changed = Signal()

    COL = {'column': 0, 'type': 1, 'state': 2, 'display': 3, 'role': 4, 'semantic': 5,
           'aggregation': 6, 'unit': 7, 'bindings': 8, 'description': 9}
    _COMBO_PROPS = {'role': ('role', ROLE_LABELS, ROLES),
                    'semantic': ('semantic_type', SEMANTIC_LABELS, sorted(SEMANTIC_TYPES)),
                    'aggregation': ('default_aggregation', AGGREGATION_LABELS, sorted(AGGREGATIONS))}
    _TEXT_PROPS = {'display': 'display_name', 'unit': 'unit', 'description': 'description'}

    def __init__(self, config: AppConfig, layout: RootLayout) -> None:
        super().__init__()
        self.config = config
        self.layout = layout
        self.store = ColumnDictionaryStore(layout)
        self.field_store = CommonFieldStore(layout)
        self.catalog = RunCatalog(layout, cache_ttl=10.0)
        self.pool = QThreadPool.globalInstance()
        self._workers: dict[int, FunctionWorker] = {}
        self._jobs = 0
        self.snapshot: dict[str, Any] = {'schema_version': 1, 'revision': 0, 'entries': {}, 'history': []}
        self.fields_snapshot: dict[str, Any] = {'revision': 0, 'fields': {}, 'history': []}
        self.common_fields: dict[str, CommonField] = {}
        self._discovered: dict[tuple[str, str], dict[str, str]] = {}
        self._periods: dict[str, list[str]] = {}
        self._pending: dict[tuple[str, str], dict[str, dict[str, Any] | None]] = {}
        self._current: tuple[str, str] | None = None
        self._rendering = False
        self._match_dialog: MatchDialog | None = None
        self.last_match_text = ''
        self.notifications: list[tuple[str, str]] = []

        title = QLabel('Veri Modeli')
        title.setObjectName('pageTitle')
        note = QLabel(
            'Sütunların görünen adı, rolü, birimi ve ortak alanları burada tanımlanır. Yalnız ortak '
            'alan atanmış sütunlar tablolar arasında eşleştirilir; ham veri değişmez. Gri italik '
            'satırlar öneridir: "Önerileri kabul et" ile işaretleyip "Kaydet" ile yazın.')
        note.setWordWrap(True)

        self.table_tree = QTreeWidget()
        self.table_tree.setHeaderHidden(True)
        groups: dict[str, QTreeWidgetItem] = {}
        for table in TABLES:
            screen, label = table.label.split(' · ', 1)
            parent = groups.get(screen)
            if parent is None:
                parent = QTreeWidgetItem([screen])
                groups[screen] = parent
                self.table_tree.addTopLevelItem(parent)
            item = QTreeWidgetItem([label])
            item.setData(0, Qt.UserRole, (table.group, table.dataset))
            parent.addChild(item)
        self.fields_item = QTreeWidgetItem(['★ Ortak alanlar'])
        self.fields_item.setData(0, Qt.UserRole, '__fields__')
        self.table_tree.addTopLevelItem(self.fields_item)
        self.table_tree.expandAll()
        self.table_tree.itemClicked.connect(self._tree_clicked)

        self.grid = QTableWidget(0, len(self.COL))
        self.grid.setHorizontalHeaderLabels(['Ham sütun', 'Tip', 'Durum', 'Görünen ad', 'Rol',
                                             'Anlamsal tür', 'Toplama', 'Birim', 'Ortak alan',
                                             'Açıklama'])
        self.grid.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.grid.horizontalHeader().setStretchLastSection(True)
        for key, width in (('column', 190), ('type', 80), ('state', 90), ('display', 210),
                           ('role', 120), ('semantic', 120), ('aggregation', 120), ('unit', 60)):
            self.grid.setColumnWidth(self.COL[key], width)
        self.grid.setColumnWidth(self.COL['bindings'], 230)
        self.grid.setColumnWidth(self.COL['description'], 240)
        self.grid.itemChanged.connect(self._item_changed)
        self.grid.cellDoubleClicked.connect(self._cell_double_clicked)
        self.table_title = QLabel('Soldan bir tablo seçin.')
        self.accept_proposals_button = QPushButton('Önerileri kabul et')
        self.accept_proposals_button.setToolTip('Seçili satırlar; seçim yoksa tablodaki tüm öneriler.')
        self.remove_button = QPushButton('Tanımı kaldır')
        self.history_button = QPushButton('Geçmiş…')
        grid_buttons = QHBoxLayout()
        for widget in (self.accept_proposals_button, self.remove_button, self.history_button):
            grid_buttons.addWidget(widget)
        grid_buttons.addStretch(1)
        grid_page = QWidget()
        grid_layout = QVBoxLayout(grid_page)
        grid_layout.setContentsMargins(0, 0, 0, 0)
        grid_layout.addWidget(self.table_title)
        grid_layout.addWidget(self.grid, 1)
        grid_layout.addLayout(grid_buttons)

        self.fields_table = QTableWidget(0, 4)
        self.fields_table.setHorizontalHeaderLabels(['Anahtar', 'Ad', 'Parçalar (kural)', 'Bağlı tablo'])
        self.fields_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.fields_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.fields_table.horizontalHeader().setStretchLastSection(True)
        for col, width in enumerate((170, 210, 460)):
            self.fields_table.setColumnWidth(col, width)
        self.add_field_button = QPushButton('Ekle…')
        self.edit_field_button = QPushButton('Düzenle…')
        self.delete_field_button = QPushButton('Sil')
        self.meter_cards_button = QPushButton('Sayaç kartı…')
        self.meter_cards_button.setToolTip('Okuyan kurum, perakende, tesis grubu gibi dönemlik sayaç '
                                           'bilgisinin hangi tablolardan alınacağı (öncelik sırasıyla)')
        self.meter_cards_button.clicked.connect(self._ask_meter_cards)
        field_buttons = QHBoxLayout()
        for widget in (self.add_field_button, self.edit_field_button, self.delete_field_button,
                       self.meter_cards_button):
            field_buttons.addWidget(widget)
        field_buttons.addStretch(1)
        fields_page = QWidget()
        fields_layout = QVBoxLayout(fields_page)
        fields_layout.setContentsMargins(0, 0, 0, 0)
        fields_layout.addWidget(QLabel('Ortak alanlar: tablolar arası aynı anlamdaki boyutlar. '
                                       'Bileşik alan (ör. Tesis grubu) birden çok parçadan oluşur.'))
        fields_layout.addWidget(self.fields_table, 1)
        fields_layout.addLayout(field_buttons)

        self.stack = QStackedWidget()
        self.stack.addWidget(grid_page)
        self.stack.addWidget(fields_page)
        splitter = QSplitter()
        splitter.addWidget(self.table_tree)
        splitter.addWidget(self.stack)
        splitter.setStretchFactor(1, 4)

        self.save_button = QPushButton('Kaydet')
        self.match_button = QPushButton('Eşleşme kontrolü…')
        self.last_match_button = QPushButton('Son sonucu göster')
        self.last_match_button.setEnabled(False)
        self.last_match_button.clicked.connect(
            lambda: QMessageBox.information(self, 'Eşleşme kontrolü', self.last_match_text))
        self.refresh_button = QPushButton('Yenile')
        self.status_label = QLabel('Veri modeli yükleniyor…')
        self.status_label.setWordWrap(True)
        bottom = QHBoxLayout()
        bottom.addWidget(self.status_label, 1)
        bottom.addWidget(self.refresh_button)
        bottom.addWidget(self.match_button)
        bottom.addWidget(self.last_match_button)
        bottom.addWidget(self.save_button)

        outer = QVBoxLayout(self)
        outer.addWidget(title)
        outer.addWidget(note)
        outer.addWidget(splitter, 1)
        outer.addLayout(bottom)

        self.save_button.clicked.connect(self.save)
        self.refresh_button.clicked.connect(self.reload)
        self.accept_proposals_button.clicked.connect(lambda: self.accept_proposals(self._selected_columns() or None))
        self.remove_button.clicked.connect(self._remove_clicked)
        self.history_button.clicked.connect(self._history_clicked)
        self.match_button.clicked.connect(self._open_match_dialog)
        self.add_field_button.clicked.connect(lambda: self._edit_field(None))
        self.edit_field_button.clicked.connect(self._edit_selected_field)
        self.delete_field_button.clicked.connect(self._delete_selected_field)
        self._update_save_button()
        # Context-object overload: cancelled if the page is deleted first.
        QTimer.singleShot(0, self, self.reload)

    # ---------------------------------------------------------------- workers
    @property
    def busy(self) -> bool:
        return self._jobs > 0

    def _start(self, function, on_result) -> None:
        worker = FunctionWorker(function)
        key = id(worker)
        worker.setAutoDelete(False)
        self._workers[key] = worker
        self._jobs += 1

        def finished() -> None:
            self._workers.pop(key, None)
            self._jobs -= 1

        def deliver(value: object) -> None:
            if isValid(self):
                on_result(value)

        def fail(text: str) -> None:
            if isValid(self):
                self._failed(text)

        worker.signals.result.connect(deliver)
        worker.signals.error.connect(fail)
        worker.signals.finished.connect(finished)
        self.pool.start(worker)

    def _failed(self, traceback_text: str) -> None:
        line = traceback_text.strip().splitlines()[-1] if traceback_text.strip() else 'Bilinmeyen hata'
        self.status_label.setText(line)
        if self._match_dialog is not None:
            self._match_dialog.show_result(line)
            return
        self._notify('Veri modeli işlemi başarısız', line)

    def _notify(self, title: str, text: str) -> None:
        QMessageBox.warning(self, title, text)

    # ---------------------------------------------------------------- loading
    def reload(self) -> None:
        def work():
            return self.store.read(), self.field_store.read()
        self.status_label.setText('Ortak sözlük ve ortak alanlar okunuyor…')
        self._start(work, self._loaded)

    def _loaded(self, payload: object) -> None:
        snapshot, fields_snapshot = payload  # type: ignore[misc]
        self.snapshot = snapshot
        self.fields_snapshot = fields_snapshot
        self.common_fields = self.field_store.fields(fields_snapshot)
        self._render_fields()
        self._render_grid()
        self.status_label.setText(
            f"Sözlük revizyonu {snapshot['revision']}, ortak alan revizyonu "
            f"{fields_snapshot['revision']}. Bekleyen değişiklik: {self.pending_count()}.")

    def _tree_clicked(self, item: QTreeWidgetItem, _column: int) -> None:
        data = item.data(0, Qt.UserRole)
        if data == '__fields__':
            self.stack.setCurrentIndex(1)
        elif data:
            self.select_table(*data)

    def select_table(self, group: str, dataset: str) -> None:
        self._current = (group, dataset)
        self.stack.setCurrentIndex(0)
        label = next((t.label for t in TABLES if (t.group, t.dataset) == (group, dataset)),
                     f'{group}/{dataset}')
        self.table_title.setText(f'{label}  ({group} / {dataset})')
        self._render_grid()
        if (group, dataset) not in self._discovered:
            self._discover(group, dataset)

    def _discover(self, group: str, dataset: str) -> None:
        def work():
            runs = self.catalog.list_runs(group=group)
            periods = sorted({str(r.period) for r in runs}, reverse=True)
            fields = fields_from_manifests(runs, dataset)
            if not fields:
                for run in runs:
                    if not run.datasets.get(dataset, {}).get('files'):
                        continue
                    with run_read_lease(self.layout, (run.run_id,)):
                        engine = self._engine()
                        query = engine.parquet_source_with_columns(self.catalog.files(run, dataset), None)
                        fields = {c.name: c.data_type for c in engine.columns(query)}
                    break
            return group, dataset, fields, periods
        self.status_label.setText('Sütunlar son çekimlerden okunuyor…')
        self._start(work, self._discovered_loaded)

    def _discovered_loaded(self, payload: object) -> None:
        group, dataset, fields, periods = payload  # type: ignore[misc]
        self._discovered[(group, dataset)] = fields
        self._periods[group] = periods
        if self._current == (group, dataset):
            self._render_grid()
        self.status_label.setText(f'{len(fields)} sütun bulundu. Bekleyen değişiklik: {self.pending_count()}.')

    def _engine(self) -> QueryEngine:
        return QueryEngine(threads=self.config.desktop.query_threads,
                           schema_cache_dir=self.config.local_cache / 'query_schemas')

    # ---------------------------------------------------------------- model
    def _saved(self, group: str, dataset: str, column: str) -> dict[str, Any] | None:
        return self.snapshot.get('entries', {}).get(group, {}).get(dataset, {}).get(column)

    def _effective(self, table: tuple[str, str], column: str) -> tuple[dict[str, Any], str]:
        pending = self._pending.get(table, {})
        saved = self._saved(*table, column)
        if column in pending:
            if pending[column] is None:
                return _clean(saved, column), STATE_REMOVE
            return dict(pending[column]), STATE_PENDING
        if saved is not None:
            return _clean(saved, column), STATE_SAVED
        proposal = proposal_for(*table, column)
        if proposal is not None:
            return _clean(proposal, column), STATE_PROPOSAL
        return _clean(None, column), STATE_NONE

    def _columns(self, table: tuple[str, str]) -> list[str]:
        discovered = list(self._discovered.get(table, {}))
        extra = set(self.snapshot.get('entries', {}).get(table[0], {}).get(table[1], {}))
        extra |= set(self._pending.get(table, {}))
        return discovered + sorted(extra - set(discovered), key=str.casefold)

    def pending_count(self) -> int:
        return sum(len(changes) for changes in self._pending.values())

    def set_cell(self, column: str, prop: str, value: Any) -> None:
        if self._current is None:
            return
        properties, state = self._effective(self._current, column)
        if state == STATE_REMOVE:
            properties = _clean(self._saved(*self._current, column), column)
        if properties.get(prop) == value and state in (STATE_PENDING, STATE_SAVED):
            return
        properties[prop] = value
        if prop == 'display_name' and not str(value).strip():
            properties[prop] = column
        self._pending.setdefault(self._current, {})[column] = properties
        self._render_grid()
        self.status_label.setText(f'Bekleyen değişiklik: {self.pending_count()} — Kaydet ile yazılır.')

    def accept_proposals(self, columns: list[str] | None = None) -> int:
        if self._current is None:
            return 0
        accepted = 0
        for column in columns or self._columns(self._current):
            _properties, state = self._effective(self._current, column)
            proposal = proposal_for(*self._current, column)
            if state in (STATE_PROPOSAL, STATE_REMOVE) and proposal is not None:
                self._pending.setdefault(self._current, {})[column] = _clean(proposal, column)
                accepted += 1
        self._render_grid()
        self.status_label.setText(f'{accepted} öneri kabul edildi; kalıcı olması için Kaydet.')
        return accepted

    def remove_definitions(self, columns: list[str]) -> None:
        if self._current is None:
            return
        pending = self._pending.setdefault(self._current, {})
        for column in columns:
            if self._saved(*self._current, column) is not None:
                pending[column] = None
            else:
                pending.pop(column, None)
        self._render_grid()

    def save(self) -> None:
        changes = [(group, dataset, column, properties)
                   for (group, dataset), columns in self._pending.items()
                   for column, properties in columns.items()]
        if not changes:
            return
        expected = int(self.snapshot['revision'])

        def work():
            try:
                return 'ok', self.store.upsert_many(changes, expected_revision=expected)
            except ColumnDictionaryConflict as exc:
                return 'conflict', str(exc)
        self.status_label.setText(f'{len(changes)} değişiklik ortak klasöre yazılıyor…')
        self._start(work, self._save_finished)

    def _save_finished(self, payload: object) -> None:
        status, value = payload  # type: ignore[misc]
        if status == 'conflict':
            self._notify('Sözlük başka biri tarafından değişti',
                         'Ortak sözlük siz düzenlerken değişti; son hali yüklendi. Değişiklikleriniz '
                         'korunuyor, yeniden Kaydet\'e basın.\n\n' + value)
            self.reload()
            return
        saved = sum(len(columns) for columns in self._pending.values())
        self._pending.clear()
        self.snapshot = value  # type: ignore[assignment]
        self._render_grid()
        self._render_fields()
        self.dictionary_changed.emit()
        self.status_label.setText(f"{saved} değişiklik kaydedildi (revizyon {self.snapshot['revision']}). "
                                  'Diğer kullanıcılar yenilediğinde görür.')

    def history_for(self, group: str, dataset: str, column: str) -> list[dict[str, Any]]:
        return [record for record in self.snapshot.get('history', [])
                if (record['group'], record['dataset'], record['column']) == (group, dataset, column)]

    def undo_revision(self, revision: int) -> None:
        expected = int(self.snapshot['revision'])
        self._start(lambda: ('ok', self.store.undo(revision, expected_revision=expected)),
                    self._save_finished)

    # ---------------------------------------------------------------- common fields
    def save_common_field(self, field: CommonField) -> None:
        expected = int(self.fields_snapshot['revision'])

        def work():
            try:
                return 'ok', self.field_store.upsert(field, expected_revision=expected)
            except CommonFieldConflict as exc:
                return 'conflict', str(exc)
        self._start(work, self._fields_saved)

    def _ask_meter_cards(self) -> None:
        from lum_app.desktop.data_model_dialogs import MeterCardDialog
        current = self.field_store.meter_cards(self.fields_snapshot)
        dialog = MeterCardDialog([(t.group, t.dataset, t.label) for t in TABLES], current, self)
        if dialog.exec():
            self.save_meter_cards(dialog.tables())

    def save_meter_cards(self, tables) -> None:
        expected = int(self.fields_snapshot['revision'])
        tables = [tuple(t) for t in tables]

        def work():
            try:
                return 'ok', self.field_store.set_meter_cards(tables, expected_revision=expected)
            except CommonFieldConflict as exc:
                return 'conflict', str(exc)
        self._start(work, self._fields_saved)

    def delete_common_field(self, key: str) -> None:
        expected = int(self.fields_snapshot['revision'])

        def work():
            try:
                return 'ok', self.field_store.delete(key, expected_revision=expected)
            except CommonFieldConflict as exc:
                return 'conflict', str(exc)
        self._start(work, self._fields_saved)

    def _fields_saved(self, payload: object) -> None:
        status, value = payload  # type: ignore[misc]
        if status == 'conflict':
            self._notify('Ortak alanlar değişti', value)
            self.reload()
            return
        self.fields_snapshot = value  # type: ignore[assignment]
        self.common_fields = self.field_store.fields(self.fields_snapshot)
        self._render_fields()
        self._render_grid()
        self.dictionary_changed.emit()

    def _edit_field(self, field: CommonField | None) -> None:
        dialog = CommonFieldDialog(field, self)
        if dialog.exec():
            try:
                self.save_common_field(dialog.field())
            except Exception as exc:  # validation errors are raised by the store in the worker
                self._notify('Ortak alan', str(exc))

    def _selected_field_key(self) -> str | None:
        row = self.fields_table.currentRow()
        return self.fields_table.item(row, 0).text() if row >= 0 else None

    def _edit_selected_field(self) -> None:
        key = self._selected_field_key()
        if key in self.common_fields:
            self._edit_field(self.common_fields[key])

    def _delete_selected_field(self) -> None:
        key = self._selected_field_key()
        if not key:
            return
        used = self._field_usage().get(key, 0)
        message = (f"'{key}' ortak alanı silinsin mi?"
                   + (f'\n\n{used} tabloda sütunlar bu alana bağlı; bağlar sözlükte kalır ama '
                      'alan yeniden tanımlanana kadar eşleştirmede kullanılmaz.' if used else ''))
        if QMessageBox.question(self, 'Ortak alanı sil', message) == QMessageBox.Yes:
            self.delete_common_field(key)

    def _field_usage(self) -> dict[str, int]:
        usage: dict[str, set[tuple[str, str]]] = {}
        for group, datasets in self.snapshot.get('entries', {}).items():
            for dataset, columns in datasets.items():
                for entry in columns.values():
                    for binding in entry.get('bindings') or []:
                        usage.setdefault(binding.get('field'), set()).add((group, dataset))
        return {key: len(tables) for key, tables in usage.items()}

    def _render_fields(self) -> None:
        usage = self._field_usage()
        self.fields_table.setRowCount(0)
        for key, field in sorted(self.common_fields.items(), key=lambda kv: kv[1].name):
            row = self.fields_table.rowCount()
            self.fields_table.insertRow(row)
            parts = ' + '.join(f'{p.name} ({RULE_LABELS.get(p.rule, p.rule)})' for p in field.parts)
            for col, value in enumerate((key, field.name, parts, str(usage.get(key, 0)))):
                item = QTableWidgetItem(value)
                if col == 1 and field.description:
                    item.setToolTip(field.description)
                self.fields_table.setItem(row, col, item)

    # ---------------------------------------------------------------- grid
    def _bindings_text(self, properties: dict[str, Any]) -> str:
        pieces = []
        for binding in properties.get('bindings') or []:
            field = self.common_fields.get(binding['field'])
            name = field.name if field else binding['field']
            text = f"{name} ({binding['field']})"
            if field is not None and field.composite and binding['part'] < len(field.parts):
                text += f" [{field.parts[binding['part']].name}]"
            if binding.get('rule'):
                text += f" ⟨{RULE_LABELS.get(binding['rule'], binding['rule'])}⟩"
            pieces.append(text)
        if properties.get('label_for'):
            pieces.append(f"etiket: {properties['label_for']}")
        return '; '.join(pieces)

    def _render_grid(self) -> None:
        self._update_save_button()
        if self._current is None:
            return
        self._rendering = True
        try:
            types = self._discovered.get(self._current, {})
            columns = self._columns(self._current)
            self.grid.setRowCount(0)
            for column in columns:
                properties, state = self._effective(self._current, column)
                row = self.grid.rowCount()
                self.grid.insertRow(row)
                fixed = {
                    'column': column, 'type': types.get(column, ''),
                    'bindings': self._bindings_text(properties), 'state': state,
                }
                for key, value in fixed.items():
                    item = QTableWidgetItem(value)
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                    if key == 'bindings':
                        item.setToolTip('Çift tıklayın: ortak alan bağlarını düzenleyin.')
                    self.grid.setItem(row, self.COL[key], item)
                for key, prop in self._TEXT_PROPS.items():
                    self.grid.setItem(row, self.COL[key], QTableWidgetItem(str(properties.get(prop, ''))))
                for key, (prop, labels, values) in self._COMBO_PROPS.items():
                    combo = _GridComboBox()
                    combo.setFocusPolicy(Qt.StrongFocus)
                    for value in values:
                        combo.addItem(labels.get(value, value), value)
                    combo.setCurrentIndex(max(0, combo.findData(properties.get(prop, ''))))
                    # Deferred: set_cell re-renders the grid, which deletes this
                    # combo; never delete a widget inside its own signal.
                    combo.currentIndexChanged.connect(
                        lambda _i, c=column, p=prop, box=combo: QTimer.singleShot(
                            0, self, lambda v=box.currentData(): self.set_cell(c, p, v)))
                    self.grid.setCellWidget(row, self.COL[key], combo)
                if state == STATE_PROPOSAL:
                    for col in range(self.grid.columnCount()):
                        item = self.grid.item(row, col)
                        if item is not None:
                            font = QFont(item.font())
                            font.setItalic(True)
                            item.setFont(font)
                            item.setForeground(QBrush(QColor('#808080')))
                elif state in (STATE_PENDING, STATE_REMOVE):
                    self.grid.item(row, self.COL['state']).setForeground(
                        QBrush(QColor('#b36b00' if state == STATE_PENDING else '#b00020')))
        finally:
            self._rendering = False

    def _item_changed(self, item: QTableWidgetItem) -> None:
        if self._rendering or self._current is None:
            return
        key = next((k for k, c in self.COL.items() if c == item.column()), None)
        if key not in self._TEXT_PROPS:
            return
        column = self.grid.item(item.row(), self.COL['column']).text()
        text = item.text()
        QTimer.singleShot(0, self, lambda: self.set_cell(column, self._TEXT_PROPS[key], text))

    def _cell_double_clicked(self, row: int, col: int) -> None:
        if col != self.COL['bindings'] or self._current is None:
            return
        column = self.grid.item(row, self.COL['column']).text()
        properties, _state = self._effective(self._current, column)
        dialog = BindingDialog(column, properties.get('bindings') or [],
                               properties.get('label_for', ''), self.common_fields, self)
        if dialog.exec():
            properties['bindings'] = dialog.bindings()
            properties['label_for'] = dialog.label_for()
            self._pending.setdefault(self._current, {})[column] = properties
            self._render_grid()

    def _selected_columns(self) -> list[str]:
        rows = sorted({index.row() for index in self.grid.selectedIndexes()})
        return [self.grid.item(row, self.COL['column']).text() for row in rows]

    def _remove_clicked(self) -> None:
        columns = self._selected_columns()
        if columns:
            self.remove_definitions(columns)

    def _history_clicked(self) -> None:
        columns = self._selected_columns()
        if self._current is None or len(columns) != 1:
            self._notify('Geçmiş', 'Geçmişini görmek için tek bir satır seçin.')
            return
        records = self.history_for(*self._current, columns[0])
        HistoryDialog(columns[0], records, self.undo_revision, self).exec()

    def _update_save_button(self) -> None:
        count = self.pending_count()
        self.save_button.setText(f'Kaydet ({count})' if count else 'Kaydet')
        self.save_button.setEnabled(bool(count))
        self.save_button.setToolTip(f'{count} kaydedilmemiş değişiklik (tüm tablolar)')

    # ---------------------------------------------------------------- match check
    def _open_match_dialog(self) -> None:
        tables = [(t.group, t.dataset, t.label) for t in TABLES]
        periods = sorted({p for values in self._periods.values() for p in values}, reverse=True)
        self._match_dialog = MatchDialog(tables, self.common_fields, periods, self._run_from_dialog, self)
        self._match_dialog.exec()
        self._match_dialog = None

    def _run_from_dialog(self, params: dict[str, Any]) -> None:
        if not params['period']:
            self._show_match('Önce bir dönem yazın (ör. 2026-11).')
            return
        if params['mode'] == 'tables':
            self.run_match(params['field'], params['left'], params['right'], params['period'])
        else:
            group, dataset = params['left']
            self.run_rule_agreement(group, dataset, params['period'],
                                    params['left_pair'], params['right_pair'])

    def run_match(self, field_key: str, left: tuple[str, str], right: tuple[str, str],
                  period: str) -> None:
        snapshot, fields = self.snapshot, dict(self.common_fields)
        self.last_match_text = ''
        self._start(lambda: match_tables(self._engine(), self.catalog, self.config, self.layout,
                                         snapshot, fields, field_key, left, right, period).describe(),
                    self._show_match)

    def run_rule_agreement(self, group: str, dataset: str, period: str,
                           left: tuple[str, str], right: tuple[str, str]) -> None:
        self.last_match_text = ''
        self._start(lambda: rule_agreement(self._engine(), self.catalog, self.config, self.layout,
                                           group, dataset, period, left, right).describe(),
                    self._show_match)

    def _show_match(self, text: object) -> None:
        self.last_match_text = str(text)
        if self._match_dialog is not None:
            self._match_dialog.show_result(self.last_match_text)
        self.last_match_button.setEnabled(bool(self.last_match_text))
        lines = self.last_match_text.splitlines()
        first = next((l for l in lines if l.startswith('eşleşen')), lines[0] if lines else '')
        # The result stays reachable after the dialog closes (18.12 report).
        self.status_label.setText(f'Eşleşme kontrolü tamamlandı: {first}'.rstrip(': '))
