from __future__ import annotations

from PySide6.QtWidgets import QComboBox, QLabel

from lum_app.config import AppConfig
from lum_app.desktop.run_labels import add_run_item, enable_run_id_copy_menu, labels_for_runs
from lum_app.desktop.screens.base import ExplorerPage
from lum_app.desktop.period_selector import populate_periods
from lum_app.errors import DatasetNotFoundError
from lum_app.paths import RootLayout

GROUPS = {
    "approved_meter_hourly": "Onaylı sayaç saatlik (eski karma çekimler)",
    "approved_meter_hourly_other": "Onaylı sayaç saatlik (diğer)",
    "approved_meter_phase_hourly": "Tek/üç zamanlı saatlik çekimi",
    "monthly_summary": "LÜM özet çekimi",
    "approved_meter": "Onaylı sayaç çekimi",
    "hourly_detail": "Saatlik detay çekimi",
}
ALL_STATUSES = {"success", "partial", "failed"}


class ErrorLogPage(ExplorerPage):
    def __init__(self, config: AppConfig, layout: RootLayout) -> None:
        super().__init__(
            config,
            layout,
            "Hata Kayıtları",
            "Veri çekimlerinde ve normalizasyon işlemlerinde oluşan ayrıntılı hata "
            "kayıtları. Bütün sütunlar filtrelenebilir ve sonuç Excel'e aktarılabilir.",
        )
        self.group_combo = QComboBox()
        for value, label in GROUPS.items():
            self.group_combo.addItem(label, value)
        self.period_combo = QComboBox()
        self.run_combo = QComboBox()
        enable_run_id_copy_menu(self.run_combo)
        for label, widget in (
            ("İşlem:", self.group_combo),
            ("Dönem:", self.period_combo),
            ("Çekim:", self.run_combo),
        ):
            self.source_controls_layout.addWidget(QLabel(label))
            self.source_controls_layout.addWidget(widget, 1 if label == "Çekim:" else 0)

        self.group_combo.currentIndexChanged.connect(self._reload_periods)
        self.period_combo.currentIndexChanged.connect(self._reload_runs)
        self.run_combo.currentIndexChanged.connect(self.source_changed)
        self.reload()

    def dictionary_sources(self):
        group = self.group_combo.currentData()
        return (('', str(group), 'errors'),) if group else ()

    def reload(self) -> None:
        self._reload_periods()

    def _reload_periods(self) -> None:
        group = self.group_combo.currentData()
        current = self.period_combo.currentData()
        runs = self.catalog.list_runs(group=str(group), statuses=ALL_STATUSES) if group else []
        periods = sorted({run.period for run in runs}, reverse=True)
        populate_periods(self.period_combo, periods, selected=current)
        self._reload_runs()

    def _reload_runs(self) -> None:
        group = self.group_combo.currentData()
        period = self.period_combo.currentData()
        current = self.run_combo.currentData()
        self.run_combo.blockSignals(True)
        self.run_combo.clear()
        if group and period:
            runs = [
                run for run in self.catalog.list_runs(
                    group=str(group), period=str(period), statuses=ALL_STATUSES
                ) if run.error_count and "errors" in run.datasets
            ]
            run_labels = labels_for_runs(runs)
            for run in runs:
                suffix = f" — {run.error_count} hata"
                add_run_item(self.run_combo, run, label=run_labels[run.run_id] + suffix)
        if current:
            index = self.run_combo.findData(current)
            if index >= 0:
                self.run_combo.setCurrentIndex(index)
        self.run_combo.blockSignals(False)
        self.source_changed()

    def source_run_ids(self) -> tuple[str, ...]:
        run_id = self.run_combo.currentData()
        return (str(run_id),) if run_id else ()

    def current_selection(self) -> dict:
        return {'run_id': self.run_combo.currentData()}

    def selection_summary(self) -> str:
        return self.run_combo.currentText()

    def build_source_sql(self) -> str:
        return self.build_source_sql_from(self.current_selection())

    def build_source_sql_from(self, selection: dict) -> str:
        run_id = selection['run_id']
        if not run_id:
            raise DatasetNotFoundError("Seçilen işlem/dönem için ayrıntılı hata kaydı yok.")
        run = self.catalog.get(str(run_id))
        files = self.catalog.files(run, "errors")
        columns = self.catalog.resolve_columns([run], ("errors",))
        return self.engine.parquet_source_with_columns(files, columns)
