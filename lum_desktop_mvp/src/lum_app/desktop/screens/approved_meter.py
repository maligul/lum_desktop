from __future__ import annotations

from time import monotonic

from PySide6.QtCore import QTimer, Slot
from PySide6.QtWidgets import QComboBox, QLabel, QPushButton

from lum_app.desktop.workers import FunctionWorker
from lum_app.storage.catalog import RunCatalog

from lum_app.config import AppConfig
from lum_app.desktop.run_labels import add_run_item, enable_run_id_copy_menu, labels_for_runs
from lum_app.desktop.screens.base import ExplorerPage
from lum_app.desktop.period_selector import populate_periods
from lum_app.desktop.meter_view_policy import (
    available_meter_views, describe_meter_view, select_meter_view,
)
from lum_app.errors import DatasetNotFoundError
from lum_app.paths import RootLayout


class ApprovedMeterPage(ExplorerPage):
    def __init__(self, config: AppConfig, layout: RootLayout) -> None:
        super().__init__(
            config,
            layout,
            "2. Onaylı Sayaç Verileri",
            "Varsayılan görünüm normalize kayıtlardır (sayaç/dönem başına tek satır). "
            "İsterseniz ham servis kayıtlarına geçebilirsiniz. Sorgu ve Excel dışa aktarımı "
            "seçili görünüme uygulanır; veri belleğe topluca alınmaz.",
        )
        # Catalog results are GUI-owned snapshots. No shared-path I/O when
        # selecting a period/run; actual sources are revalidated in the worker.
        self._runs = ()
        self._catalog_request_id = 0
        self._catalog_loading = False
        self._catalog_started = 0.0
        self.catalog_status = QLabel()
        self.catalog_timer = QTimer(self)
        self.catalog_timer.setInterval(500)
        self.catalog_timer.timeout.connect(self._catalog_tick)
        self.refresh_button = QPushButton("Çekimleri Yenile")
        self.refresh_button.clicked.connect(self.reload)
        self.period_combo = QComboBox()
        self.dataset_combo = QComboBox()
        self._explicit_view: str | None = None
        self.snapshot_combo = QComboBox()
        enable_run_id_copy_menu(self.snapshot_combo)
        self.source_controls_layout.addWidget(QLabel("Dönem:"))
        self.source_controls_layout.addWidget(self.period_combo)
        self.source_controls_layout.addWidget(QLabel("Görünüm:"))
        self.source_controls_layout.addWidget(self.dataset_combo)
        self.source_controls_layout.addWidget(QLabel("Çekim:"))
        self.source_controls_layout.addWidget(self.snapshot_combo, 1)
        self.source_controls_layout.addWidget(self.refresh_button)
        self.source_controls_layout.addWidget(self.catalog_status)
        self.period_combo.currentIndexChanged.connect(self._reload_snapshots)
        self.dataset_combo.currentIndexChanged.connect(self._view_changed)
        self.dataset_combo.activated.connect(self._remember_user_view)
        self.snapshot_combo.currentIndexChanged.connect(self._reload_views)
        self.reload()

    def dictionary_sources(self):
        dataset = self.dataset_combo.currentData()
        return (('', 'approved_meter', str(dataset)),) if dataset and dataset != '__all__' else ()

    def reload(self) -> None:
        self._catalog_request_id += 1
        self.source_changed()
        self.schema_timer.stop()
        self._runs = ()
        for combo in (self.period_combo, self.snapshot_combo, self.dataset_combo):
            combo.setEnabled(False)
        self.previous_button.setEnabled(False)
        self.next_button.setEnabled(False)
        self.page_label.setText("Çekim listesi hazırlanıyor…")
        # Coalesce repeated refreshes: at most one scan is in flight.
        if not self._catalog_loading:
            self._start_catalog_load()

    def _start_catalog_load(self) -> None:
        request_id = self._catalog_request_id
        layout = self.layout
        self._catalog_loading = True
        self._catalog_started = monotonic()
        self._catalog_tick()
        self.catalog_timer.start()

        def work():
            try:
                # A fresh, uncached scan avoids the global snapshot lock and
                # refreshes changes made by other machines. All I/O is here.
                runs = tuple(RunCatalog(layout).list_runs(group="approved_meter"))
                return request_id, runs, None
            except Exception as exc:
                return request_id, (), str(exc)

        worker = FunctionWorker(work)
        worker.signals.result.connect(self._catalog_loaded)
        self._start_worker(worker)

    def _catalog_tick(self) -> None:
        elapsed = monotonic() - self._catalog_started
        self.catalog_status.setText(f"Çekimler yükleniyor… {elapsed:.0f} sn")

    @Slot(object)
    def _catalog_loaded(self, payload: object) -> None:
        request_id, runs, error = payload
        self._catalog_loading = False
        if request_id != self._catalog_request_id:
            self._start_catalog_load()
            return
        self.catalog_timer.stop()
        elapsed = monotonic() - self._catalog_started
        self._runs = runs
        if error:
            for combo in (self.period_combo, self.snapshot_combo, self.dataset_combo):
                combo.blockSignals(True)
                combo.clear()
                combo.blockSignals(False)
            self.catalog_status.setText("Çekim listesi yüklenemedi")
            self.catalog_status.setToolTip(str(error))
            self.page_label.setText("Çekim listesi yüklenemedi; Çekimleri Yenile ile tekrar deneyin.")
            return
        self.catalog_status.setText(f"{len(runs)} çekim • {elapsed:.1f} sn")
        self.catalog_status.setToolTip("")
        selected = self.period_combo.currentData()
        periods = sorted({run.period for run in runs}, reverse=True)
        populate_periods(self.period_combo, periods, selected=selected)
        for combo in (self.period_combo, self.snapshot_combo, self.dataset_combo):
            combo.setEnabled(True)
        self._reload_snapshots()

    def _reload_snapshots(self) -> None:
        period = self.period_combo.currentData()
        selected = self.snapshot_combo.currentData()
        self.snapshot_combo.blockSignals(True)
        self.snapshot_combo.clear()
        runs = [run for run in self._runs if run.period == period]
        run_labels = labels_for_runs(runs)
        for run in runs:
            raw_rows = int(run.datasets.get("approved_meter", {}).get("rows", 0))
            add_run_item(
                self.snapshot_combo, run,
                label=f"{run_labels[run.run_id]} — {raw_rows:,} ham satır",
            )
        if len(runs) > 1:
            self.snapshot_combo.addItem("Tüm çekimler (geçmiş dâhil)", "__all__")
        index = self.snapshot_combo.findData(selected)
        if index >= 0:
            self.snapshot_combo.setCurrentIndex(index)
        self.snapshot_combo.blockSignals(False)
        self._reload_views()

    def _selected_runs(self):
        period = self.period_combo.currentData()
        run_id = self.snapshot_combo.currentData()
        return [run for run in self._runs if run.period == period
                and (run_id == "__all__" or run.run_id == run_id)]

    def _remember_user_view(self, index: int) -> None:
        """Only a user's combo action opts into showing unnormalized raw rows."""
        dataset = self.dataset_combo.itemData(index)
        if dataset is not None:
            self._explicit_view = str(dataset)

    def _reload_views(self) -> None:
        runs = self._selected_runs()
        choices = available_meter_views(runs)
        selected = select_meter_view(choices, explicitly_selected=self._explicit_view)
        self.dataset_combo.blockSignals(True)
        self.dataset_combo.clear()
        for dataset, label in choices:
            self.dataset_combo.addItem(label, dataset)
        if selected is not None:
            index = self.dataset_combo.findData(selected)
            if index >= 0:
                self.dataset_combo.setCurrentIndex(index)
        self.dataset_combo.blockSignals(False)
        self._view_changed()

    def _view_changed(self, _index: int = -1) -> None:
        self.description_label.setText(
            describe_meter_view(
                self.dataset_combo.currentData(),
                all_runs=self.snapshot_combo.currentData() == "__all__",
            )
        )
        self.source_changed()

    def source_run_ids(self) -> tuple[str, ...]:
        return tuple(run.run_id for run in self._selected_runs())

    def selection_summary(self) -> str:
        parts = [self.dataset_combo.currentText(), str(self.period_combo.currentData() or '')]
        if self.snapshot_combo.currentData():
            parts.append(self.snapshot_combo.currentText())
        return ' · '.join(part for part in parts if part)

    def source_sql_factory(self):
        # Capture Qt selections on the GUI thread, before acquiring any lease.
        # A worker must never read QComboBox or follow a newer selection.
        period = self.period_combo.currentData()
        dataset = self.dataset_combo.currentData()
        run_ids = self.source_run_ids()
        catalog, engine = self.catalog, self.engine

        def build():
            if not period or not run_ids or not dataset:
                raise DatasetNotFoundError("Onaylı sayaç verisi için dönem/çekim bulunamadı.")
            runs = [catalog.get(run_id) for run_id in run_ids]
            if any(run.period != period or run.group != "approved_meter" for run in runs):
                raise DatasetNotFoundError("Seçili çekimin dönem/veri grubu değişmiş; listeyi yenileyin.")
            datasets = (str(dataset),)
            files = catalog.resolve_files(runs, datasets)
            columns_hint = catalog.resolve_columns(runs, datasets)
            return engine.parquet_source_with_columns(files, columns_hint)
        return build

    def build_source_sql(self) -> str:
        return self.source_sql_factory()()
