"""Shared column dictionary editor; all filesystem and schema work is off Qt GUI.

A column caption is metadata, not permission to join source datasets.
"""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt, QThreadPool, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from lum_app.config import AppConfig
from lum_app.desktop.workers import FunctionWorker
from lum_app.paths import RootLayout
from lum_app.storage.catalog import RunCatalog
from lum_app.storage.column_discovery import fields_from_manifests
from lum_app.storage.column_dictionary import (
    AGGREGATIONS, SEMANTIC_TYPES, ColumnDictionaryStore,
)
from lum_app.storage.query import QueryEngine
from lum_app.storage.run_use import run_read_lease


DATASETS = {
    'monthly_summary': ('production', 'consumption', 'irregularity', 'tax_groups', 'errors'),
    'approved_meter': ('approved_meter', 'approved_meter_normalized', 'errors'),
    'hourly_detail': ('production', 'consumption', 'irregularity', 'errors'),
    'approved_meter_hourly': ('meter_hourly', 'errors'),
    'approved_meter_hourly_other': ('meter_hourly', 'errors'),
    'approved_meter_phase_hourly': ('meter_hourly', 'errors'),
}


class ColumnDictionaryPage(QWidget):
    dictionary_changed = Signal()

    def __init__(self, config: AppConfig, layout: RootLayout) -> None:
        super().__init__()
        self.layout = layout
        self.config = config
        self.store = ColumnDictionaryStore(layout)
        self.catalog = RunCatalog(layout, cache_ttl=10.0)
        self.pool = QThreadPool.globalInstance()
        self._workers: dict[int, FunctionWorker] = {}
        self._snapshot: dict = {'schema_version': 1, 'revision': 0, 'entries': {}, 'history': []}
        self._discovered: dict[tuple[str, str], dict[str, str]] = {}
        self.busy = False

        title = QLabel('Ortak S\u00fctun S\u00f6zl\u00fc\u011f\u00fc')
        title.setObjectName('pageTitle')
        note = QLabel(
            'G\u00f6r\u00fcnen ba\u015fl\u0131klar ortakt\u0131r; EPYS alanlar\u0131, Parquet ve SQL '
            's\u00fctun adlar\u0131 de\u011fi\u015fmez. Ayn\u0131 ad tek ba\u015f\u0131na JOIN anlam\u0131na gelmez.'
        )
        note.setWordWrap(True)
        self.group_combo = QComboBox()
        for group in DATASETS:
            self.group_combo.addItem(group, group)
        self.dataset_combo = QComboBox()
        self.column_combo = QComboBox()
        self.column_combo.setEditable(True)
        self.column_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.column_combo.setMinimumWidth(290)
        self.column_combo.setToolTip('Var olan ham alan\u0131 se\u00e7in veya fiziksel s\u00fctun ad\u0131n\u0131 yaz\u0131n.')
        self.discover_button = QPushButton('S\u00fctunlar\u0131 Bul')
        self.refresh_button = QPushButton('S\u00f6zl\u00fc\u011f\u00fc Yenile')

        pickers = QHBoxLayout()
        for label, widget in (
            ('Grup:', self.group_combo), ('Veri t\u00fcr\u00fc:', self.dataset_combo),
            ('Fiziksel s\u00fctun:', self.column_combo),
        ):
            pickers.addWidget(QLabel(label))
            pickers.addWidget(widget, 1)
        pickers.addWidget(self.discover_button)
        pickers.addWidget(self.refresh_button)

        self.display_edit = QLineEdit()
        self.display_edit.setPlaceholderText('G\u00f6r\u00fcnen s\u00fctun ba\u015fl\u0131\u011f\u0131')
        self.canonical_edit = QLineEdit()
        self.canonical_edit.setPlaceholderText('Ortak alan, \u00f6rn. period_month (opsiyonel)')
        self.type_edit = QLineEdit()
        self.type_edit.setPlaceholderText('Kaynak verinin veri tipi, \u00f6rn. VARCHAR')
        self.semantic_combo = QComboBox()
        for kind in sorted(SEMANTIC_TYPES):
            self.semantic_combo.addItem(kind or '(belirtilmedi)', kind)
        self.unit_edit = QLineEdit()
        self.unit_edit.setPlaceholderText('MWh, kWh, MW, TL vb.')
        self.aggregation_combo = QComboBox()
        for aggregation in sorted(AGGREGATIONS):
            self.aggregation_combo.addItem(aggregation or '(belirtilmedi)', aggregation)
        form = QFormLayout()
        for label, widget in (
            ('G\u00f6r\u00fcnen ad:', self.display_edit),
            ('Ortak alan:', self.canonical_edit),
            ('Veri tipi:', self.type_edit),
            ('Anlamsal t\u00fcr:', self.semantic_combo),
            ('Birim:', self.unit_edit),
            ('\u00d6nerilen toplula\u015ft\u0131rma:', self.aggregation_combo),
        ):
            form.addRow(label, widget)
        form_box = QGroupBox('S\u00fctun tan\u0131m\u0131')
        form_box.setLayout(form)

        self.save_button = QPushButton('Kaydet (ortak s\u00f6zl\u00fck)')
        self.delete_button = QPushButton('Bu Alan\u0131n Tan\u0131m\u0131n\u0131 Kald\u0131r')
        self.undo_button = QPushButton('Se\u00e7ili De\u011fi\u015fikli\u011fi Geri Al')
        self.undo_button.setToolTip('Geri alma eski kayd\u0131 silmez; yeni revizyon olu\u015fturur.')
        actions = QHBoxLayout()
        actions.addWidget(self.save_button)
        actions.addWidget(self.delete_button)
        actions.addStretch(1)
        actions.addWidget(self.undo_button)

        self.history_table = QTableWidget(0, 4)
        self.history_table.setHorizontalHeaderLabels(['Revizyon', 'Kullan\u0131c\u0131', '\u0130\u015flem', 'Zaman'])
        self.history_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.history_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.history_table.setMaximumHeight(240)
        self.history_table.horizontalHeader().setStretchLastSection(True)
        history_box = QGroupBox('De\u011fi\u015fiklik ge\u00e7mi\u015fi (se\u00e7ili alan)')
        history_layout = QVBoxLayout(history_box)
        history_layout.addWidget(self.history_table)

        self.status_label = QLabel('Ortak s\u00f6zl\u00fck hen\u00fcz y\u00fcklenmedi.')
        self.status_label.setWordWrap(True)
        outer = QVBoxLayout(self)
        outer.addWidget(title)
        outer.addWidget(note)
        outer.addLayout(pickers)
        outer.addWidget(form_box)
        outer.addLayout(actions)
        outer.addWidget(history_box)
        outer.addWidget(self.status_label)
        outer.addStretch(1)

        self.group_combo.currentIndexChanged.connect(self._group_changed)
        self.dataset_combo.currentIndexChanged.connect(self._selection_changed)
        self.column_combo.currentTextChanged.connect(self._fill_editor)
        self.refresh_button.clicked.connect(self.reload)
        self.discover_button.clicked.connect(self.discover_columns)
        self.save_button.clicked.connect(self._save)
        self.delete_button.clicked.connect(self._delete)
        self.undo_button.clicked.connect(self._undo_selected)
        self._group_changed()
        QTimer.singleShot(0, self.reload)

    def _set_busy(self, busy: bool, message: str = '') -> None:
        self.busy = busy
        for widget in (
            self.save_button, self.delete_button, self.undo_button,
            self.discover_button, self.refresh_button,
            self.group_combo, self.dataset_combo, self.column_combo,
            self.display_edit, self.canonical_edit, self.type_edit,
            self.semantic_combo, self.unit_edit, self.aggregation_combo,
        ):
            widget.setEnabled(not busy)
        if message:
            self.status_label.setText(message)

    def _start(self, worker: FunctionWorker) -> None:
        key = id(worker)
        worker.setAutoDelete(False)
        self._workers[key] = worker
        worker.signals.finished.connect(lambda: self._workers.pop(key, None))
        worker.signals.finished.connect(lambda: self._set_busy(False))
        worker.signals.error.connect(self._operation_failed)
        self.pool.start(worker)

    def _operation_failed(self, traceback_text: str) -> None:
        line = traceback_text.strip().splitlines()[-1] if traceback_text.strip() else 'Bilinmeyen hata'
        self.status_label.setText(line)
        QMessageBox.warning(self, 'S\u00f6zl\u00fck i\u015flemi ba\u015far\u0131s\u0131z', line)

    def reload(self) -> None:
        if self.busy:
            return
        self._set_busy(True, 'Ortak s\u00f6zl\u00fck okunuyor...')
        worker = FunctionWorker(self.store.read)
        worker.signals.result.connect(self._loaded)
        self._start(worker)

    def _loaded(self, snapshot: object) -> None:
        self._snapshot = dict(snapshot)  # type: ignore[arg-type]
        self._selection_changed()
        self.status_label.setText(
            f"S\u00f6zl\u00fck revizyonu: {self._snapshot['revision']} | "
            f"Ge\u00e7mi\u015f kay\u0131tlar\u0131: {len(self._snapshot['history'])}"
        )

    def _group_changed(self, *_args) -> None:
        selected = self.dataset_combo.currentData()
        self.dataset_combo.blockSignals(True)
        self.dataset_combo.clear()
        for dataset in DATASETS.get(self.group_combo.currentData(), ()):
            self.dataset_combo.addItem(dataset, dataset)
        position = self.dataset_combo.findData(selected)
        if position >= 0:
            self.dataset_combo.setCurrentIndex(position)
        self.dataset_combo.blockSignals(False)
        self._selection_changed()

    def _identity(self) -> tuple[str, str, str]:
        return (str(self.group_combo.currentData() or ''),
                str(self.dataset_combo.currentData() or ''),
                self.column_combo.currentText().strip())

    def _selection_changed(self, *_args) -> None:
        group, dataset, _ = self._identity()
        existing = self.column_combo.currentText().strip()
        fields = self._discovered.get((group, dataset), {})
        overrides = self._snapshot['entries'].get(group, {}).get(dataset, {})
        names = sorted(set(fields) | set(overrides), key=str.casefold)
        self.column_combo.blockSignals(True)
        self.column_combo.clear()
        for name in names:
            self.column_combo.addItem(name, name)
        if existing:
            idx = self.column_combo.findData(existing)
            if idx >= 0:
                self.column_combo.setCurrentIndex(idx)
            else:
                self.column_combo.setEditText(existing)
        self.column_combo.blockSignals(False)
        self._fill_editor()

    def _fill_editor(self, *_args) -> None:
        group, dataset, column = self._identity()
        entry = self._snapshot['entries'].get(group, {}).get(dataset, {}).get(column, {})
        self.display_edit.setText(str(entry.get('display_name', '')))
        self.canonical_edit.setText(str(entry.get('canonical_field', '')))
        data_type = entry.get('data_type') or self._discovered.get((group, dataset), {}).get(column, '')
        self.type_edit.setText(str(data_type))
        self.unit_edit.setText(str(entry.get('unit', '')))
        for combo, field in ((self.semantic_combo, 'semantic_type'),
                             (self.aggregation_combo, 'default_aggregation')):
            selected = combo.findData(entry.get(field, ''))
            combo.setCurrentIndex(max(0, selected))
        self._refresh_history()

    def _refresh_history(self) -> None:
        group, dataset, column = self._identity()
        matching = [row for row in reversed(self._snapshot['history'])
                    if row['group'] == group and row['dataset'] == dataset
                    and row['column'] == column][:100]
        self.history_table.setRowCount(0)
        for record in matching:
            row = self.history_table.rowCount()
            self.history_table.insertRow(row)
            for col, value in enumerate((
                record['revision'], record['actor'], record['action'], record['timestamp'],
            )):
                item = QTableWidgetItem(str(value))
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                if col == 0:
                    item.setData(Qt.UserRole, record['revision'])
                item.setToolTip(json.dumps({'before': record['before'], 'after': record['after']},
                                            ensure_ascii=False, default=str)[:3000])
                self.history_table.setItem(row, col, item)

    def discover_columns(self) -> None:
        if self.busy:
            return
        group, dataset, _ = self._identity()
        self._set_busy(True, 'Manifest s\u00fctunlar\u0131 arka planda taran\u0131yor...')

        def work():
            runs = self.catalog.list_runs(group=group)
            fields = fields_from_manifests(runs, dataset)
            if fields:
                return group, dataset, fields, 'manifest'
            # Older runs may have no schema in their manifests. Read metadata,
            # not data rows, under a run read-lease and outside the GUI thread.
            for run in runs:
                metadata = run.datasets.get(dataset, {})
                if not metadata.get('files'):
                    continue
                with run_read_lease(self.layout, (run.run_id,)):
                    files = self.catalog.files(run, dataset)
                    engine = QueryEngine(
                        threads=self.config.desktop.query_threads,
                        schema_cache_dir=self.config.local_cache / 'query_schemas',
                    )
                    query = engine.parquet_source_with_columns(files, None)
                    columns = engine.columns(query)
                return group, dataset, {c.name: c.data_type for c in columns}, 'parquet'
            return group, dataset, {}, 'none'

        worker = FunctionWorker(work)
        worker.signals.result.connect(self._discovery_loaded)
        self._start(worker)

    def _discovery_loaded(self, payload: object) -> None:
        group, dataset, fields, source = payload  # type: ignore[misc]
        self._discovered[(group, dataset)] = fields
        if (group, dataset) == self._identity()[:2]:
            self._selection_changed()
        self.status_label.setText(
            f"{len(fields)} s\u00fctun bulundu ({source}). Kaynak alan adlar\u0131 de\u011fi\u015ftirilmedi."
        )

    def _run_change(self, action: str, value: object = None) -> None:
        if self.busy:
            return
        group, dataset, column = self._identity()
        expected = int(self._snapshot['revision'])
        if action != 'undo' and not column:
            QMessageBox.information(self, 'S\u00fctun se\u00e7imi', 'Fiziksel s\u00fctun ad\u0131 girin.')
            return
        properties = {
            'display_name': self.display_edit.text(),
            'canonical_field': self.canonical_edit.text(),
            'data_type': self.type_edit.text(),
            'semantic_type': self.semantic_combo.currentData() or '',
            'unit': self.unit_edit.text(),
            'default_aggregation': self.aggregation_combo.currentData() or '',
        }
        self._set_busy(True, '\u0130\u015flem ortak klas\u00f6re kaydediliyor...')

        def work():
            if action == 'save':
                return self.store.upsert(group, dataset, column, properties,
                                         expected_revision=expected)
            if action == 'delete':
                return self.store.delete(group, dataset, column, expected_revision=expected)
            if action == 'undo':
                return self.store.undo(int(value), expected_revision=expected)
            raise ValueError('Unknown dictionary action')

        worker = FunctionWorker(work)
        worker.signals.result.connect(self._saved)
        self._start(worker)

    def _saved(self, snapshot: object) -> None:
        self._loaded(snapshot)
        self.dictionary_changed.emit()
        self.status_label.setText(
            f"Revizyon {self._snapshot['revision']} kaydedildi. Di\u011fer kullan\u0131c\u0131lar yeniledi\u011finde g\u00f6recek."
        )

    def _save(self) -> None:
        self._run_change('save')

    def _delete(self) -> None:
        group, dataset, column = self._identity()
        if not column or column not in self._snapshot['entries'].get(group, {}).get(dataset, {}):
            return
        if QMessageBox.question(
            self, 'Tan\u0131m\u0131 kald\u0131r',
            'Yaln\u0131zca s\u00f6zl\u00fck tan\u0131m\u0131 kald\u0131r\u0131lacak; ham veriler korunur. Devam?',
        ) == QMessageBox.Yes:
            self._run_change('delete')

    def _undo_selected(self) -> None:
        row = self.history_table.currentRow()
        if row < 0:
            return
        item = self.history_table.item(row, 0)
        if item is None:
            return
        revision = item.data(Qt.UserRole)
        if QMessageBox.question(
            self, 'Geri al',
            f'{revision} revizyonundaki bu alan de\u011fi\u015fikli\u011fi geri al\u0131ns\u0131n m\u0131? Yeni revizyon olu\u015fturulur.',
        ) == QMessageBox.Yes:
            self._run_change('undo', revision)
