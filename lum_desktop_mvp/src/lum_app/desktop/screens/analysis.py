"""7 Analiz ve Raporlama (v0.1.42 D2a, v0.1.43 tables/joins/publish).

A BI-like workspace on top of the screens' data: tables (any source, any
periods) joined or stacked with each other,
add Turkish Excel-style formula columns, filter rows with a formula, summarise
(group, measures, pivot) and compute formulas on the summary. "Çalıştır"
computes the result once into a local Parquet file; the table below pages,
sorts and filters that file, and exports it to Excel, CSV or Parquet.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QTabWidget, QVBoxLayout, QWidget,
)

from lum_app.analysis.formula import FormulaError, compile_formula
from lum_app.analysis import pipeline
from lum_app.analysis.joins import combine_tables
from lum_app.analysis.presets import build_preset, preset_names
from lum_app.analysis.publish import publish_result, topics
from lum_app.analysis.results import MaterializedResult, export_result
from lum_app.analysis.sources import (
    available_periods, available_sources, build_source, resolve_run_ids, source_label,
)
from lum_app.analysis.spec import (
    JOIN_KINDS, KEY_RULES, MAX_PIVOT_VALUES, AnalysisSpec, CalcColumn, JoinStep, Measure,
    SourceSpec, TableSpec,
)
from lum_app.analysis.templates import AnalysisTemplateStore, TemplateError
from lum_app.config import AppConfig
from lum_app.desktop.analysis_dialogs import (
    FormulaDialog, JoinDialog, MeasureDialog, OpenAnalysisDialog, PublishDialog,
    SaveAnalysisDialog, TableDialog,
)
from lum_app.desktop.screens.base import ExplorerPage
from lum_app.desktop.workers import FunctionWorker
from lum_app.errors import DatasetNotFoundError, QueryCancelledError
from lum_app.paths import RootLayout
from lum_app.storage.column_presentation import column_headers
from lum_app.storage.query import ColumnInfo, QueryCancel, quote_identifier
from lum_app.storage.run_use import run_read_lease

USER_ERRORS = (FormulaError, DatasetNotFoundError, TemplateError)


class AnalysisPage(ExplorerPage):
    TITLE = '7  Analiz ve Raporlama'

    def __init__(self, config: AppConfig, layout: RootLayout) -> None:
        super().__init__(
            config, layout, self.TITLE,
            'Tablolar ekleyip birleştirin; formüllü sütunlar, formül filtresi ve özet/pivot ekleyip '
            'Çalıştır\'a basın. Sonuç bilgisayarınızda bir kez hesaplanır; aşağıdaki tabloda '
            'sayfalanır, filtrelenir ve Excel/CSV/Parquet olarak dışa aktarılır.',
        )
        self.templates = AnalysisTemplateStore(config.local_cache, layout)
        self._tables: list[TableSpec] = []
        self._joins: list[JoinStep] = []
        self._table_columns: dict[str, tuple[ColumnInfo, ...]] = {}
        self._audits: tuple = ()
        self._source_options: list = []
        self._calcs: list[CalcColumn] = []
        self._post_calcs: list[CalcColumn] = []
        self._group_by: list[str] = []
        self._measures: list[Measure] = []
        self._base_columns: tuple[ColumnInfo, ...] = ()
        self._base_key: tuple | None = None
        self._result: MaterializedResult | None = None
        self._result_spec: AnalysisSpec | None = None
        self._result_text = ''
        self._run_cancel: QueryCancel | None = None
        self._run_token = 0
        self._analysis_name = ''
        self._query_after_schema = False
        self.running = False

        self.tabs = QTabWidget()
        self.tabs.setMaximumHeight(250)
        self.tabs.addTab(self._build_tables_tab(), '1 Tablolar')
        self.tabs.addTab(self._build_join_tab(), '2 Birleştirme')
        self.tabs.addTab(self._build_calc_tab(), '3 Hesaplanan Sütunlar')
        self.tabs.addTab(self._build_filter_tab(), '4 Satır Filtresi')
        self.tabs.addTab(self._build_summary_tab(), '5 Özet / Pivot')

        self.run_button = QPushButton('▶ Çalıştır')
        self.run_button.setObjectName('primaryButton')
        self.cancel_run_button = QPushButton('İptal')
        self.cancel_run_button.setEnabled(False)
        self.new_button = QPushButton('Yeni')
        self.open_button = QPushButton('Aç…')
        self.preset_button = QPushButton('Hazır…')
        self.preset_button.setToolTip('Hazır tarifler: 1+2 ve 4+5 birleştirmeleri (düzenlenebilir)')
        self.save_button = QPushButton('Kaydet…')
        self.csv_button = QPushButton("CSV'ye Aktar")
        self.parquet_button = QPushButton("Parquet'e Aktar")
        self.publish_button = QPushButton('Ortak Klasöre Yayınla…')
        self.publish_button.setToolTip('Sonucu yayin\\<Konu>\\ altına CSV/Parquet olarak koyar (ör. Oracle DV için)')
        for button in (self.csv_button, self.parquet_button, self.publish_button):
            button.setEnabled(False)
        self.run_status = QLabel('Henüz çalıştırılmadı')
        self.run_status.setWordWrap(True)
        bar = QHBoxLayout()
        for widget in (self.run_button, self.cancel_run_button, self.new_button, self.open_button,
                       self.preset_button, self.save_button):
            bar.addWidget(widget)
        bar.addWidget(self.run_status, 1)
        bar.addWidget(self.csv_button)
        bar.addWidget(self.parquet_button)
        bar.addWidget(self.publish_button)
        builder = QWidget()
        builder_box = QVBoxLayout(builder)
        builder_box.setContentsMargins(0, 0, 0, 0)
        builder_box.addWidget(self.tabs)
        builder_box.addLayout(bar)
        self.source_controls_layout.addWidget(builder)

        self.query_button.setText('Sonucu Sorgula')
        self.query_button.setToolTip('Hesaplanmış sonucu aşağıdaki filtrelerle yeniden sayfalar')
        self.base_timer = QTimer(self)
        self.base_timer.setSingleShot(True)
        self.base_timer.setInterval(300)
        self.base_timer.timeout.connect(self._load_base_columns)

        self.run_button.clicked.connect(self.run_analysis)
        self.cancel_run_button.clicked.connect(self.cancel_run)
        self.new_button.clicked.connect(self.new_analysis)
        self.open_button.clicked.connect(self.open_analysis)
        self.save_button.clicked.connect(self.save_analysis)
        self.csv_button.clicked.connect(lambda: self.export_file('csv'))
        self.parquet_button.clicked.connect(lambda: self.export_file('parquet'))
        self.publish_button.clicked.connect(self.publish)
        self.preset_button.clicked.connect(self.open_preset)
        self.reload()

    # ------------------------------------------------------------ builders
    def _build_tables_tab(self) -> QWidget:
        tab, self.table_list = self._list_with_buttons(
            'Her tablo bir kaynak ve dönem(ler)dir. Aynı kaynak farklı dönemlerle de eklenebilir. '
            'İlk tablo birleştirmenin sol tarafıdır:',
            self.add_table, self.edit_table, self.remove_table, self.move_table)
        self.base_label = QLabel('Tablo ekleyin')
        self.base_label.setWordWrap(True)
        tab.layout().itemAt(0).layout().addWidget(self.base_label)
        return tab

    def _build_join_tab(self) -> QWidget:
        tab, self.join_list = self._list_with_buttons(
            'Tablolar sırayla birleştirilir: (1. ⟷ 2.) ⟷ 3. … Alt alta ekleme de seçilebilir:',
            self.add_join, self.edit_join, self.remove_join, None)
        self.audit_button = QPushButton('Eşleşme Raporu')
        self.audit_button.setEnabled(False)
        self.audit_button.clicked.connect(self.show_audit)
        tab.layout().itemAt(1).layout().insertWidget(3, self.audit_button)
        return tab

    def _list_with_buttons(self, title: str, add, edit, remove, move=None):
        tab = QWidget()
        box = QHBoxLayout(tab)
        widget = QListWidget()
        side = QVBoxLayout()
        buttons = []
        for label, slot in (('Ekle…', add), ('Düzenle…', edit), ('Sil', remove)):
            if slot is None:
                continue
            button = QPushButton(label)
            button.clicked.connect(slot)
            side.addWidget(button)
            buttons.append(button)
        if move is not None:
            for label, step in (('▲', -1), ('▼', 1)):
                button = QPushButton(label)
                button.clicked.connect(lambda _c=False, s=step: move(s))
                side.addWidget(button)
        side.addStretch(1)
        column = QVBoxLayout()
        if title:
            column.addWidget(QLabel(title))
        column.addWidget(widget, 1)
        box.addLayout(column, 1)
        box.addLayout(side)
        if edit is not None:
            widget.itemDoubleClicked.connect(lambda _i: edit())
        return tab, widget

    def _build_calc_tab(self) -> QWidget:
        tab, self.calc_list = self._list_with_buttons(
            'Kaynak sütunlarından formülle yeni sütunlar (sırayla hesaplanır; sonraki formül öncekini kullanabilir):',
            self.add_calc, self.edit_calc, self.remove_calc, self.move_calc)
        return tab

    def _build_filter_tab(self) -> QWidget:
        tab = QWidget()
        box = QVBoxLayout(tab)
        self.row_filter_edit = QLineEdit()
        self.row_filter_edit.setPlaceholderText(
            'Ör. VE([Okuma Tipi] = "Saatlik"; MUTLAK(ZSKOR([Üretim]; [meterId])) > 3)')
        edit = QPushButton('Formül Düzenleyici…')
        edit.clicked.connect(self.edit_row_filter)
        self.row_filter_edit.textChanged.connect(lambda _t: self._mark_dirty())
        row = QHBoxLayout()
        row.addWidget(self.row_filter_edit, 1)
        row.addWidget(edit)
        box.addWidget(QLabel('Yalnız koşulu sağlayan satırlar özete ve sonuca girer '
                             '(boş bırakılırsa tüm satırlar). Grup işlevleri (ZSKOR, GRUPORTALAMA…) '
                             'filtrelenmeden önceki tüm satırlar üzerinden hesaplanır.'))
        box.addLayout(row)
        box.addStretch(1)
        return tab

    def _build_summary_tab(self) -> QWidget:
        tab = QWidget()
        grid = QHBoxLayout(tab)
        group_tab, self.group_list = self._list_with_buttons(
            'Grupla (satırlar):', self.add_group, None, self.remove_group, self.move_group)
        measure_tab, self.measure_list = self._list_with_buttons(
            'Ölçüler (değerler):', self.add_measure, None, self.remove_measure, None)
        post_tab, self.post_list = self._list_with_buttons(
            'Özet sonrası formüller:', self.add_post_calc, self.edit_post_calc, self.remove_post_calc, None)
        self.pivot_combo = QComboBox()
        self.pivot_combo.setToolTip(
            f'Seçilen sütunun her farklı değeri ayrı bir sütun olur (en fazla {MAX_PIVOT_VALUES}).')
        pivot = QVBoxLayout()
        pivot.addWidget(QLabel('Sütunlara yay (pivot):'))
        pivot.addWidget(self.pivot_combo)
        pivot.addStretch(1)
        grid.addWidget(group_tab, 3)
        grid.addWidget(measure_tab, 3)
        grid.addLayout(pivot, 2)
        grid.addWidget(post_tab, 3)
        self.pivot_combo.currentIndexChanged.connect(lambda _i: self._mark_dirty())
        return tab

    # -------------------------------------------------------------- state
    def view_scope(self) -> str:
        return f'AnalysisPage:{self._analysis_name or "adsiz"}'

    def source_run_ids(self) -> tuple[str, ...]:
        return ()   # the result table reads a local Parquet file

    def build_source_sql(self) -> str:
        if self._result is None or not self._result.path.is_file():
            raise DatasetNotFoundError("Önce analizi Çalıştır'ın.")
        return self.engine.parquet_source([self._result.path])

    def source_spec(self) -> SourceSpec:
        return self._tables[0].source if self._tables else SourceSpec()

    def current_spec(self) -> AnalysisSpec:
        pivot = self.pivot_combo.currentData()
        return AnalysisSpec(
            tables=list(self._tables), joins=list(self._joins), calcs=list(self._calcs),
            row_filter=self.row_filter_edit.text().strip(), group_by=list(self._group_by),
            measures=list(self._measures), pivot_column=pivot or None,
            post_calcs=list(self._post_calcs))

    def _joined(self) -> bool:
        return any(j.how != 'union' for j in self._joins)

    def dictionary_sources(self):
        sources = []
        joined = self._joined()
        for table in self._tables:
            prefix = f'{table.alias}.' if joined else ''
            spec = table.source
            if spec.kind == 'merge12':
                sources += [(f'{prefix}summary__', 'monthly_summary', spec.dataset),
                            (f'{prefix}meter__', 'approved_meter', 'approved_meter_normalized'),
                            (f'{prefix}meter__', 'approved_meter', 'approved_meter')]
            elif spec.kind:
                sources.append((prefix, spec.group, spec.dataset))
        return tuple(sources)

    def _labels(self, columns) -> dict[str, str]:
        return column_headers(columns, self._dictionary_snapshot or {}, self.dictionary_sources())

    def _columns_after_calcs(self, upto: int | None = None) -> list[ColumnInfo]:
        """Base columns + calculated columns before ``upto`` (types inferred locally)."""
        columns = list(self._base_columns)
        type_sql = {'number': 'DOUBLE', 'text': 'VARCHAR', 'boolean': 'BOOLEAN',
                    'time': 'TIMESTAMP', 'date': 'DATE', 'any': 'VARCHAR'}
        for calc in self._calcs[:upto]:
            try:
                kind = compile_formula(calc.formula, columns).type
            except FormulaError:
                kind = 'any'
            columns.append(ColumnInfo(calc.name, type_sql[kind]))
        return columns

    def _summary_columns(self) -> list[ColumnInfo]:
        columns = {c.name: c for c in self._columns_after_calcs()}
        out = [columns[g] for g in self._group_by if g in columns]
        out += [ColumnInfo(m.output_name(), 'DOUBLE') for m in (self._measures or [Measure('', 'rows')])]
        for calc in self._post_calcs:
            out.append(ColumnInfo(calc.name, 'DOUBLE'))
        return out

    def _mark_dirty(self) -> None:
        # Compare with the definition that produced the shown result, so a
        # background column reload never flags an unchanged analysis.
        if self._result is None or self.running:
            return
        if self.current_spec() != self._result_spec:
            self.run_status.setText('Tanım değişti; güncel sonuç için Çalıştır\'a basın.')
        elif self._result_text:
            self.run_status.setText(self._result_text)

    def _refresh_lists(self) -> None:
        self.calc_list.clear()
        for calc in self._calcs:
            self.calc_list.addItem(f'{calc.name} = {calc.formula}')
        self.post_list.clear()
        for calc in self._post_calcs:
            self.post_list.addItem(f'{calc.name} = {calc.formula}')
        labels = self._labels(self._columns_after_calcs())
        self.group_list.clear()
        for name in self._group_by:
            self.group_list.addItem(labels.get(name, name))
        self.measure_list.clear()
        for measure in self._measures:
            self.measure_list.addItem(measure.output_name())
        current = self.pivot_combo.currentData()
        self.pivot_combo.blockSignals(True)
        self.pivot_combo.clear()
        self.pivot_combo.addItem('(yok)', '')
        for column in self._columns_after_calcs():
            if column.name not in self._group_by:
                self.pivot_combo.addItem(labels.get(column.name, column.name), column.name)
        index = self.pivot_combo.findData(current or '')
        self.pivot_combo.setCurrentIndex(max(0, index))
        self.pivot_combo.blockSignals(False)
        self._mark_dirty()

    # ------------------------------------------------- source and periods
    def reload(self) -> None:
        """Memory-only refresh of the available sources (background catalog)."""
        self._source_options = available_sources(self.catalog.list_runs())
        self._refresh_tables()

    def _periods_for(self, kind: str, group: str, dataset: str) -> list[str]:
        return available_periods(self.catalog.list_runs(), kind, group, dataset)

    def _refresh_tables(self) -> None:
        self.table_list.clear()
        for table in self._tables:
            periods = ', '.join(table.source.periods)
            self.table_list.addItem(f'{table.alias} — {source_label(table.source)} · {periods}')
        self.join_list.clear()
        left = self._tables[0].alias if self._tables else ''
        for join in self._joins:
            keys = ' VE '.join(f'{k.left} = {k.right} ({KEY_RULES.get(k.rule, k.rule)})' for k in join.keys)
            extra = ' · tekrarlara izin verildi' if join.allow_duplicates else ''
            self.join_list.addItem(f'{left} ⟷ {join.right}: {JOIN_KINDS.get(join.how, join.how)}'
                                   + (f' · {keys}' if keys else '') + extra)
            left = f'{left}+{join.right}'

    def _set_tables(self, tables, joins) -> None:
        self._tables, self._joins = list(tables), list(joins)
        self._refresh_tables()
        self._schedule_base()

    def _next_alias(self) -> str:
        used = {t.alias for t in self._tables}
        return next(chr(c) for c in range(ord('A'), ord('Z') + 1) if chr(c) not in used)

    def add_table(self) -> None:
        dialog = TableDialog(self._source_options, self._periods_for, None, self._next_alias(), self)
        if dialog.exec() == QDialog.Accepted:
            self._set_tables(self._tables + [dialog.table()], self._joins)

    def edit_table(self) -> None:
        row = self.table_list.currentRow()
        if row < 0:
            return
        old = self._tables[row]
        dialog = TableDialog(self._source_options, self._periods_for, old, old.alias, self)
        if dialog.exec() == QDialog.Accepted:
            new = dialog.table()
            tables = list(self._tables)
            tables[row] = new
            joins = [JoinStep(new.alias if j.right == old.alias else j.right, j.how, j.keys,
                              j.allow_duplicates) for j in self._joins]
            self._set_tables(tables, joins)

    def remove_table(self) -> None:
        row = self.table_list.currentRow()
        if row < 0:
            return
        alias = self._tables[row].alias
        self._set_tables([t for t in self._tables if t.alias != alias],
                         [j for j in self._joins if j.right != alias])

    def move_table(self, step: int) -> None:
        row = self.table_list.currentRow()
        target = row + step
        if row < 0 or not 0 <= target < len(self._tables):
            return
        tables = list(self._tables)
        tables[row], tables[target] = tables[target], tables[row]
        first = tables[0].alias
        self._set_tables(tables, [j for j in self._joins if j.right != first])
        self.table_list.setCurrentRow(target)

    def _left_columns(self, index: int) -> list[ColumnInfo]:
        """Columns of the result before join step ``index`` (prefixed)."""
        if not self._tables:
            return []
        first = self._tables[0].alias
        out = [ColumnInfo(f'{first}.{c.name}', c.data_type) for c in self._table_columns.get(first, ())]
        for join in self._joins[:index]:
            if join.how not in ('anti', 'union'):
                out += [ColumnInfo(f'{join.right}.{c.name}', c.data_type)
                        for c in self._table_columns.get(join.right, ())]
        return out

    def _join_dialog(self, index: int, step: JoinStep | None) -> JoinDialog | None:
        if len(self._tables) < 2:
            QMessageBox.information(self, 'Birleştirme', 'Önce Tablolar sekmesinden en az iki tablo ekleyin.')
            return None
        if not self._table_columns:
            QMessageBox.information(self, 'Birleştirme', 'Tablo sütunları henüz yüklenmedi; birkaç saniye sonra tekrar deneyin.')
            return None
        taken = {j.right for j in self._joins} - ({step.right} if step else set())
        available = {t.alias: self._table_columns.get(t.alias, ()) for t in self._tables[1:]
                     if t.alias not in taken}
        if not available:
            QMessageBox.information(self, 'Birleştirme', 'Tüm tablolar zaten birleştirildi.')
            return None
        return JoinDialog(self._left_columns(index), available, step, self)

    def add_join(self) -> None:
        dialog = self._join_dialog(len(self._joins), None)
        if dialog is not None and dialog.exec() == QDialog.Accepted:
            self._set_tables(self._tables, self._joins + [dialog.step()])

    def edit_join(self) -> None:
        row = self.join_list.currentRow()
        if row < 0:
            return
        dialog = self._join_dialog(row, self._joins[row])
        if dialog is not None and dialog.exec() == QDialog.Accepted:
            joins = list(self._joins)
            joins[row] = dialog.step()
            self._set_tables(self._tables, joins)

    def remove_join(self) -> None:
        row = self.join_list.currentRow()
        if row >= 0:
            self._set_tables(self._tables, self._joins[:row] + self._joins[row + 1:])

    def show_audit(self) -> None:
        if not self._audits:
            return
        text = '\n\n'.join(audit.describe(left, right) for left, right, audit in self._audits)
        QMessageBox.information(self, 'Eşleşme Raporu', text)

    def _schedule_base(self) -> None:
        self._mark_dirty()
        self.base_timer.start()

    def _load_base_columns(self) -> None:
        spec = self.current_spec()
        key = (spec.tables, spec.joins)
        if not spec.tables:
            self.base_label.setText('Tablo ekleyin (kaynak + dönem).')
            self._base_columns, self._table_columns = (), {}
            self._refresh_lists()
            return
        try:
            run_ids = pipeline.all_run_ids(spec, self.catalog)
        except DatasetNotFoundError as exc:
            self.base_label.setText(str(exc))
            return
        self.base_label.setText('Tablo sütunları okunuyor…')
        catalog, engine, config, layout = self.catalog, self.engine, self.config, self.layout
        read_dictionary = self._safe_dictionary_read

        def work():
            tables, problem = {}, None
            try:
                with run_read_lease(layout, run_ids):
                    for table in spec.tables:
                        sql, _ids = build_source(table.source, catalog, engine, config)
                        tables[table.alias] = (sql, tuple(engine.columns(sql)))
                    try:
                        combined = combine_tables(spec, tables)
                        columns = tuple(engine.columns(combined.sql)) if spec.joins else combined.columns
                    except FormulaError as exc:      # e.g. table not joined yet
                        columns, problem = (), str(exc)
                return key, {a: c for a, (_s, c) in tables.items()}, columns, read_dictionary(), problem
            except Exception as exc:
                return key, {}, (), None, str(exc) or type(exc).__name__

        worker = FunctionWorker(work)
        worker.signals.result.connect(self._base_loaded)
        self._start_worker(worker)

    def _base_loaded(self, payload: object) -> None:
        key, table_columns, columns, snapshot, problem = payload  # type: ignore[misc]
        spec = self.current_spec()
        if key != (spec.tables, spec.joins):
            return
        self._table_columns = dict(table_columns)
        if snapshot is not None:
            self._dictionary_snapshot = snapshot
        self._base_columns = tuple(columns)
        if problem:
            self.base_label.setText(f'⚠ {problem}')
        else:
            names = ', '.join(t.alias for t in spec.tables)
            self.base_label.setText(f'{len(spec.tables)} tablo ({names}) · {len(columns)} sütun hazır. '
                                    'Formül ve özet ekleyebilirsiniz.')
        self._refresh_lists()

    # ---------------------------------------------------- calculated cols
    def _formula_dialog(self, columns, **kwargs) -> FormulaDialog:
        return FormulaDialog(columns, self._labels(columns), parent=self, **kwargs)

    def _require_base(self) -> bool:
        if not self._base_columns:
            QMessageBox.information(self, 'Analiz', 'Önce kaynak ve dönem seçin; sütunlar yüklenince formül ekleyebilirsiniz.')
            return False
        return True

    def add_calc(self) -> None:
        if not self._require_base():
            return
        dialog = self._formula_dialog(self._columns_after_calcs(), title='Hesaplanan Sütun Ekle', name='')
        if dialog.exec() == QDialog.Accepted:
            self._calcs.append(CalcColumn(dialog.name(), dialog.formula()))
            self._refresh_lists()

    def edit_calc(self) -> None:
        row = self.calc_list.currentRow()
        if row < 0 or not self._require_base():
            return
        calc = self._calcs[row]
        dialog = self._formula_dialog(self._columns_after_calcs(row), title='Hesaplanan Sütunu Düzenle',
                                      name=calc.name, formula=calc.formula)
        if dialog.exec() == QDialog.Accepted:
            old, new = calc.name, dialog.name()
            self._calcs[row] = CalcColumn(new, dialog.formula())
            if old != new:
                self._group_by = [new if g == old else g for g in self._group_by]
                self._measures = [Measure(new, m.aggregation, m.name) if m.column == old else m
                                  for m in self._measures]
            self._refresh_lists()

    def remove_calc(self) -> None:
        row = self.calc_list.currentRow()
        if row >= 0:
            del self._calcs[row]
            self._refresh_lists()

    def move_calc(self, step: int) -> None:
        row = self.calc_list.currentRow()
        target = row + step
        if row < 0 or not 0 <= target < len(self._calcs):
            return
        self._calcs[row], self._calcs[target] = self._calcs[target], self._calcs[row]
        self._refresh_lists()
        self.calc_list.setCurrentRow(target)

    def edit_row_filter(self) -> None:
        if not self._require_base():
            return
        dialog = self._formula_dialog(self._columns_after_calcs(), title='Satır Filtresi',
                                      formula=self.row_filter_edit.text(), require_boolean=True)
        if dialog.exec() == QDialog.Accepted:
            self.row_filter_edit.setText(dialog.formula())
            self._mark_dirty()

    # ------------------------------------------------------------ summary
    def add_group(self) -> None:
        if not self._require_base():
            return
        columns = [c for c in self._columns_after_calcs() if c.name not in self._group_by]
        labels = self._labels(columns)
        from PySide6.QtWidgets import QInputDialog
        names = [labels.get(c.name, c.name) for c in columns]
        choice, ok = QInputDialog.getItem(self, 'Grupla', 'Sütun:', names, 0, False)
        if ok and choice in names:
            self._group_by.append(columns[names.index(choice)].name)
            self._refresh_lists()

    def remove_group(self) -> None:
        row = self.group_list.currentRow()
        if row >= 0:
            del self._group_by[row]
            self._refresh_lists()

    def move_group(self, step: int) -> None:
        row = self.group_list.currentRow()
        target = row + step
        if row < 0 or not 0 <= target < len(self._group_by):
            return
        self._group_by[row], self._group_by[target] = self._group_by[target], self._group_by[row]
        self._refresh_lists()
        self.group_list.setCurrentRow(target)

    def _column_metadata(self) -> dict[str, dict]:
        entries = (self._dictionary_snapshot or {}).get('entries', {})
        joined = self._joined()
        out: dict[str, dict] = {}
        for table in self._tables:
            if table.source.kind != 'dataset':
                continue
            records = entries.get(table.source.group, {}).get(table.source.dataset, {}) or {}
            for raw, record in records.items():
                out[f'{table.alias}.{raw}' if joined else raw] = record
        return out

    def add_measure(self) -> None:
        if not self._require_base():
            return
        columns = self._columns_after_calcs()
        dialog = MeasureDialog(columns, self._labels(columns), self._column_metadata(), self)
        if dialog.exec() == QDialog.Accepted:
            self._measures.append(dialog.measure())
            self._refresh_lists()

    def remove_measure(self) -> None:
        row = self.measure_list.currentRow()
        if row >= 0:
            del self._measures[row]
            self._refresh_lists()

    def add_post_calc(self) -> None:
        if not (self._group_by or self._measures):
            QMessageBox.information(self, 'Analiz', 'Özet sonrası formül için önce gruplama veya ölçü ekleyin.')
            return
        dialog = self._formula_dialog(self._summary_columns(), title='Özet Sonrası Formül', name='')
        if dialog.exec() == QDialog.Accepted:
            self._post_calcs.append(CalcColumn(dialog.name(), dialog.formula()))
            self._refresh_lists()

    def edit_post_calc(self) -> None:
        row = self.post_list.currentRow()
        if row < 0:
            return
        calc = self._post_calcs[row]
        columns = self._summary_columns()[:len(self._summary_columns()) - len(self._post_calcs) + row]
        dialog = self._formula_dialog(columns, title='Özet Sonrası Formül', name=calc.name,
                                      formula=calc.formula)
        if dialog.exec() == QDialog.Accepted:
            self._post_calcs[row] = CalcColumn(dialog.name(), dialog.formula())
            self._refresh_lists()

    def remove_post_calc(self) -> None:
        row = self.post_list.currentRow()
        if row >= 0:
            del self._post_calcs[row]
            self._refresh_lists()

    # ---------------------------------------------------------------- run
    def _set_running(self, running: bool, text: str = '') -> None:
        self.running = running
        self.run_button.setEnabled(not running)
        self.cancel_run_button.setEnabled(running)
        for widget in (self.tabs, self.new_button, self.open_button, self.preset_button, self.save_button):
            widget.setEnabled(not running)
        has_result = self._result is not None and not running
        for button in (self.csv_button, self.parquet_button, self.publish_button):
            button.setEnabled(has_result)
        self._set_busy(running, text)

    def run_analysis(self) -> None:
        if self.running or self.busy:
            return
        spec = self.current_spec()
        self._pending_spec = spec
        try:
            run_ids = pipeline.all_run_ids(spec, self.catalog)
        except DatasetNotFoundError as exc:
            QMessageBox.warning(self, 'Analiz', str(exc))
            return
        if not spec.tables:
            QMessageBox.warning(self, 'Analiz', 'Önce Tablolar sekmesinden bir tablo ekleyin.')
            return
        self._run_token += 1
        token = self._run_token
        cancel = QueryCancel()
        self._run_cancel = cancel
        catalog, engine, config, layout = self.catalog, self.engine, self.config, self.layout
        cache = config.local_cache

        def work():
            try:
                with run_read_lease(layout, run_ids):
                    prepared = pipeline.prepare(spec, catalog, engine, config)
                    if not set(prepared.run_ids) <= set(run_ids):
                        raise DatasetNotFoundError('Çekim listesi değişti; tekrar Çalıştır\'a basın.')
                    outcome = pipeline.run(spec, prepared, engine, cache, cancel=cancel)
                return token, outcome, None
            except pipeline.NeedsConfirmation as exc:
                return token, None, ('confirm', exc.audits)
            except QueryCancelledError:
                return token, None, 'cancelled'
            except USER_ERRORS as exc:
                return token, None, ('user', str(exc))
            except Exception as exc:
                return token, None, ('error', str(exc) or type(exc).__name__)

        worker = FunctionWorker(work)
        worker.signals.result.connect(self._run_finished)
        self._set_running(True, 'Analiz hesaplanıyor…')
        self.run_status.setText('Tablolar hazırlanıyor, eşleşme denetleniyor ve hesaplanıyor… '
                                '(İptal ile durdurabilirsiniz)')
        self._start_worker(worker)

    def cancel_run(self) -> None:
        if self._run_cancel is not None:
            self._run_cancel.cancel()
            self.run_status.setText('İptal ediliyor…')

    def _run_finished(self, payload: object) -> None:
        token, outcome, error = payload  # type: ignore[misc]
        if token != self._run_token:
            return
        self._run_cancel = None
        self._set_running(False)
        if error == 'cancelled':
            self.run_status.setText('Analiz iptal edildi; önceki sonuç (varsa) duruyor.')
            return
        if error and error[0] == 'confirm':
            self._ask_duplicates(error[1])
            return
        if error:
            kind, message = error
            self.run_status.setText(f'Hata: {message}')
            title = 'Analiz Tanımı' if kind == 'user' else 'Analiz Başarısız'
            QMessageBox.warning(self, title, message)
            return
        result = outcome.result
        self._result = result
        self._result_spec = getattr(self, '_pending_spec', None)
        self._audits = outcome.audits
        self.audit_button.setEnabled(bool(self._audits))
        if outcome.columns:
            self._base_columns = tuple(outcome.columns)
        for button in (self.csv_button, self.parquet_button, self.publish_button):
            button.setEnabled(True)
        unmatched = sum(a.left_unmatched for _l, _r, a in self._audits)
        note = (f' · birleştirmede {unmatched:,} eşleşmeyen satır (Eşleşme Raporu)'
                if self._audits and unmatched else '')
        self._result_text = (f'✓ {result.rows:,} satır · {result.seconds:.1f} sn · '
                             f'sonuç bilgisayarınızda hazır{note}')
        self.run_status.setText(self._result_text)
        self._query_after_schema = True
        self.order_by = None
        self.source_changed()      # result table reads the new local file

    def _ask_duplicates(self, audits) -> None:
        text = '\n\n'.join(audit.describe(left, right) for left, right, audit in audits)
        self.run_status.setText('Birleştirmede tekrar eden anahtarlar var; onay bekleniyor.')
        answer = QMessageBox.question(
            self, 'Satırlar Çoğalacak',
            f'{text}\n\nTekrar eden anahtarlar satırları çoğaltır ve toplamları şişirebilir. '
            'Anahtarları gözden geçirmek için Hayır deyin.\n\nYine de devam edilsin mi? '
            '(Onay bu analizin tanımına kaydedilir.)',
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            self.run_status.setText('Durduruldu: tekrar eden anahtarlar onaylanmadı. '
                                    'Birleştirme anahtarlarını veya eşitleme kuralını kontrol edin.')
            return
        blocked = {right.split('+')[-1] for _left, right, audit in audits if audit.multiplies_rows}
        self._joins = [JoinStep(j.right, j.how, j.keys, True) if j.right in blocked else j
                       for j in self._joins]
        self._refresh_tables()
        self.run_analysis()

    def _filter_columns_loaded(self, payload: object) -> None:
        super()._filter_columns_loaded(payload)
        if self._query_after_schema and self.schema_ready:
            self._query_after_schema = False
            self.query(reset_offset=True)

    # ------------------------------------------------------------- export
    def export_file(self, fmt: str) -> None:
        if self.busy or self.running or not self.active_source_sql:
            return
        suffix = {'csv': 'csv', 'parquet': 'parquet'}[fmt]
        name = (self._analysis_name or 'LUM_analiz').replace(' ', '_')
        path_text, _ = QFileDialog.getSaveFileName(
            self, f'{fmt.upper()} Olarak Kaydet', str(Path.home() / f'{name}.{suffix}'),
            f'{fmt.upper()} (*.{suffix})')
        if not path_text:
            return
        output = Path(path_text)
        if output.suffix.lower() != f'.{suffix}':
            output = output.with_suffix(f'.{suffix}')
        source = self.active_source_sql
        filters = self.filter_widget.filters()
        names = tuple(c.name for c in self._known_columns)
        selected = self._visible_selection(self.current_column_view(), names)
        order_by, descending, engine = self.order_by, self.descending, self.engine

        def work():
            return export_result(engine, source, filters, output, fmt, selected_columns=selected,
                                 order_by=order_by, descending=descending)

        worker = FunctionWorker(work)
        worker.signals.result.connect(lambda count: self._file_exported(count, output))
        worker.signals.error.connect(self._operation_failed)
        worker.signals.finished.connect(lambda: self._set_busy(False))
        self._set_busy(True, f'{fmt.upper()} yazılıyor…')
        self._start_worker(worker)

    def _file_exported(self, count: int, output: Path) -> None:
        self._set_busy(False)
        QMessageBox.information(self, 'Dışa Aktarma Tamamlandı', f'{count:,} satır yazıldı:\n{output}')

    def publish(self) -> None:
        if self.busy or self.running or not self.active_source_sql:
            return
        try:
            existing = topics(self.layout)
        except OSError:
            existing = []
        dialog = PublishDialog(existing, self._analysis_name, self)
        if dialog.exec() != QDialog.Accepted:
            return
        topic, name = dialog.topic_combo.currentText(), dialog.name_edit.text()
        fmt, stable = dialog.format_combo.currentData(), dialog.stable_radio.isChecked()
        source = self.active_source_sql
        filters = self.filter_widget.filters()
        names = tuple(c.name for c in self._known_columns)
        selected = self._visible_selection(self.current_column_view(), names)
        spec = self._result_spec or self.current_spec()
        description = {
            'analysis_name': self._analysis_name, 'analysis': spec.to_json(),
            'tables': [f'{t.alias}: {source_label(t.source)} · {", ".join(t.source.periods)}'
                       for t in spec.tables],
            'result_filters_applied': bool(filters),
        }
        engine, layout = self.engine, self.layout

        def work():
            return publish_result(engine, layout, source, filters, topic=topic, name=name, fmt=fmt,
                                  stable=stable, description=description, selected_columns=selected)

        worker = FunctionWorker(work)
        worker.signals.result.connect(self._published)
        worker.signals.error.connect(self._operation_failed)
        worker.signals.finished.connect(lambda: self._set_busy(False))
        self._set_busy(True, 'Ortak klasöre yazılıyor…')
        self._start_worker(worker)

    def _published(self, payload: object) -> None:
        path, rows = payload  # type: ignore[misc]
        self._set_busy(False)
        QMessageBox.information(self, 'Yayınlandı', f'{rows:,} satır yayınlandı:\n{path}')

    # ---------------------------------------------------------- templates
    def apply_spec(self, spec: AnalysisSpec, name: str = '') -> None:
        self._analysis_name = name
        self._calcs = list(spec.calcs)
        self._post_calcs = list(spec.post_calcs)
        self._group_by = list(spec.group_by)
        self._measures = list(spec.measures)
        self._audits = ()
        self.audit_button.setEnabled(False)
        self.row_filter_edit.setText(spec.row_filter)
        self._table_columns, self._base_columns = {}, ()
        self._set_tables(spec.tables, spec.joins)
        self._refresh_lists()
        pivot = self.pivot_combo.findData(spec.pivot_column or '')
        if spec.pivot_column and pivot < 0:          # pivot column appears after base load
            self.pivot_combo.addItem(spec.pivot_column, spec.pivot_column)
            pivot = self.pivot_combo.count() - 1
        self.pivot_combo.setCurrentIndex(max(0, pivot))
        notes = []
        runs = self.catalog.list_runs()
        for table in spec.tables:
            known = set(available_periods(runs, table.source.kind, table.source.group, table.source.dataset))
            missing = [p for p in table.source.periods if p not in known]
            if missing:
                notes.append(f'{table.alias}: {", ".join(missing)} bulunamadı')
        self.run_status.setText(f'"{name or "Yeni analiz"}" yüklendi'
                                + (f' ({"; ".join(notes)})' if notes else '')
                                + ". Çalıştır'a basın.")

    def new_analysis(self) -> None:
        self.apply_spec(AnalysisSpec(), '')

    def save_analysis(self) -> None:
        dialog = SaveAnalysisDialog(self._analysis_name, self)
        if dialog.exec() != QDialog.Accepted:
            return
        name = dialog.name_edit.text().strip()
        try:
            self.templates.save(name, self.current_spec(), shared=dialog.shared_check.isChecked())
        except (TemplateError, OSError) as exc:
            QMessageBox.warning(self, 'Analizi Kaydet', str(exc))
            return
        self._analysis_name = name
        scope = 'ortak klasöre' if dialog.shared_check.isChecked() else 'bilgisayarınıza'
        self.run_status.setText(f'"{name}" {scope} kaydedildi.')

    def open_analysis(self) -> None:
        try:
            templates = self.templates.list()
        except OSError as exc:
            QMessageBox.warning(self, 'Analiz Aç', str(exc))
            return
        if not templates:
            QMessageBox.information(self, 'Analiz Aç', 'Kayıtlı analiz yok.')
            return
        dialog = OpenAnalysisDialog(templates, self.templates.user, self)
        outcome = dialog.exec()
        if outcome == 2 and dialog.delete_requested is not None:
            item = dialog.delete_requested
            if QMessageBox.question(self, 'Analizi Sil', f'"{item.name}" silinsin mi?') == QMessageBox.Yes:
                try:
                    self.templates.delete(item.name, shared=item.shared)
                except (TemplateError, OSError) as exc:
                    QMessageBox.warning(self, 'Analizi Sil', str(exc))
            return
        selected = dialog.selected()
        if outcome != QDialog.Accepted or selected is None:
            return
        try:
            spec = self.templates.load(selected.name, shared=selected.shared)
        except (TemplateError, OSError) as exc:
            QMessageBox.warning(self, 'Analiz Aç', str(exc))
            return
        self.apply_spec(spec, selected.name)

    def open_preset(self, name: str | None = None) -> None:
        if name is None:
            from PySide6.QtWidgets import QInputDialog
            name, ok = QInputDialog.getItem(self, 'Hazır Tarifler', 'Tarif:', preset_names(), 0, False)
            if not ok:
                return
        spec, message = build_preset(name, self.catalog.list_runs())
        if spec is None:
            QMessageBox.information(self, 'Hazır Tarifler', message)
            return
        self.apply_spec(spec, name)
        self.run_status.setText(f'"{name}" {message} Anahtarlar Eşleşme Raporu ile doğrulanır.')

