from __future__ import annotations

from lum_app.analysis.sources import merged_summary_meter_sql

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

    def current_selection(self) -> dict:
        return {'summary_run_id': self.summary_run_combo.currentData(),
                'meter_run_id': self.meter_run_combo.currentData(),
                'dataset': self.dataset_combo.currentData()}

    def selection_summary(self) -> str:
        return ' · '.join(part for part in (
            self.dataset_combo.currentText(), self.summary_run_combo.currentText(),
            self.meter_run_combo.currentText()) if part)

    def build_source_sql(self) -> str:
        return self.build_source_sql_from(self.current_selection())

    def build_source_sql_from(self, selection: dict) -> str:
        summary_run_id = selection['summary_run_id']
        meter_run_id = selection['meter_run_id']
        dataset = selection['dataset']
        if not summary_run_id or not meter_run_id or not dataset:
            raise DatasetNotFoundError(
                "Merge için aynı dönemde hem LÜM özet hem onaylı sayaç çekimi bulunmalı."
            )
        # Same join as the analysis screen's "1+2 Birleşik" source (one implementation).
        return merged_summary_meter_sql(
            self.engine, self.catalog, self.config,
            self.catalog.get(str(summary_run_id)), self.catalog.get(str(meter_run_id)), str(dataset),
        )
