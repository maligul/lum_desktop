"""7  Analiz — BI workspace (v0.1.47, spec §7.3).

Left: field list (★ common fields, then each table). Top: periods, Yeni,
Dışa aktar. Shelves: Satırlar, Sütunlar, Değerler, Filtre. Every shelf
change re-plans in the background and, unless an hourly table is involved,
re-runs the report after a short delay. All queries run in workers with a
QueryCancel; results of superseded or deleted runs are ignored.
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QThreadPool, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout,
    QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton,
    QSplitter, QTableWidget, QTableWidgetItem, QTabWidget, QToolButton, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)
from shiboken6 import isValid

from lum_app.analysis.publish import topics as publish_topics
from lum_app.analysis.workspace.fields import FieldCatalog, load_columns, periods_with_data
from lum_app.analysis.results import materialize
from lum_app.analysis.templates import TemplateError
from lum_app.analysis.workspace.planner import UNIT_STEPS, PlanError, distinct_values_sql, plan_report
from lum_app.analysis.workspace.saved import ReportStore, prune_spec
from lum_app.analysis.workspace.report import (
    AGG_LABELS, AGGREGATIONS, FILTER_OPS, GRAINS, VALUE_FILTER_OPS, Calc, Dim, FieldRef, Filter,
    ReportSpec, Value, ValueFilter, default_label,
)
from lum_app.analysis.workspace.runner import export_report, publish_report, run_report
from lum_app.analysis.workspace.tables import table_by_key
from lum_app.config import AppConfig
from lum_app.desktop.workers import FunctionWorker
from lum_app.desktop.workspace_chart import ChartView
from lum_app.errors import QueryCancelledError
from lum_app.desktop.workspace_widgets import (
    REF_ROLE, CalcDialog, FieldTree, FilterDialog, PublishDialog, Shelf, ref_to_text,
)
from lum_app.paths import RootLayout
from lum_app.storage.catalog import RunCatalog
from lum_app.storage.column_dictionary import ColumnDictionaryStore
from lum_app.storage.common_fields import CommonFieldStore
from lum_app.storage.query import QueryCancel, QueryEngine
from lum_app.storage.run_use import run_read_lease

PAGE_SIZE = 500
ROLE_ICONS = {'measure': 'Σ', 'dimension': '▦', 'time': '⏱', 'text': 'T', 'technical': '⚙'}
GRAIN_LABELS = {'': 'Kaynak', 'hour': 'Saat', 'day': 'Gün', 'month': 'Ay', 'year': 'Yıl'}
SHELVES = (('rows', 'Satırlar'), ('columns', 'Sütunlar'), ('values', 'Değerler'),
           ('filters', 'Filtre'))


class WorkspacePage(QWidget):
    TITLE = 'Analiz'

    def __init__(self, config: AppConfig, layout: RootLayout) -> None:
        super().__init__()
        self.config = config
        self.layout_root = layout
        self.catalog = RunCatalog(layout, cache_ttl=10.0)
        self.pool = QThreadPool()
        self.pool.setMaxThreadCount(2)
        self._workers: dict[int, FunctionWorker] = {}
        self._jobs = 0
        self._generation = 0
        self._cancel: QueryCancel | None = None
        self.auto_run_delay_ms = 600
        self.auto_run = True
        self.ready = False
        self.spec = ReportSpec()
        self.fields: FieldCatalog | None = None
        self.snapshot: dict[str, Any] = {}
        self.common_fields: dict = {}
        self.all_periods: list[str] = []
        self.result = None
        self.result_rows: list[tuple] | None = None
        self.last_warnings: tuple[str, ...] = ()
        self._offset = 0
        self._order: tuple[str, bool] | None = None
        self._dims = 0
        self.meter_cards: list[tuple[str, str]] = []
        self.report_name = ''
        self.report_shared = False
        self.chart_kind = 'bar'
        self.view = 'table'
        self.open_messages: list[str] = []
        self.picked_values: list[str] = []
        self._values_cancel: QueryCancel | None = None
        self._value_dialog = None
        self.reports = ReportStore(config.local_cache, layout)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(lambda: self._execute(force=False))
        self._build()
        QTimer.singleShot(0, self, self.reload)

    # ------------------------------------------------------------------ UI
    def _build(self) -> None:
        self.search = QLineEdit()
        self.search.setPlaceholderText('Alan ara…')
        self.search.textChanged.connect(self._fill_tree)
        self.show_technical = QCheckBox('Teknik alanları göster')
        self.show_technical.toggled.connect(self._fill_tree)
        self.tree = FieldTree()
        self.tree.itemDoubleClicked.connect(self._tree_double_clicked)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.addWidget(QLabel('<b>Alanlar</b>'))
        left_layout.addWidget(self.search)
        left_layout.addWidget(self.tree, 1)
        left_layout.addWidget(self.show_technical)

        self.period_button = QToolButton()
        self.period_button.setPopupMode(QToolButton.InstantPopup)
        self.period_menu = QMenu(self)
        self.period_button.setMenu(self.period_menu)
        self.new_button = QPushButton('Yeni')
        self.new_button.clicked.connect(self.new_report)
        self.export_button = QToolButton()
        self.export_button.setText('Dışa aktar ▾')
        self.export_button.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self)
        menu.addAction('Excel (.xlsx)…', lambda: self._ask_export('xlsx'))
        menu.addAction('CSV…', lambda: self._ask_export('csv'))
        menu.addAction('Parquet…', lambda: self._ask_export('parquet'))
        menu.addAction('Grafiği PNG kaydet…', self._ask_png)
        menu.addSeparator()
        menu.addAction('Ortak klasöre yayınla…', self._ask_publish)
        self.export_button.setMenu(menu)
        self.reports_button = QToolButton()
        self.reports_button.setText('Raporlar ▾')
        self.reports_button.setPopupMode(QToolButton.InstantPopup)
        reports_menu = QMenu(self)
        reports_menu.addAction('Aç…', self._ask_open)
        reports_menu.addAction('Kaydet', self._ask_save)
        reports_menu.addAction('Farklı kaydet…', lambda: self._ask_save(force_name=True))
        reports_menu.addAction('Sil…', self._ask_delete)
        self.reports_button.setMenu(reports_menu)
        self.calc_button = QPushButton('ƒ Hesaplanan alan…')
        self.calc_button.clicked.connect(self._ask_calc)
        self.run_button = QPushButton('Çalıştır')
        self.run_button.clicked.connect(self.run)
        self.cancel_button = QPushButton('İptal')
        self.cancel_button.clicked.connect(self.cancel)
        self.cancel_button.setEnabled(False)
        top = QHBoxLayout()
        top.addWidget(QLabel('Dönem:'))
        top.addWidget(self.period_button)
        top.addStretch(1)
        for widget in (self.calc_button, self.run_button, self.cancel_button, self.new_button,
                       self.reports_button, self.export_button):
            top.addWidget(widget)

        self.shelves: dict[str, Shelf] = {}
        shelf_box = QVBoxLayout()
        for key, title in SHELVES:
            shelf = Shelf(key, self._dropped)
            shelf.customContextMenuRequested.connect(lambda pos, k=key: self._chip_menu(k, pos))
            self.shelves[key] = shelf
            row = QHBoxLayout()
            label = QLabel(title + ':')
            label.setFixedWidth(70)
            row.addWidget(label)
            row.addWidget(shelf, 1)
            shelf_box.addLayout(row)
        self.warning_label = QLabel('')
        self.warning_label.setWordWrap(True)
        self.warning_label.setStyleSheet('color: #9a5b00;')
        self.grid = QTableWidget()
        self.grid.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.grid.horizontalHeader().sectionClicked.connect(self._header_clicked)
        self.chart = ChartView()
        self.chart_kind_box = QComboBox()
        self.chart_kind_box.addItem('Sütun', 'bar')
        self.chart_kind_box.addItem('Çizgi', 'line')
        self.chart_kind_box.currentIndexChanged.connect(
            lambda _i: self.set_chart_kind(self.chart_kind_box.currentData()))
        chart_page = QWidget()
        chart_layout = QVBoxLayout(chart_page)
        chart_layout.setContentsMargins(0, 0, 0, 0)
        kind_row = QHBoxLayout()
        kind_row.addWidget(QLabel('Grafik türü:'))
        kind_row.addWidget(self.chart_kind_box)
        kind_row.addStretch(1)
        chart_layout.addLayout(kind_row)
        chart_layout.addWidget(self.chart, 1)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.grid, 'Tablo')
        self.tabs.addTab(chart_page, 'Grafik')
        self.tabs.currentChanged.connect(
            lambda i: setattr(self, 'view', 'chart' if i == 1 else 'table'))
        self.prev_button = QPushButton('◀ Önceki')
        self.prev_button.clicked.connect(lambda: self._page(-PAGE_SIZE))
        self.next_button = QPushButton('Sonraki ▶')
        self.next_button.clicked.connect(lambda: self._page(PAGE_SIZE))
        self.status_label = QLabel('Alanlar yükleniyor…')
        bottom = QHBoxLayout()
        bottom.addWidget(self.status_label, 1)
        bottom.addWidget(self.prev_button)
        bottom.addWidget(self.next_button)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.addLayout(top)
        right_layout.addLayout(shelf_box)
        right_layout.addWidget(self.warning_label)
        right_layout.addWidget(self.tabs, 1)
        right_layout.addLayout(bottom)
        splitter = QSplitter()
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setSizes([300, 1100])
        outer = QVBoxLayout(self)
        outer.addWidget(splitter)
        self._update_buttons()

    # ------------------------------------------------------------ workers
    @property
    def busy(self) -> bool:
        return self._jobs > 0 or self._timer.isActive()

    def _start(self, function, on_result, on_error=None) -> None:
        worker = FunctionWorker(function)
        key = id(worker)
        worker.setAutoDelete(False)
        self._workers[key] = worker
        self._jobs += 1

        def finished() -> None:
            self._workers.pop(key, None)
            self._jobs -= 1
            if isValid(self):
                self._update_buttons()

        def deliver(value: object) -> None:
            if isValid(self):
                on_result(value)

        def fail(text: str) -> None:
            if isValid(self):
                (on_error or self._failed)(text)

        worker.signals.result.connect(deliver)
        worker.signals.error.connect(fail)
        worker.signals.finished.connect(finished)
        self._update_buttons()
        self.pool.start(worker)

    def _failed(self, text: str) -> None:
        line = text.strip().splitlines()[-1] if text.strip() else 'Bilinmeyen hata'
        self.status_label.setText(f'Hata: {line.split(": ", 1)[-1]}')

    def _engine(self) -> QueryEngine:
        return QueryEngine(threads=self.config.desktop.query_threads,
                           schema_cache_dir=self.config.local_cache / 'query_schemas')

    # ------------------------------------------------------------- loading
    def reload(self) -> None:
        layout, catalog = self.layout_root, self.catalog

        def work():
            snapshot = ColumnDictionaryStore(layout).read()
            store = CommonFieldStore(layout)
            field_snapshot = store.read()
            fields = store.fields(field_snapshot)
            cards = store.meter_cards(field_snapshot)
            columns = load_columns(catalog)
            periods = periods_with_data(catalog)
            return snapshot, fields, columns, periods, cards

        self.status_label.setText('Alanlar yükleniyor…')
        self._start(work, self._loaded)

    def refresh_dictionary_display(self) -> None:
        self.reload()

    def _loaded(self, payload: object) -> None:
        snapshot, fields, columns, periods, cards = payload  # type: ignore[misc]
        self.meter_cards = list(cards)
        self.snapshot, self.common_fields, self.all_periods = snapshot, fields, periods
        self.fields = FieldCatalog.build(snapshot, fields, columns)
        if not self.spec.periods and periods:
            self.spec = replace(self.spec, periods=(periods[0],))
        self._fill_periods()
        self._fill_tree()
        self._render_shelves()
        self.ready = True
        self.status_label.setText('Alanı çift tıklayın veya rafa sürükleyin.')

    def _fill_periods(self) -> None:
        self.period_menu.clear()
        for period in self.all_periods:
            action = self.period_menu.addAction(period)
            action.setCheckable(True)
            action.setChecked(period in self.spec.periods)
            action.toggled.connect(lambda _on: self._periods_from_menu())
        self._period_text()

    def _period_text(self) -> None:
        periods = self.spec.periods
        text = periods[0] if len(periods) == 1 else (f'{periods[0]} +{len(periods) - 1}' if periods
                                                     else 'seçin')
        self.period_button.setText(text + ' ▾')

    def _periods_from_menu(self) -> None:
        chosen = tuple(sorted((a.text() for a in self.period_menu.actions() if a.isChecked()),
                              reverse=True))
        self.set_periods(chosen)

    def _fill_tree(self) -> None:
        self.tree.clear()
        if self.fields is None:
            return
        needle = self.search.text().strip().casefold()
        include_hidden = self.show_technical.isChecked()

        def add(parent, field, text):
            if needle and needle not in text.casefold() and needle not in field.key.casefold():
                return
            item = QTreeWidgetItem(parent, [f'{ROLE_ICONS.get(field.role, "")} {text}'])
            item.setData(0, REF_ROLE, ref_to_text(FieldRef(field.table, field.key)))
            item.setToolTip(0, f'{field.key} · {field.data_type or "ortak alan"}'
                            + (f' · {field.unit}' if field.unit else ''))

        common = QTreeWidgetItem(self.tree, ['★ Ortak alanlar'])
        for field in self.fields.common():
            add(common, field, field.label)
        common.setExpanded(True)
        for table in self.fields.tables():
            node = QTreeWidgetItem(self.tree, [table_by_key(*table).label])
            for field in self.fields.table_fields(*table, include_hidden=include_hidden):
                add(node, field, field.label)
            if needle:
                node.setExpanded(True)

    def field_labels(self) -> list[str]:
        if self.fields is None:
            return []
        labels = [f'★ {f.label}' for f in self.fields.common()]
        for table in self.fields.tables():
            labels += [f'{table_by_key(*table).label} / {f.label}'
                       for f in self.fields.table_fields(*table)]
        return labels

    # ------------------------------------------------------------- editing
    def _field(self, ref: FieldRef):
        try:
            return self.fields.find(ref.table, ref.key) if self.fields else None
        except KeyError:
            return None

    def _tree_ref(self, item) -> FieldRef | None:
        from lum_app.desktop.workspace_widgets import ref_from_text
        text = item.data(0, REF_ROLE) if item is not None else None
        return ref_from_text(text) if text else None

    def _tree_double_clicked(self, item, _column) -> None:
        ref = self._tree_ref(item)
        if ref is not None:
            self.activate_field(ref)

    def _tree_menu(self, pos) -> None:
        ref = self._tree_ref(self.tree.itemAt(pos))
        if ref is None:
            return
        menu = QMenu(self)
        menu.addAction('Satırlara ekle', lambda: self.add_to_shelf('rows', ref))
        menu.addAction('Sütunlara ekle', lambda: self.add_to_shelf('columns', ref))
        if ref.table is not None:
            menu.addAction('Değerlere ekle', lambda: self.add_to_shelf('values', ref))
        menu.addAction('Filtreye ekle…', lambda: self._dropped('filters', ref))
        menu.addSeparator()
        menu.addAction('Hesaplanan alan…', self._ask_calc)
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def activate_field(self, ref: FieldRef) -> None:
        field = self._field(ref)
        measure = field is not None and field.role == 'measure' and ref.table is not None
        self.add_to_shelf('values' if measure else 'rows', ref)

    def _dropped(self, shelf: str, ref: FieldRef) -> None:
        if shelf != 'filters':
            self.add_to_shelf(shelf, ref)
            return
        field = self._field(ref)
        dialog = FilterDialog(field.label if field else ref.key, FILTER_OPS, self,
                              on_fetch=lambda: self.fetch_values(ref))
        self._value_dialog = dialog
        try:
            if dialog.exec():
                op, values = dialog.result_values()
                self.add_filter(Filter(ref, op, values))
        finally:
            self._value_dialog = None
            self.cancel_values()

    def add_to_shelf(self, shelf: str, ref: FieldRef) -> None:
        if shelf == 'values':
            if ref.table is None:
                self.status_label.setText('Ortak alan değer olamaz; bir tablonun alanını seçin.')
                return
            field = self._field(ref)
            aggregation = field.aggregation if field and field.aggregation in AGGREGATIONS else 'sum'
            value = Value(ref, aggregation)
            if any(v.ref == ref and v.aggregation == aggregation and not v.label
                   for v in self.spec.values):
                return          # the same column twice would give two equal column names
            self._set(values=self.spec.values + (value,))
        elif shelf in ('rows', 'columns'):
            if any(d.ref == ref for d in self.spec.rows + self.spec.columns):
                return
            dims = getattr(self.spec, shelf) + (Dim(ref),)
            if shelf == 'columns':
                dims = dims[-1:]
            self._set(**{shelf: dims})

    def add_filter(self, item: Filter) -> None:
        self._set(filters=self.spec.filters + (item,))

    def add_value_filter(self, item: ValueFilter) -> None:
        self._set(value_filters=self.spec.value_filters + (item,))

    def add_calc(self, calc: Calc) -> None:
        if calc.level == 'row':
            self._set(calcs=self.spec.calcs + (calc,),
                      values=self.spec.values + (Value(FieldRef(calc.table, calc.name), 'sum',
                                                       calc.name + ' (Σ)'),))
        else:
            self._set(calcs=self.spec.calcs + (calc,))

    def remove_chip(self, shelf: str, index: int) -> None:
        if shelf == 'filters':
            items = list(self.spec.filters) + list(self.spec.value_filters) + list(self.spec.calcs)
            item = items[index]
            values = self.spec.values
            if isinstance(item, Calc) and item.level == 'row':
                values = tuple(v for v in values if v.ref != FieldRef(item.table, item.name))
            self._set(filters=tuple(f for f in self.spec.filters if f is not item),
                      value_filters=tuple(f for f in self.spec.value_filters if f is not item),
                      calcs=tuple(c for c in self.spec.calcs if c is not item), values=values)
            return
        items = list(getattr(self.spec, shelf))
        del items[index]
        self._set(**{shelf: tuple(items)})

    def set_aggregation(self, index: int, aggregation: str) -> None:
        values = list(self.spec.values)
        values[index] = replace(values[index], aggregation=aggregation)
        self._set(values=tuple(values))

    def set_unit(self, index: int, unit: str) -> None:
        values = list(self.spec.values)
        values[index] = replace(values[index], unit_to=unit)
        self._set(values=tuple(values))

    def set_grain(self, shelf: str, index: int, grain: str) -> None:
        dims = list(getattr(self.spec, shelf))
        dims[index] = replace(dims[index], grain=grain)
        self._set(**{shelf: tuple(dims)})

    def set_periods(self, periods) -> None:
        self._set(periods=tuple(periods))
        self._period_text()

    def new_report(self) -> None:
        self.cancel()
        self.spec = ReportSpec(periods=self.spec.periods)
        self.result, self.result_rows, self.last_warnings = None, None, ()
        self.report_name, self.report_shared, self.open_messages = '', False, []
        self.chart.clear()
        self.auto_run = True
        self._render_shelves()
        self._show_rows([], ())
        self.warning_label.setText('')
        self.status_label.setText('Yeni rapor.')

    def _set(self, **changes) -> None:
        self.spec = replace(self.spec, **changes)
        self._render_shelves()
        self._schedule()

    # ------------------------------------------------------------- chips
    def _value_text(self, value: Value) -> str:
        if value.label:
            return value.label
        field = self._field(value.ref)
        if field is None:
            return value.ref.key
        text = default_label(value, field, table_by_key(*value.ref.table).label)
        return text + (f' → {value.unit_to}' if value.unit_to else '')

    def _dim_text(self, dim: Dim) -> str:
        field = self._field(dim.ref)
        name = field.label if field else dim.ref.key
        if dim.ref.table is None:
            name = '★ ' + name
        return name + (f' ({GRAIN_LABELS[dim.grain].lower()})' if dim.grain else '')

    def _render_shelves(self) -> None:
        texts = {
            'rows': [self._dim_text(d) for d in self.spec.rows],
            'columns': [self._dim_text(d) for d in self.spec.columns],
            'values': [self._value_text(v) for v in self.spec.values],
            'filters': ([self._filter_text(f) for f in self.spec.filters]
                        + [f'{f.label} {f.op} {", ".join(f.values)}' for f in self.spec.value_filters]
                        + [f'ƒ {c.name} = {c.formula}' for c in self.spec.calcs]),
        }
        for key, shelf in self.shelves.items():
            shelf.clear()
            for text in texts[key]:
                QListWidgetItem(text, shelf)
        self._update_buttons()

    def _filter_text(self, item: Filter) -> str:
        from lum_app.desktop.workspace_widgets import OP_LABELS
        field = self._field(item.ref)
        name = field.label if field else item.ref.key
        scope = '' if item.ref.table is None else f' (yalnız {table_by_key(*item.ref.table).label})'
        return f'{name} {OP_LABELS[item.op]} {", ".join(item.values)}{scope}'.strip()

    def _chip_menu(self, shelf: str, pos) -> None:
        widget = self.shelves[shelf]
        item = widget.itemAt(pos)
        if item is None:
            return
        index = widget.row(item)
        menu = QMenu(self)
        if shelf == 'values':
            aggregation = menu.addMenu('Toplama')
            for agg in AGGREGATIONS:
                aggregation.addAction(AGG_LABELS[agg], lambda a=agg: self.set_aggregation(index, a))
            unit = menu.addMenu('Birim')
            unit.addAction('Kaynak birimi', lambda: self.set_unit(index, ''))
            for step in UNIT_STEPS:
                unit.addAction(step, lambda s=step: self.set_unit(index, s))
            menu.addAction('Bu değere filtre…', lambda: self._ask_value_filter(index))
        if shelf in ('rows', 'columns'):
            dim = getattr(self.spec, shelf)[index]
            field = self._field(dim.ref)
            if field is not None and field.role == 'time':
                grain = menu.addMenu('Zaman kademesi')
                for key in GRAINS:
                    grain.addAction(GRAIN_LABELS[key], lambda g=key: self.set_grain(shelf, index, g))
        menu.addAction('Kaldır', lambda: self.remove_chip(shelf, index))
        menu.exec(widget.viewport().mapToGlobal(pos))

    def _ask_value_filter(self, index: int) -> None:
        label = self._value_text(self.spec.values[index])
        dialog = FilterDialog(label, VALUE_FILTER_OPS, self)
        if dialog.exec():
            op, values = dialog.result_values()
            if not self.spec.values[index].label:
                values_list = list(self.spec.values)
                values_list[index] = replace(values_list[index], label=label)
                self.spec = replace(self.spec, values=tuple(values_list))
            self.add_value_filter(ValueFilter(label, op, values))

    def _ask_calc(self) -> None:
        if self.fields is None:
            return
        tables = [(t, table_by_key(*t).label) for t in self.fields.tables()]
        labels = [self._value_text(v) for v in self.spec.values]
        dialog = CalcDialog(tables, labels, self)
        if dialog.exec():
            calc = dialog.calc()
            if calc.name and calc.formula:
                # Summary formulas refer to the values by their shown labels.
                values = tuple(v if v.label else replace(v, label=self._value_text(v))
                               for v in self.spec.values)
                self.spec = replace(self.spec, values=values)
                self.add_calc(calc)

    # ------------------------------------------------------------- running
    def _schedule(self) -> None:
        self._timer.stop()
        if not self.ready:
            return
        self._timer.start(max(0, int(self.auto_run_delay_ms)))
        self._update_buttons()

    def run(self) -> None:
        self._timer.stop()
        self._execute(force=True)

    def cancel(self) -> None:
        self._timer.stop()
        self._generation += 1
        if self._cancel is not None:
            self._cancel.cancel()
            self._cancel = None
        if isValid(self):
            self._update_buttons()
            self.status_label.setText('İptal edildi.')

    def _execute(self, force: bool) -> None:
        if self.fields is None:
            return
        problems = self.spec.validate()
        if problems:
            self.result, self.result_rows = None, None
            self._show_rows([], ())
            self.warning_label.setText(' · '.join(problems))
            self.status_label.setText('Rapor eksik.')
            return
        if self._cancel is not None:
            self._cancel.cancel()
        self._generation += 1
        generation = self._generation
        cancel = QueryCancel()
        self._cancel = cancel
        spec, fields, snapshot, common = self.spec, self.fields, self.snapshot, self.common_fields
        config, layout, catalog = self.config, self.layout_root, self.catalog
        cache = self.config.local_cache
        cards = tuple(self.meter_cards)

        def work():
            engine = self._engine()
            plan = plan_report(spec, fields, catalog, engine, config, snapshot, common,
                               meter_cards=cards)
            if plan.heavy and not force:
                return generation, plan, None, None
            if _ensure_local(plan, catalog, layout, cancel):
                # the SQL holds file paths: plan again so it reads the local copies
                plan = plan_report(spec, fields, catalog, engine, config, snapshot, common,
                                   meter_cards=cards)
            try:
                result = run_report(plan, engine, layout, cache, cancel)
            except QueryCancelledError:
                return generation, plan, 'cancelled', None
            page = engine.page(f"SELECT * FROM read_parquet('{_path(result.path)}')",
                               limit=PAGE_SIZE, offset=0, exact_count=False)
            return generation, plan, result, page

        self.status_label.setText('Hesaplanıyor…')
        self._start(work, self._finished, self._run_failed)

    def _run_failed(self, text: str) -> None:
        last = text.strip().splitlines()[-1] if text.strip() else ''
        if 'QueryCancelledError' in last:
            self.status_label.setText('İptal edildi.')
            return
        if 'PlanError' in last:
            self.warning_label.setText(last.split(': ', 1)[-1])
            self.status_label.setText('Rapor planlanamadı.')
            return
        self._failed(text)

    def _finished(self, payload: object) -> None:
        generation, plan, result, page = payload  # type: ignore[misc]
        if generation != self._generation:
            return
        self._cancel = None
        if result == 'cancelled':
            self.status_label.setText('İptal edildi.')
            self._update_buttons()
            return
        self.auto_run = not plan.heavy
        if result is None:
            self.last_warnings = plan.warnings
            self.warning_label.setText(' · '.join(self.open_messages + list(plan.warnings)))
            self.status_label.setText('Saatlik tablo: çalıştırmak için Çalıştır\'a basın.')
            self._update_buttons()
            return
        self.result = result
        self.last_warnings = result.warnings
        self.warning_label.setText(' · '.join(self.open_messages + list(result.warnings)))
        self._offset = 0
        self._order = None
        self._dims = len(plan.dims)
        self.result_rows = [tuple(r) for r in page.rows]
        self._show_rows(result.columns, page.rows)
        self.chart.show_result(result.columns, self.result_rows, kind=self.chart_kind, dims=self._dims)
        self.status_label.setText(f'{result.rows:,} satır · {result.seconds:.1f} sn'.replace(',', '.'))
        self._update_buttons()

    def _page(self, delta: int) -> None:
        if self.result is None:
            return
        offset = max(0, min(self._offset + delta, max(0, self.result.rows - 1)))
        path, columns, order = self.result.path, self.result.columns, self._order

        def work():
            return offset, self._engine().page(f"SELECT * FROM read_parquet('{_path(path)}')",
                                               limit=PAGE_SIZE, offset=offset, exact_count=False,
                                               order_by=order[0] if order else None,
                                               descending=order[1] if order else False)

        def done(payload):
            self._offset, page = payload
            self._show_rows(columns, page.rows)
            self._update_buttons()
        self._start(work, done)

    def _show_rows(self, columns, rows) -> None:
        self.grid.clear()
        self.grid.setColumnCount(len(columns))
        self.grid.setHorizontalHeaderLabels(list(columns))
        self.grid.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, value in enumerate(row):
                text = '' if value is None else (f'{value:,.6g}'.replace(',', ' ')
                                                 if isinstance(value, float) else str(value))
                item = QTableWidgetItem(text)
                if isinstance(value, (int, float)):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.grid.setItem(r, c, item)
        self.grid.resizeColumnsToContents()

    def _update_buttons(self) -> None:
        running = self._jobs > 0
        self.cancel_button.setEnabled(running or self._timer.isActive())
        self.run_button.setEnabled(not running and self.ready)
        self.run_button.setVisible(not self.auto_run)
        has_result = self.result is not None
        self.export_button.setEnabled(has_result and not running)
        self.prev_button.setEnabled(has_result and self._offset > 0)
        self.next_button.setEnabled(has_result and self._offset + PAGE_SIZE < (self.result.rows
                                                                               if has_result else 0))

    # ------------------------------------------------------------- view
    def set_view(self, view: str) -> None:
        self.tabs.setCurrentIndex(1 if view == 'chart' else 0)
        self.view = view

    def set_chart_kind(self, kind: str) -> None:
        self.chart_kind = kind if kind in ('bar', 'line') else 'bar'
        index = self.chart_kind_box.findData(self.chart_kind)
        if index != self.chart_kind_box.currentIndex():
            self.chart_kind_box.blockSignals(True)
            self.chart_kind_box.setCurrentIndex(index)
            self.chart_kind_box.blockSignals(False)
        if self.result is not None and self.result_rows is not None:
            self.chart.show_result(self.result.columns, self.result_rows, kind=self.chart_kind,
                                   dims=self._dims)

    def _header_clicked(self, section: int) -> None:
        if self.result is None or section >= len(self.result.columns):
            return
        column = self.result.columns[section]
        descending = bool(self._order and self._order[0] == column and not self._order[1])
        self.sort_by(column, descending=descending)

    def sort_by(self, column: str, *, descending: bool = False) -> None:
        if self.result is None:
            return
        path, columns = self.result.path, self.result.columns

        def work():
            return self._engine().page(f"SELECT * FROM read_parquet('{_path(path)}')",
                                       limit=PAGE_SIZE, offset=0, exact_count=False,
                                       order_by=column, descending=descending)

        def done(page):
            self._order, self._offset = (column, descending), 0
            self.result_rows = [tuple(r) for r in page.rows]
            self._show_rows(columns, page.rows)
            self._update_buttons()
        self._start(work, done)

    # ------------------------------------------------------------- reports
    def report_list(self):
        try:
            return self.reports.list()
        except OSError:
            return []

    def save_report(self, name: str, *, shared: bool) -> None:
        spec, chart = self.spec, {'kind': self.chart_kind, 'view': self.view}
        store = self.reports

        def work():
            try:
                store.save(name, spec, chart, shared=shared)
                return None
            except TemplateError as exc:
                return str(exc)

        def done(error):
            if error:
                self._notify('Rapor kaydedilemedi', error)
                return
            self.report_name, self.report_shared = name.strip(), shared
            self.status_label.setText(f'Kaydedildi: {name} ({"ortak" if shared else "kişisel"})')
        self._start(work, done)

    def open_report(self, name: str, *, shared: bool) -> None:
        store = self.reports

        def work():
            try:
                return 'ok', store.load(name, shared=shared)
            except TemplateError as exc:
                return 'error', str(exc)

        def done(payload):
            status, value = payload
            if status != 'ok':
                self._notify('Rapor açılamadı', value)
                return
            spec, chart = value
            if self.fields is not None:
                spec, messages = prune_spec(spec, self.fields, self.common_fields)
            else:
                messages = []
            self.cancel()
            self.spec = spec if spec.periods else replace(spec, periods=self.spec.periods)
            self.report_name, self.report_shared = name, shared
            self.open_messages = messages
            self.set_chart_kind(chart.get('kind', 'bar'))
            self._fill_periods()
            self._render_shelves()
            self.warning_label.setText(' · '.join(messages))
            self.status_label.setText(f'Açıldı: {name}')
            self._schedule()
        self._start(work, done)

    def delete_report(self, name: str, *, shared: bool) -> None:
        store = self.reports

        def work():
            try:
                store.delete(name, shared=shared)
                return None
            except TemplateError as exc:
                return str(exc)

        def done(error):
            if error:
                self._notify('Rapor silinemedi', error)
                return
            if (self.report_name, self.report_shared) == (name, shared):
                self.report_name = ''
            self.status_label.setText(f'Silindi: {name}')
        self._start(work, done)

    def _notify(self, title: str, text: str) -> None:
        self.status_label.setText(f'{title}: {text}')
        if self.isVisible():
            QMessageBox.warning(self, title, text)

    def _pick_report(self, title: str):
        reports = self.report_list()
        if not reports:
            QMessageBox.information(self, title, 'Kayıtlı rapor yok.')
            return None
        labels = [f'{r.name}  ({"ortak · " + r.owner if r.shared else "kişisel"})' for r in reports]
        label, ok = QInputDialog.getItem(self, title, 'Rapor:', labels, 0, False)
        return reports[labels.index(label)] if ok else None

    def _ask_open(self) -> None:
        report = self._pick_report('Rapor aç')
        if report is not None:
            self.open_report(report.name, shared=report.shared)

    def _ask_delete(self) -> None:
        report = self._pick_report('Rapor sil')
        if report is not None and QMessageBox.question(
                self, 'Rapor sil', f'"{report.name}" silinsin mi?') == QMessageBox.Yes:
            self.delete_report(report.name, shared=report.shared)

    def _ask_save(self, force_name: bool = False) -> None:
        if self.report_name and not force_name:
            self.save_report(self.report_name, shared=self.report_shared)
            return
        name, ok = QInputDialog.getText(self, 'Raporu kaydet', 'Rapor adı:', text=self.report_name)
        if not ok or not name.strip():
            return
        where, ok = QInputDialog.getItem(self, 'Raporu kaydet', 'Nereye:',
                                         ['Kişisel (yalnız bu bilgisayar)', 'Ortak klasör (ekip)'],
                                         1 if self.report_shared else 0, False)
        if ok:
            self.save_report(name.strip(), shared=where.startswith('Ortak'))

    # ------------------------------------------------------------- value picker
    def fetch_values(self, ref: FieldRef) -> None:
        if self.fields is None:
            return
        self.cancel_values()
        cancel = QueryCancel()
        self._values_cancel = cancel
        spec = self.spec if self.spec.periods else replace(self.spec, periods=tuple(self.all_periods[:1]))
        fields, snapshot, common = self.fields, self.snapshot, self.common_fields
        catalog, config, layout, cache = self.catalog, self.config, self.layout_root, self.config.local_cache

        def work():
            engine = self._engine()
            sql, run_ids = distinct_values_sql(ref, spec, fields, catalog, engine, config, snapshot,
                                               common)
            if not sql:
                return cancel, []
            try:
                with run_read_lease(layout, run_ids):
                    result = materialize(engine, sql, cache, cancel=cancel)
            except QueryCancelledError:
                return cancel, None
            connection = engine.connect()
            try:
                rows = connection.execute(
                    f"SELECT v FROM read_parquet('{_path(result.path)}')").fetchall()
            finally:
                connection.close()
            return cancel, [str(r[0]) for r in rows]

        def done(payload):
            owner, values = payload
            if owner is not self._values_cancel:
                return
            self._values_cancel = None
            self.picked_values = values or []
            if self._value_dialog is not None and isValid(self._value_dialog):
                self._value_dialog.set_choices(self.picked_values)
        self.picked_values = []
        self._start(work, done)

    def cancel_values(self) -> None:
        if self._values_cancel is not None:
            self._values_cancel.cancel()
            self._values_cancel = None

    # ------------------------------------------------------------- export
    def _ask_export(self, fmt: str) -> None:
        if self.result is None:
            return
        suffix = {'xlsx': 'Excel (*.xlsx)', 'csv': 'CSV (*.csv)', 'parquet': 'Parquet (*.parquet)'}[fmt]
        path, _ = QFileDialog.getSaveFileName(self, 'Dışa aktar', f'rapor.{fmt}', suffix)
        if path:
            self.export(Path(path), fmt)

    def export(self, path: Path, fmt: str) -> None:
        if self.result is None:
            return
        source = self.result.path

        def work():
            return export_report(self._engine(), source, Path(path), fmt)

        self.status_label.setText('Dışa aktarılıyor…')
        self._start(work, lambda rows: self.status_label.setText(
            f'{int(rows):,} satır yazıldı: {path}'.replace(',', '.')),
            lambda text: self._export_failed(text))

    def _export_failed(self, text: str) -> None:
        line = text.strip().splitlines()[-1] if text.strip() else ''
        message = line.split(': ', 1)[-1]
        self.status_label.setText(f'Dışa aktarılamadı: {message}')
        if 'Excel' in message:
            QMessageBox.warning(self, 'Dışa aktar', message)

    def _ask_png(self) -> None:
        if self.result is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, 'Grafiği kaydet', 'grafik.png', 'PNG (*.png)')
        if path:
            self.set_view('chart')
            ok = self.chart.save_png(Path(path))
            self.status_label.setText(f'Grafik kaydedildi: {path}' if ok else 'Grafik kaydedilemedi')

    def _ask_publish(self) -> None:
        if self.result is None:
            return
        dialog = PublishDialog(publish_topics(self.layout_root), self)
        if not dialog.exec():
            return
        topic, name, fmt = dialog.topic.currentText(), dialog.name.text(), dialog.fmt.currentData()
        source, spec = self.result.path, self.spec

        def work():
            return publish_report(self._engine(), self.layout_root, source, topic=topic, name=name,
                                  fmt=fmt, description={'report': spec.to_dict()})

        self._start(work, lambda payload: self.status_label.setText(
            f'Yayınlandı: {payload[0]} ({payload[1]} satır)'))


def _ensure_local(plan, catalog, layout, cancel) -> bool:
    """Copy the plan's runs to the local mirror (v0.1.50); True when something was copied."""
    from lum_app.storage.mirror import default_mirror
    mirror = default_mirror()
    if mirror is None or not plan.sources:
        return False
    by_run: dict[str, set[str]] = {}
    for run_id, dataset in plan.sources:
        by_run.setdefault(run_id, set()).add(dataset)
    copied = False
    for run_id, datasets in by_run.items():
        try:
            run = catalog.get(run_id)
        except Exception:
            continue

        class _Flag:
            @staticmethod
            def is_set():
                return bool(cancel.cancelled)
        result = mirror.ensure(catalog, layout, [run], sorted(datasets), cancel=_Flag(),
                               progress=lambda *a: None)
        if result.cancelled or cancel.cancelled:
            raise QueryCancelledError('Sorgu iptal edildi')
        copied = copied or result.copied_files > 0
    return copied


def _path(path: Path) -> str:
    return str(path).replace("'", "''")
