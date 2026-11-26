from __future__ import annotations

from PySide6.QtWidgets import QComboBox, QLabel

from lum_app.config import AppConfig
from lum_app.desktop.run_labels import add_run_item, enable_run_id_copy_menu, labels_for_runs
from lum_app.desktop.screens.base import ExplorerPage
from lum_app.desktop.period_selector import populate_periods
from lum_app.errors import DatasetNotFoundError
from lum_app.paths import RootLayout


class MergedPage(ExplorerPage):
    def __init__(self, config: AppConfig, layout: RootLayout) -> None:
        super().__init__(
            config,
            layout,
            "3. Özet + Onaylı Sayaç Karşılaştırması",
            "Seçilen LÜM özet çekimi, aynı dönem ve sayaç ID üzerinden onaylı sayaç "
            "çekimine LEFT JOIN ile bağlanır. Özet alanları summary__, sayaç alanları "
            "meter__ önekiyle gösterilir; versiyon dâhil tüm sayaç alanları korunur.",
        )
        self.period_combo = QComboBox()
        self.dataset_combo = QComboBox()
        self.dataset_combo.addItem("Üretim", "production")
        self.dataset_combo.addItem("Tüketim", "consumption")
        self.dataset_combo.addItem("Usulsüzlük", "irregularity")
        self.summary_run_combo = QComboBox()
        self.meter_run_combo = QComboBox()
        enable_run_id_copy_menu(self.summary_run_combo)
        enable_run_id_copy_menu(self.meter_run_combo)
        for label, widget in (
            ("Dönem:", self.period_combo),
            ("Özet türü:", self.dataset_combo),
            ("Özet çekimi:", self.summary_run_combo),
            ("Sayaç çekimi:", self.meter_run_combo),
        ):
            self.source_controls_layout.addWidget(QLabel(label))
            self.source_controls_layout.addWidget(widget, 1 if "çekimi" in label else 0)
        self.period_combo.currentIndexChanged.connect(self._reload_runs)
        self.period_combo.currentIndexChanged.connect(self.source_changed)
        self.dataset_combo.currentIndexChanged.connect(self.source_changed)
        self.summary_run_combo.currentIndexChanged.connect(self.source_changed)
        self.meter_run_combo.currentIndexChanged.connect(self.source_changed)
        self.reload()

    def dictionary_sources(self):
        dataset = self.dataset_combo.currentData()
        if not dataset:
            return ()
        return (
            ('summary__', 'monthly_summary', str(dataset)),
            ('meter__', 'approved_meter', 'approved_meter_normalized'),
            ('meter__', 'approved_meter', 'approved_meter'),
        )

    def reload(self) -> None:
        current = self.period_combo.currentData()
        summary_periods = set(self.catalog.periods("monthly_summary"))
        meter_periods = set(self.catalog.periods("approved_meter"))
        periods = sorted(summary_periods | meter_periods, reverse=True)
        populate_periods(self.period_combo, periods, selected=current)
        self._reload_runs()

    def _reload_runs(self) -> None:
        period = self.period_combo.currentData()
        for combo, group in (
            (self.summary_run_combo, "monthly_summary"),
            (self.meter_run_combo, "approved_meter"),
        ):
            selected = combo.currentData()
            combo.blockSignals(True)
            combo.clear()
            if period:
                runs = self.catalog.list_runs(group=group, period=str(period))
                run_labels = labels_for_runs(runs)
                for run in runs:
                    add_run_item(combo, run, label=run_labels[run.run_id])
            index = combo.findData(selected) if selected else -1
            if index >= 0:
                combo.setCurrentIndex(index)
            combo.blockSignals(False)
        self.source_changed()

    def source_run_ids(self) -> tuple[str, ...]:
        return tuple(str(run_id) for run_id in (
            self.summary_run_combo.currentData(), self.meter_run_combo.currentData()
        ) if run_id)

    def build_source_sql(self) -> str:
        summary_run_id = self.summary_run_combo.currentData()
        meter_run_id = self.meter_run_combo.currentData()
        dataset = self.dataset_combo.currentData()
        if not summary_run_id or not meter_run_id or not dataset:
            raise DatasetNotFoundError(
                "Merge için aynı dönemde hem LÜM özet hem onaylı sayaç çekimi bulunmalı."
            )
        summary_run = self.catalog.get(str(summary_run_id))
        summary_datasets = (str(dataset),)
        summary_sql = self.engine.parquet_source_with_columns(
            self.catalog.files(summary_run, str(dataset)),
            self.catalog.resolve_columns([summary_run], summary_datasets),
        )
        # Historical summaries may contain an EIC but have an empty meterId.
        # Derive this only in the comparison query; no stored rows are changed.
        summary_sql = self.engine.summary_with_meter_fallback(
            summary_sql,
            meter_column=self.config.columns.summary_meter_id,
            eic_columns=(
                self.config.columns.production_eic if dataset == "production"
                else self.config.columns.consumption_eic,
                "uniqueId", "eic", "etsoCode", "uniqueId/eic",
            ),
        )
        meter_run = self.catalog.get(str(meter_run_id))
        meter_dataset = (
            "approved_meter_normalized"
            if "approved_meter_normalized" in meter_run.datasets
            else "approved_meter"
        )
        meter_sql = self.engine.parquet_source_with_columns(
            self.catalog.files(meter_run, meter_dataset),
            self.catalog.resolve_columns([meter_run], (meter_dataset,)),
        )
        return self.engine.merged_source(
            summary_sql,
            meter_sql,
            summary_meter_id=self.config.columns.summary_meter_id,
            meter_meter_id=self.config.columns.approved_meter_id,
        )
