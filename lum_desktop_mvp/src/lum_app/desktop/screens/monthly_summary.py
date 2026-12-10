from __future__ import annotations

from PySide6.QtWidgets import QComboBox, QLabel

from lum_app.config import AppConfig
from lum_app.desktop.run_labels import add_run_item, enable_run_id_copy_menu, labels_for_runs
from lum_app.desktop.screens.base import ExplorerPage
from lum_app.desktop.period_selector import populate_periods
from lum_app.errors import DatasetNotFoundError
from lum_app.paths import RootLayout

DATASET_LABELS = {
    "production": "Üretim özetleri",
    "consumption": "Tüketim özetleri",
    "irregularity": "Usulsüzlük özetleri",
    "tax_groups": "VKN / Grup ana listesi",
    "__all__": "Tümü (dört veri seti; daha yavaş)",
}


class MonthlySummaryPage(ExplorerPage):
    def __init__(self, config: AppConfig, layout: RootLayout) -> None:
        super().__init__(
            config,
            layout,
            "1. LÜM Özet Verileri",
            "VKN/grup ana listesi ile üretim, tüketim ve usulsüzlük servislerinin ham "
            "çıktıları. Her yenileme ayrı çekim olarak saklanır; _lum_extracted_at "
            "sütunu dâhil tüm alanlar filtrelenebilir.",
        )
        self.period_combo = QComboBox()
        self.dataset_combo = QComboBox()
        self.snapshot_combo = QComboBox()
        enable_run_id_copy_menu(self.snapshot_combo)
        for key, label in DATASET_LABELS.items():
            self.dataset_combo.addItem(label, key)
        self.source_controls_layout.addWidget(QLabel("Dönem:"))
        self.source_controls_layout.addWidget(self.period_combo)
        self.source_controls_layout.addWidget(QLabel("Veri türü:"))
        self.source_controls_layout.addWidget(self.dataset_combo)
        self.source_controls_layout.addWidget(QLabel("Çekim:"))
        self.source_controls_layout.addWidget(self.snapshot_combo, 1)
        self.period_combo.currentIndexChanged.connect(self._reload_snapshots)
        self.period_combo.currentIndexChanged.connect(self.source_changed)
        self.dataset_combo.currentIndexChanged.connect(self.source_changed)
        self.snapshot_combo.currentIndexChanged.connect(self.source_changed)
        self.reload()

    def dictionary_sources(self):
        dataset = self.dataset_combo.currentData()
        return (('', 'monthly_summary', str(dataset)),) if dataset and dataset != '__all__' else ()

    def reload(self) -> None:
        selected_period = self.period_combo.currentData()
        populate_periods(self.period_combo, self.catalog.periods("monthly_summary"), selected=selected_period)
        self._reload_snapshots()

    def _reload_snapshots(self) -> None:
        period = self.period_combo.currentData()
        selected = self.snapshot_combo.currentData()
        self.snapshot_combo.blockSignals(True)
        self.snapshot_combo.clear()
        if period:
            runs = self.catalog.list_runs(group="monthly_summary", period=str(period))
            run_labels = labels_for_runs(runs)
            for run in runs:
                add_run_item(self.snapshot_combo, run, label=run_labels[run.run_id])
            if len(runs) > 1:
                self.snapshot_combo.addItem("Tüm çekimler (geçmiş dâhil)", "__all__")
        index = self.snapshot_combo.findData(selected) if selected else -1
        if index >= 0:
            self.snapshot_combo.setCurrentIndex(index)
        self.snapshot_combo.blockSignals(False)
        self.source_changed()

    def source_run_ids(self) -> tuple[str, ...]:
        run_id = self.snapshot_combo.currentData()
        period = self.period_combo.currentData()
        if run_id == '__all__' and period:
            return tuple(run.run_id for run in self.catalog.list_runs(
                group='monthly_summary', period=str(period)))
        return (str(run_id),) if run_id else ()

    def current_selection(self) -> dict:
        return {
            'period': self.period_combo.currentData(),
            'run_id': self.snapshot_combo.currentData(),
            'dataset': self.dataset_combo.currentData(),
        }

    def selection_summary(self) -> str:
        parts = [self.dataset_combo.currentText(), str(self.period_combo.currentData() or '')]
        if self.snapshot_combo.currentData():
            parts.append(self.snapshot_combo.currentText())
        return ' · '.join(part for part in parts if part)

    def build_source_sql(self) -> str:
        return self.build_source_sql_from(self.current_selection())

    def build_source_sql_from(self, selection: dict) -> str:
        period, run_id, dataset = selection['period'], selection['run_id'], selection['dataset']
        if not period or not run_id or not dataset:
            raise DatasetNotFoundError("Önce veri çekilmeli ve dönem/çekim seçilmeli.")
        runs = (
            self.catalog.list_runs(group="monthly_summary", period=str(period))
            if run_id == "__all__"
            else [self.catalog.get(str(run_id))]
        )
        datasets = (
            ("tax_groups", "production", "consumption", "irregularity")
            if dataset == "__all__"
            else (str(dataset),)
        )
        files = self.catalog.resolve_files(runs, datasets)
        columns_hint = self.catalog.resolve_columns(runs, datasets)
        return self.engine.parquet_source_with_columns(files, columns_hint)
