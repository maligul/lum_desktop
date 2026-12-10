from __future__ import annotations

import math
from pathlib import Path
from time import perf_counter

from PySide6.QtCore import QThreadPool, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from lum_app.config import AppConfig
from lum_app.desktop.column_view_dialog import ColumnViewDialog
from lum_app.desktop.filter_widget import FilterWidget
from lum_app.desktop.table_model import PageTableModel
from lum_app.desktop.workers import FunctionWorker
from lum_app.paths import RootLayout
from lum_app.storage.catalog import RunCatalog
from lum_app.storage.column_dictionary import ColumnDictionaryStore, ColumnDictionaryError
from lum_app.storage.column_presentation import column_headers, ColumnSource
from lum_app.storage.column_views import ColumnView, ColumnViewStore, apply_view
from lum_app.storage.export import ExcelExporter
from lum_app.errors import QueryCancelledError
from lum_app.storage.query import ColumnInfo, PageResult, QueryCancel, QueryEngine
from lum_app.storage.run_use import run_read_lease


class ExplorerPage(QWidget):
    def __init__(self, config: AppConfig, layout: RootLayout, title: str, description: str) -> None:
        super().__init__()
        self.config = config
        self.layout = layout
        # v0.1.35: memory-only selectors; MainWindow owns refresh notifications.
        self.catalog = RunCatalog(layout, cache_ttl=10.0, background=True)
        self.column_dictionary = ColumnDictionaryStore(layout)
        self._dictionary_snapshot: dict | None = None
        self._known_columns: tuple[ColumnInfo, ...] = ()
        self.engine = QueryEngine(
            threads=config.desktop.query_threads,
            schema_cache_dir=config.local_cache / "query_schemas",
        )
        self.exporter = ExcelExporter(self.engine)
        # v0.1.41 D1: personal column views (local cache; presentation only).
        self.column_views = ColumnViewStore(config.local_cache)
        self._column_view: ColumnView | None = None
        self._column_view_scope: str | None = None
        self.thread_pool = QThreadPool.globalInstance()
        self._active_workers: dict[int, FunctionWorker] = {}
        self.model = PageTableModel()
        self.offset = 0
        self.order_by: str | None = None
        self.descending = False
        self.active_source_sql: str | None = None
        self.busy = False
        self.schema_ready = False
        self.source_generation = 0
        self.schema_timer = QTimer(self)
        self.schema_timer.setSingleShot(True)
        self.schema_timer.setInterval(180)
        self.schema_timer.timeout.connect(self._load_filter_columns)

        self.title_label = QLabel(title)
        self.title_label.setObjectName("pageTitle")
        self.description_label = QLabel(description)
        self.description_label.setWordWrap(True)
        self.source_controls = QWidget()
        self.source_controls_layout = QHBoxLayout(self.source_controls)
        self.source_controls_layout.setContentsMargins(0, 0, 0, 0)

        self.filter_widget = FilterWidget()
        self._suggestion_cache: dict[tuple[str, str, str], tuple[object, ...]] = {}
        self._suggestion_request_id = 0
        self._suggestion_cancel: QueryCancel | None = None
        self.filter_widget.suggestions_requested.connect(self._request_suggestions)
        self.filter_widget.suggestions_cancelled.connect(self._cancel_suggestions)
        self.query_button = QPushButton("Sorgula")
        self.columns_button = QPushButton("Sütunları Düzenle")
        self.columns_button.setToolTip("Sütunları gizle/göster ve sırala; tablo ve Excel bu düzeni kullanır")
        self.raw_headers_check = QCheckBox("Excel'de ham sütun adları")
        self.raw_headers_check.setToolTip(
            "İşaretliyse Excel başlıkları sözlük adları yerine teknik sütun adlarıyla yazılır."
        )
        self.export_button = QPushButton("Filtrelenen Veriyi Excel'e Aktar")
        self.exact_count_check = QCheckBox("Kesin toplamı hesapla (yavaş)")
        self.exact_count_check.setToolTip(
            "Kapalıyken yalnız görüntülenecek sayfa okunur. Açıkken filtre sonucunun "
            "tam satır sayısı ayrıca hesaplanır."
        )
        self.page_limit_combo = QComboBox()
        configured_limit = config.desktop.page_size
        limits = sorted({100, 250, 500, 1000, configured_limit})
        for value in limits:
            self.page_limit_combo.addItem(f"{value:,}", value)
        self.page_limit_combo.setCurrentIndex(
            self.page_limit_combo.findData(configured_limit)
        )
        self.page_limit_combo.setToolTip(
            "Tabloda tek seferde gösterilecek en fazla satır. Geniş tablolarda "
            "100 veya 250 daha hızlıdır."
        )
        self.previous_button = QPushButton("◀ Önceki")
        self.next_button = QPushButton("Sonraki ▶")
        self.page_label = QLabel("Henüz sorgulanmadı")
        # v0.1.44: tablodaki verinin hangi seçime ait olduğunu açıkça yaz.
        self.shown_label = QLabel("")
        self.shown_label.setObjectName("shownLabel")
        self.progress = QProgressBar()
        self.progress.setVisible(False)

        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(False)
        horizontal_header = self.table.horizontalHeader()
        horizontal_header.setSectionsClickable(True)
        horizontal_header.sectionClicked.connect(self._sort_by_column)
        horizontal_header.setSectionResizeMode(QHeaderView.Interactive)
        horizontal_header.setDefaultSectionSize(145)
        horizontal_header.setMinimumSectionSize(70)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.table.verticalHeader().setDefaultSectionSize(24)
        self.table.setWordWrap(False)

        action_layout = QHBoxLayout()
        action_layout.addWidget(self.query_button)
        action_layout.addWidget(self.columns_button)
        action_layout.addWidget(self.export_button)
        action_layout.addWidget(self.raw_headers_check)
        action_layout.addWidget(QLabel("Satır limiti:"))
        action_layout.addWidget(self.page_limit_combo)
        action_layout.addWidget(self.exact_count_check)
        action_layout.addStretch(1)
        action_layout.addWidget(self.previous_button)
        action_layout.addWidget(self.page_label)
        action_layout.addWidget(self.next_button)

        layout_box = QVBoxLayout(self)
        layout_box.addWidget(self.title_label)
        layout_box.addWidget(self.description_label)
        layout_box.addWidget(self.source_controls)
        layout_box.addWidget(self.filter_widget)
        layout_box.addLayout(action_layout)
        layout_box.addWidget(self.progress)
        layout_box.addWidget(self.shown_label)
        layout_box.addWidget(self.table, 1)

        self.query_button.clicked.connect(lambda: self.query(reset_offset=True))
        self.export_button.clicked.connect(self.export_excel)
        self.columns_button.clicked.connect(self.edit_columns)
        self.previous_button.clicked.connect(self.previous_page)
        self.next_button.clicked.connect(self.next_page)
        self.page_limit_combo.currentIndexChanged.connect(self._page_limit_changed)
        self.previous_button.setEnabled(False)
        self.next_button.setEnabled(False)

    def build_source_sql(self) -> str:
        raise NotImplementedError

    # ------------------------------------------------- column views (D1)
    def view_scope(self) -> str:
        """Key of the remembered column view: screen + selected data type."""
        combo = getattr(self, 'dataset_combo', None)
        dataset = combo.currentData() if combo is not None else None
        name = type(self).__name__
        return f'{name}:{dataset}' if dataset else name

    def current_column_view(self) -> ColumnView:
        scope = self.view_scope()
        if self._column_view is None or self._column_view_scope != scope:
            try:
                self._column_view = self.column_views.last(scope)   # small local file
            except OSError:
                self._column_view = ColumnView()
            self._column_view_scope = scope
        return self._column_view

    @staticmethod
    def _visible_selection(view: ColumnView, names: tuple[str, ...]) -> tuple[str, ...] | None:
        if view.is_default():
            return None
        visible = apply_view(view, names)
        return None if visible == names else visible

    def _update_columns_button(self) -> None:
        names = tuple(column.name for column in self._known_columns)
        visible = apply_view(self.current_column_view(), names) if names else ()
        if names and visible != names:
            self.columns_button.setText(f"Sütunları Düzenle ({len(visible)}/{len(names)} sütun)")
        else:
            self.columns_button.setText("Sütunları Düzenle")

    def edit_columns(self) -> None:
        if self.busy:
            return
        columns = self._known_columns
        if not columns:
            QMessageBox.information(self, "Sütunları Düzenle",
                                    "Önce bir veri kaynağı seçin; sütunlar yüklenince düzenleyebilirsiniz.")
            return
        scope = self.view_scope()
        labels = column_headers(columns, self._dictionary_snapshot or {}, self.dictionary_sources())
        try:
            named = self.column_views.named(scope)
        except OSError:
            named = {}
        dialog = ColumnViewDialog(tuple(c.name for c in columns), self.current_column_view(),
                                  labels, named, self)
        if dialog.exec() != QDialog.Accepted:
            return
        view = dialog.current_view()
        self._column_view, self._column_view_scope = view, scope
        try:
            self.column_views.save_last(scope, view)
            for name, saved in dialog.named_changes().items():
                if saved is None:
                    self.column_views.delete_named(scope, name)
                else:
                    self.column_views.save_named(scope, name, saved)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Sütunları Düzenle",
                                f"Görünüm bu oturumda uygulandı ancak kaydedilemedi: {exc}")
        self._update_columns_button()
        if self.model.result is not None:
            self.query()          # re-read the current page with the new layout

    def current_selection(self) -> dict | None:
        """Plain values of the source selectors, read on the GUI thread.

        Pages that return a dict here implement build_source_sql_from(); workers
        then never read a QComboBox nor follow a newer selection (v0.1.44).
        """
        return None

    def build_source_sql_from(self, selection: dict) -> str:
        raise NotImplementedError

    def selection_summary(self) -> str:
        """Short human text of what is selected, e.g. 'Tüketim · 2026-11'."""
        return ""

    def source_sql_factory(self):
        """Capture a source builder before dispatch; pages can pin UI selections."""
        selection = self.current_selection()
        if selection is None:
            return self.build_source_sql
        return lambda: self.build_source_sql_from(selection)

    def dictionary_sources(self) -> tuple[ColumnSource, ...]:
        """Presentation-only mapping from visible SQL aliases to source metadata."""
        return ()

    def _safe_dictionary_read(self) -> dict | None:
        try:
            return self.column_dictionary.read()
        except (ColumnDictionaryError, OSError):
            # Dictionary problems must not lock users out of raw data viewing.
            # Editing still fails closed in ColumnDictionaryStore.
            return None

    def _apply_column_headers(self, columns: tuple[ColumnInfo, ...]) -> None:
        self._known_columns = columns
        labels = column_headers(columns, self._dictionary_snapshot or {}, self.dictionary_sources())
        self.model.set_header_labels(labels)
        self.filter_widget.set_columns(columns, labels=labels)

    def refresh_dictionary_display(self) -> None:
        """Read shared metadata off the GUI thread; don't rescan Parquet data."""
        if not self._known_columns:
            return
        worker = FunctionWorker(self._safe_dictionary_read)
        worker.signals.result.connect(self._dictionary_refreshed)
        self._start_worker(worker)

    def _dictionary_refreshed(self, snapshot: object) -> None:
        self._dictionary_snapshot = snapshot if isinstance(snapshot, dict) else None
        if self._known_columns:
            self._apply_column_headers(self._known_columns)

    def source_run_ids(self) -> tuple[str, ...]:
        """Actual run IDs selected for this source, not a guessed dataset."""
        return ()  # only used by synthetic SQL-only ExplorerPage subclasses

    def _start_worker(self, worker: FunctionWorker) -> None:
        key = id(worker)
        worker.setAutoDelete(False)
        self._active_workers[key] = worker
        worker.signals.finished.connect(
            lambda worker_key=key: self._active_workers.pop(worker_key, None)
        )
        self.thread_pool.start(worker)

    @property
    def export_limit(self) -> int:
        return self.config.desktop.default_excel_export_limit

    def reload(self) -> None:
        """Alt sınıflar ortak alana yeni veri geldiğinde selector'ları yenileyebilir."""

    def source_changed(self, *_signal_args) -> None:
        self.source_generation += 1
        self._cancel_suggestions()
        self._suggestion_cache.clear()
        self.schema_ready = False
        self.offset = 0
        self.order_by = None
        self.descending = False
        self.active_source_sql = None
        # v0.1.44: eski seçimin satırları yeni seçimin altında görünmesin.
        self.model.set_result(None)
        self.previous_button.setEnabled(False)
        self.next_button.setEnabled(False)
        summary = self.selection_summary()
        self.shown_label.setText(
            f"Seçim: {summary} — sonuçları görmek için Sorgula'ya basın" if summary else "")
        self.filter_widget.clear()
        self.filter_widget.clear_columns()
        self.query_button.setEnabled(False)
        self.export_button.setEnabled(False)
        self.page_label.setText("Filtre alanları hazırlanıyor…")
        self.schema_timer.start()

    def _load_filter_columns(self) -> None:
        generation = self.source_generation
        source_run_ids = self.source_run_ids()

        sources = self.dictionary_sources()
        build_source = self.source_sql_factory()

        def work():
            try:
                with run_read_lease(self.layout, source_run_ids):
                    source_sql = build_source()
                    columns = self.engine.columns(source_sql)
                snapshot = self._safe_dictionary_read() if sources else None
                return generation, source_sql, columns, None, snapshot
            except Exception as exc:
                return generation, None, (), str(exc), None

        worker = FunctionWorker(work)
        worker.signals.result.connect(self._filter_columns_loaded)
        self._start_worker(worker)

    def _filter_columns_loaded(self, payload: object) -> None:
        generation, source_sql, columns, error = payload[:4]  # type: ignore[index]
        snapshot = payload[4] if len(payload) > 4 else None
        if generation != self.source_generation:
            return
        if error:
            detail = str(error).strip().splitlines()[-1] if str(error).strip() else "Bilinmeyen hata"
            self.page_label.setText(f"Kaynak açılamadı: {detail}")
            self.page_label.setToolTip(str(error))
            return
        self.page_label.setToolTip("")
        self.active_source_sql = source_sql
        self.schema_ready = True
        self._dictionary_snapshot = snapshot
        self._apply_column_headers(columns)
        self.query_button.setEnabled(not self.busy)
        self.export_button.setEnabled(not self.busy)
        self.page_label.setText("Filtreler hazır; koşul ekleyebilir veya Sorgula'ya basabilirsiniz")

    def _cancel_suggestions(self) -> None:
        """Invalidate and interrupt the in-flight value search (v0.1.36 P2b)."""
        self._suggestion_request_id += 1
        cancel, self._suggestion_cancel = self._suggestion_cancel, None
        if cancel is not None:
            cancel.cancel()

    def _request_suggestions(self, column: str, search: str) -> None:
        # Explicit request only: do not scan millions of IDs on screen load.
        source = self.active_source_sql
        if not source or not self.schema_ready:
            self.filter_widget.suggestions_failed('Önce bir veri kaynağı seçin.')
            return
        generation = self.source_generation
        # The schema was loaded by the filter-column worker: no I/O here.
        known = getattr(self, '_known_columns', ()) or ()
        dtype = next((info.data_type for info in known if info.name == column), 'VARCHAR')
        key = (source, column, search)
        if key in self._suggestion_cache:
            self.filter_widget.set_suggestions(self._suggestion_cache[key], column, dtype)
            return
        self._cancel_suggestions()               # a newer search supersedes
        request_id = self._suggestion_request_id
        cancel = QueryCancel()
        self._suggestion_cancel = cancel
        self.filter_widget.suggestions_busy()
        source_run_ids = self.source_run_ids()   # memory-only selection
        layout, engine = self.layout, self.engine

        def work():
            # Read lease (SMB guard, may wait for Trash) belongs to the worker.
            try:
                with run_read_lease(layout, source_run_ids):
                    values = engine.distinct_values(
                        source, column, search=search, limit=100, cancel=cancel)
                return request_id, generation, source, column, search, dtype, values, None
            except QueryCancelledError:
                return request_id, generation, source, column, search, dtype, (), 'cancelled'
            except Exception as exc:
                return request_id, generation, source, column, search, dtype, (), str(exc) or type(exc).__name__

        worker = FunctionWorker(work)
        worker.signals.result.connect(self._suggestions_loaded)
        self._start_worker(worker)

    def _suggestions_error(self, message: str) -> None:
        self.filter_widget.suggestions_failed(str(message))

    def _suggestions_loaded(self, result: object) -> None:
        request_id, generation, source, column, search, dtype, values, error = result  # type: ignore[misc]
        # Only the newest request for the current source may update the dialog.
        if (request_id != self._suggestion_request_id
                or generation != self.source_generation or source != self.active_source_sql):
            return
        self._suggestion_cancel = None
        if error == 'cancelled':
            return
        if error:
            self.filter_widget.suggestions_failed(str(error))
            return
        self._suggestion_cache[(source, column, search)] = values
        self.filter_widget.set_suggestions(values, column, dtype)

    def _set_busy(self, busy: bool, text: str = "") -> None:
        self.busy = busy
        self.query_button.setEnabled(not busy and self.schema_ready)
        self.export_button.setEnabled(not busy and self.schema_ready)
        self.previous_button.setEnabled(not busy and self.offset > 0)
        result = self.model.result
        has_next = bool(result and result.has_more)
        self.next_button.setEnabled(not busy and has_next)
        self.progress.setVisible(busy)
        if busy:
            self.progress.setRange(0, 0)
            self.progress.setFormat(text or "İşleniyor…")

    def query(self, *, reset_offset: bool = False) -> None:
        if self.busy:
            return
        if reset_offset:
            self.offset = 0
        filters = self.filter_widget.filters()
        limit = self._page_limit()
        offset = self.offset
        order_by = self.order_by
        descending = self.descending
        exact_count = self.exact_count_check.isChecked()
        generation = self.source_generation
        source_run_ids = self.source_run_ids()
        sources = self.dictionary_sources()
        source_sql_snapshot = self.active_source_sql
        build_source = self.source_sql_factory()
        view = self.current_column_view()
        visible_selection = self._visible_selection
        summary = self.selection_summary()

        def work() -> tuple:
            started = perf_counter()
            with run_read_lease(self.layout, source_run_ids):
                source_sql = source_sql_snapshot or build_source()
                all_columns = self.engine.columns(source_sql)
                selected = visible_selection(view, tuple(c.name for c in all_columns))
                result = self.engine.page(
                    source_sql, filters, limit=limit, offset=offset,
                    order_by=order_by, descending=descending, exact_count=exact_count,
                    **({'selected_columns': selected} if selected else {}),
                )
            snapshot = self._safe_dictionary_read() if sources else None
            return (generation, source_sql, result, perf_counter() - started, snapshot,
                    tuple(all_columns), summary)

        worker = FunctionWorker(work)
        worker.signals.result.connect(self._query_succeeded)
        worker.signals.error.connect(self._operation_failed)
        worker.signals.finished.connect(lambda: self._set_busy(False))
        self._set_busy(True, "Veri sorgulanıyor…")
        self._start_worker(worker)

    def _query_succeeded(self, payload: object) -> None:
        try:
            generation, source_sql, result, elapsed = payload[:4]  # type: ignore[index]
            if generation != self.source_generation:
                return
            if len(payload) > 4:
                self._dictionary_snapshot = payload[4]
            self.active_source_sql = source_sql
            self.table.setUpdatesEnabled(False)
            try:
                self.model.set_result(result)
                # Filters keep every column; the table shows the visible ones.
                all_columns = payload[5] if len(payload) > 5 else result.columns
                self._apply_column_headers(all_columns)
                self._update_columns_button()
            finally:
                self.table.setUpdatesEnabled(True)
            summary = payload[6] if len(payload) > 6 else ""
            self.shown_label.setText(f"Gösterilen: {summary}" if summary else "")
            first = result.offset + 1 if result.rows else 0
            last = result.offset + len(result.rows)
            current = result.offset // max(1, result.limit) + 1
            timing = f"{elapsed:.2f} sn"
            if result.total_rows is None:
                tail = "devamı var" if result.has_more else "son sayfa"
                self.page_label.setText(
                    f"{first:,}–{last:,}  •  Sayfa {current:,}  •  {tail}  •  {timing}"
                )
            else:
                pages = max(1, math.ceil(result.total_rows / max(1, result.limit)))
                self.page_label.setText(
                    f"{first:,}–{last:,} / {result.total_rows:,}  •  "
                    f"Sayfa {current:,}/{pages:,}  •  {timing}"
                )
            self.previous_button.setEnabled(result.offset > 0)
            self.next_button.setEnabled(result.has_more)
        finally:
            # Bazı Windows/PySide kombinasyonlarında QRunnable.finished kuyruğu
            # gecikebildiği için arayüz kilidini sonuç slotunda da kesin kaldır.
            self._set_busy(False)

    def _operation_failed(self, traceback_text: str) -> None:
        self._set_busy(False)
        last_line = (
            traceback_text.strip().splitlines()[-1] if traceback_text.strip() else "Bilinmeyen hata"
        )
        QMessageBox.critical(self, "İşlem Başarısız", last_line)

    def previous_page(self) -> None:
        step = self.model.result.limit if self.model.result else self._page_limit()
        self.offset = max(0, self.offset - step)
        self.query()

    def next_page(self) -> None:
        step = self.model.result.limit if self.model.result else self._page_limit()
        self.offset += step
        self.query()

    def _page_limit(self) -> int:
        value = self.page_limit_combo.currentData()
        return int(value if value is not None else self.config.desktop.page_size)

    def _page_limit_changed(self) -> None:
        self.offset = 0
        self.previous_button.setEnabled(False)
        self.next_button.setEnabled(False)
        if self.schema_ready and not self.busy:
            self.page_label.setText(
                f"Satır limiti {self._page_limit():,}; uygulamak için Sorgula'ya basın"
            )

    def _sort_by_column(self, index: int) -> None:
        result = self.model.result
        if result is None or not 0 <= index < len(result.columns):
            return
        column = result.columns[index].name
        if self.order_by == column:
            self.descending = not self.descending
        else:
            self.order_by = column
            self.descending = False
        self.offset = 0
        self.query()

    def export_excel(self) -> None:
        if self.busy:
            return
        path_text, _ = QFileDialog.getSaveFileName(
            self,
            "Excel Dosyasını Kaydet",
            str(Path.home() / "LUM_export.xlsx"),
            "Excel (*.xlsx)",
        )
        if not path_text:
            return
        output = Path(path_text)
        if output.suffix.lower() != ".xlsx":
            output = output.with_suffix(".xlsx")
        filters = self.filter_widget.filters()
        source_run_ids = self.source_run_ids()
        sources = self.dictionary_sources()
        source_sql_snapshot = self.active_source_sql
        build_source = self.source_sql_factory()
        view = self.current_column_view()
        raw_headers = self.raw_headers_check.isChecked()
        visible_selection = self._visible_selection

        def work(progress_callback):
            with run_read_lease(self.layout, source_run_ids):
                source_sql = source_sql_snapshot or build_source()
                snapshot = self._safe_dictionary_read() if sources else None
                all_columns = self.engine.columns(source_sql)
                labels = column_headers(all_columns, snapshot or {}, sources)
                selected = visible_selection(view, tuple(c.name for c in all_columns))
                return self.exporter.export(
                    source_sql, filters, output, max_rows=self.export_limit,
                    header_labels=labels, selected_columns=selected, raw_headers=raw_headers,
                    progress=lambda done, total: progress_callback(
                        done, total, f"Excel yazılıyor: {done:,}/{total:,}"
                    ),
                )

        worker = FunctionWorker(work, with_progress=True)
        worker.signals.progress.connect(self._export_progress)
        worker.signals.result.connect(
            lambda count: self._export_succeeded(count, output)
        )
        worker.signals.error.connect(self._operation_failed)
        worker.signals.finished.connect(lambda: self._set_busy(False))
        self._set_busy(True, "Excel hazırlanıyor…")
        self._start_worker(worker)

    def _export_succeeded(self, count: int, output: Path) -> None:
        self._set_busy(False)
        QMessageBox.information(
            self, "Dışa Aktarma Tamamlandı", f"{count:,} satır yazıldı:\n{output}"
        )

    def _export_progress(self, done: int, total: int, message: str) -> None:
        self.progress.setVisible(True)
        self.progress.setRange(0, max(1, total))
        self.progress.setValue(done)
        self.progress.setFormat(message)
