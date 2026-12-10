from __future__ import annotations

from PySide6.QtWidgets import QComboBox, QLabel

from lum_app.config import AppConfig
from lum_app.desktop.run_labels import add_run_item, enable_run_id_copy_menu, labels_for_runs
from lum_app.desktop.screens.base import ExplorerPage
from lum_app.desktop.period_selector import populate_periods
from lum_app.errors import DatasetNotFoundError
from lum_app.paths import RootLayout


class HourlyDetailPage(ExplorerPage):
    GROUP = "hourly_detail"
    TITLE = "4. Saatlik Detay Verileri"
    DATASETS = ("production", "consumption")

    def __init__(self, config: AppConfig, layout: RootLayout) -> None:
        super().__init__(
            config,
            layout,
            self.TITLE,
            ("Ham onaylı sayaç dönem–versiyon–meterId kombinasyonlarıyla çekilen saatlik veriler. "
             if self.GROUP in {"approved_meter_hourly_other", "approved_meter_phase_hourly"} else
            "Özet satırlarındaki id alanlarıyla çekilen saatlik üretim/tüketim (ve "
            "etkinleştirilirse usulsüzlük) verileri. Excel aktarımı yalnız filtreli ve "
            f"en çok {config.desktop.hourly_excel_export_limit:,} satır için yapılır."),
        )
        self.period_combo = QComboBox()
        self.dataset_combo = QComboBox()
        if self.GROUP in {"approved_meter_hourly_other", "approved_meter_phase_hourly"}:
            self.dataset_combo.addItem("Onaylı sayaç saatlik", "meter_hourly")
        else:
            labels = {"production": "Üretim", "consumption": "Tüketim",
                      "irregularity": "Usulsüzlük"}
            for dataset in self.DATASETS:
                if dataset != "irregularity" or config.services.hourly_irregularity_enabled:
                    self.dataset_combo.addItem(labels[dataset], dataset)
        self.view_combo = QComboBox()
        enable_run_id_copy_menu(self.view_combo)
        self.source_controls_layout.addWidget(QLabel("Dönem:"))
        self.source_controls_layout.addWidget(self.period_combo)
        if self.dataset_combo.count() > 1:
            self.source_controls_layout.addWidget(QLabel("Veri türü:"))
            self.source_controls_layout.addWidget(self.dataset_combo)
        self.source_controls_layout.addWidget(QLabel("Görünüm:"))
        self.source_controls_layout.addWidget(self.view_combo, 1)
        self.period_combo.currentIndexChanged.connect(self._reload_views)
        self.dataset_combo.currentIndexChanged.connect(self._reload_views)
        self.period_combo.currentIndexChanged.connect(self.source_changed)
        self.dataset_combo.currentIndexChanged.connect(self.source_changed)
        self.view_combo.currentIndexChanged.connect(self.source_changed)
        self.reload()

    @property
    def export_limit(self) -> int:
        return self.config.desktop.hourly_excel_export_limit

    def dictionary_sources(self):
        dataset = self.dataset_combo.currentData()
        return (('', self.GROUP, str(dataset)),) if dataset else ()

    def reload(self) -> None:
        selected = self.period_combo.currentData()
        populate_periods(self.period_combo, self.catalog.periods(self.GROUP), selected=selected)
        self._reload_views()

    def _reload_views(self) -> None:
        period = self.period_combo.currentData()
        dataset = self.dataset_combo.currentData()
        selected = self.view_combo.currentData()
        self.view_combo.blockSignals(True)
        self.view_combo.clear()
        if period and dataset:
            runs = [
                run
                for run in self.catalog.list_runs(group=self.GROUP, period=str(period))
                if str(dataset) in run.datasets
            ]
            if runs:
                self.view_combo.addItem("Güncel (detay ID bazında son çekim)", "__current__")
                self.view_combo.addItem("Tüm çekimler / geçmiş", "__all__")
                run_labels = labels_for_runs(runs)
                for run in runs:
                    add_run_item(self.view_combo, run, label=run_labels[run.run_id])
        index = self.view_combo.findData(selected) if selected else -1
        if index >= 0:
            self.view_combo.setCurrentIndex(index)
        self.view_combo.blockSignals(False)
        self.source_changed()

    def source_run_ids(self) -> tuple[str, ...]:
        period = self.period_combo.currentData()
        dataset = self.dataset_combo.currentData()
        view = self.view_combo.currentData()
        if not period or not dataset or not view:
            return ()
        if view in {'__current__', '__all__'}:
            return tuple(run.run_id for run in self.catalog.list_runs(
                group=self.GROUP, period=str(period)) if str(dataset) in run.datasets)
        return (str(view),)

    def current_selection(self) -> dict:
        return {'period': self.period_combo.currentData(),
                'dataset': self.dataset_combo.currentData(),
                'view': self.view_combo.currentData()}

    def selection_summary(self) -> str:
        return ' · '.join(part for part in (
            self.dataset_combo.currentText(), str(self.period_combo.currentData() or ''),
            self.view_combo.currentText()) if part)

    def build_source_sql(self) -> str:
        return self.build_source_sql_from(self.current_selection())

    def build_source_sql_from(self, selection: dict) -> str:
        period, dataset, view = selection['period'], selection['dataset'], selection['view']
        if not period or not dataset or not view:
            raise DatasetNotFoundError("Saatlik detay verisi bulunamadı.")
        if view in {"__current__", "__all__"}:
            runs = [
                run
                for run in self.catalog.list_runs(group=self.GROUP, period=str(period))
                if str(dataset) in run.datasets
            ]
        else:
            runs = [self.catalog.get(str(view))]
        datasets = (str(dataset),)
        files = self.catalog.resolve_files(reversed(runs), datasets)
        source = self.engine.parquet_source_with_columns(
            files,
            self.catalog.resolve_columns(runs, datasets),
        )
        return self.engine.latest_per_source(source) if view == "__current__" else source


class HourlyProductionPage(HourlyDetailPage):
    TITLE = "4- Saatlik Üretim"
    DATASETS = ("production",)


class HourlyConsumptionPage(HourlyDetailPage):
    TITLE = "4- Saatlik Tüketim"
    DATASETS = ("consumption",)


class HourlyIrregularityPage(HourlyDetailPage):
    TITLE = "4- Saatlik Usulsüzlük"
    DATASETS = ("irregularity",)
