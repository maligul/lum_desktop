from __future__ import annotations

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMainWindow,
    QStackedWidget, QVBoxLayout, QWidget,
)

from lum_app.config import AppConfig
from lum_app.desktop.screens.risk import RiskPage
from lum_app.desktop.screens.workspace import WorkspacePage
from lum_app.desktop.screens.approved_meter import ApprovedMeterPage
from lum_app.desktop.screens.approved_meter_hourly import (
    ApprovedMeterHourlyPage, ApprovedMeterPhaseHourlyPage,
)
from lum_app.desktop.screens.data_management import DataManagementPage
from lum_app.desktop.screens.data_model import DataModelPage
from lum_app.desktop.screens.errors import ErrorLogPage
from lum_app.desktop.screens.hourly_detail import (
    HourlyConsumptionPage, HourlyIrregularityPage, HourlyProductionPage,
)
from lum_app.desktop.screens.merged import MergedPage
from lum_app.desktop.screens.monthly_summary import MonthlySummaryPage
from lum_app.desktop.screens.trash import TrashPage
from lum_app.paths import RootLayout
from lum_app.storage.catalog import RunCatalog

# Pages that list runs from the shared background snapshot (memory-only).
SNAPSHOT_PAGES = frozenset({
    'error_page', 'monthly_page', 'merged_page', 'hourly_production_page',
    'hourly_consumption_page', 'hourly_irregularity_page', 'future_page',
    'phase_hourly_page',
})


class _CatalogBridge(QObject):
    """Carries refresh-thread notifications onto the GUI thread (queued)."""

    changed = Signal()


class MainWindow(QMainWindow):
    """Create screens only when visited; avoid repeated startup manifest scans."""

    _PAGE_CLASSES = {
        'data_management': DataManagementPage,
        'trash_page': TrashPage,
        'column_dictionary_page': DataModelPage,
        'error_page': ErrorLogPage,
        'monthly_page': MonthlySummaryPage,
        'meter_page': ApprovedMeterPage,
        'merged_page': MergedPage,
        'hourly_production_page': HourlyProductionPage,
        'hourly_consumption_page': HourlyConsumptionPage,
        'hourly_irregularity_page': HourlyIrregularityPage,
        'future_page': ApprovedMeterHourlyPage,
        'phase_hourly_page': ApprovedMeterPhaseHourlyPage,
        'analysis_page': WorkspacePage,
        'risk_page': RiskPage,
    }

    def __init__(self, config: AppConfig, layout: RootLayout) -> None:
        super().__init__()
        self.config = config
        self.layout = layout
        from lum_app import __version__
        # Version visible to EXE users (P4 / support: both PCs must match).
        self.setWindowTitle(f'LÜM Desktop v{__version__}')
        self.resize(1500, 900)
        self.navigation = QListWidget()
        self.navigation.setFixedWidth(290)
        self.stack = QStackedWidget()
        self._page_instances: dict[str, QWidget] = {}
        self._page_names: list[str] = []
        self._dirty_pages: set[str] = set()
        page_labels = [
            ('Veri Yönetimi', 'data_management'),
            ('Hata Kayıtları', 'error_page'),
            ('1  LÜM Özet Verileri', 'monthly_page'),
            ('2  Onaylı Sayaç Verileri', 'meter_page'),
            ('3  Karşılaştırma', 'merged_page'),
            ('4- Saatlik Üretim', 'hourly_production_page'),
            ('4- Saatlik Tüketim', 'hourly_consumption_page'),
        ]
        if config.services.hourly_irregularity_enabled:
            page_labels.append(('4- Saatlik Usulsüzlük', 'hourly_irregularity_page'))
        page_labels.extend([
            ('5- Onaylı Sayaç Verileri- Saatlik', 'future_page'),
            ('6- Tek/Üç Zamanlı Sayaç Detay', 'phase_hourly_page'),
            ('7  Analiz', 'analysis_page'),
            ('8  Risk Analizi', 'risk_page'),
            ('Çöp Kutusu', 'trash_page'),
            ('Veri Modeli', 'column_dictionary_page'),
        ])
        for label, name in page_labels:
            self._page_names.append(name)
            self.navigation.addItem(QListWidgetItem(label))
            self.stack.addWidget(QWidget())  # cheap placeholder, no disk I/O

        brand = QLabel('LÜM DESKTOP')
        brand.setObjectName('brand')
        root_label = QLabel(str(layout.root))
        root_label.setWordWrap(True)
        root_label.setObjectName('rootPath')
        sidebar = QVBoxLayout()
        sidebar.addWidget(brand)
        sidebar.addWidget(root_label)
        sidebar.addWidget(self.navigation, 1)
        sidebar_widget = QWidget()
        sidebar_widget.setLayout(sidebar)
        sidebar_widget.setFixedWidth(310)

        central_layout = QHBoxLayout()
        central_layout.setContentsMargins(0, 0, 0, 0)
        central_layout.addWidget(sidebar_widget)
        central_layout.addWidget(self.stack, 1)
        central = QWidget()
        central.setLayout(central_layout)
        self.setCentralWidget(central)

        # v0.1.35: one background catalog refresh for the whole window.
        self._catalog = RunCatalog(layout, cache_ttl=10.0, background=True)
        self._catalog_bridge = _CatalogBridge()
        self._catalog_bridge.changed.connect(self._catalog_changed, Qt.QueuedConnection)
        self._catalog_listener = self._catalog_bridge.changed.emit
        self._catalog.add_listener(self._catalog_listener)
        # Start the warm-up once the event loop runs, after the first screen
        # is built, so the scan does not compete with window start-up.
        self._catalog_warm_started = False
        QTimer.singleShot(0, self._start_catalog_warmup)

        self.navigation.currentRowChanged.connect(self._activate_page)
        self.navigation.setCurrentRow(0)
        self.data_management.data_changed.connect(self._reload_data_pages)
        from PySide6.QtWidgets import QPushButton as _Button
        self.mirror_button = _Button('Yerel önbellek…')
        self.mirror_button.setFlat(True)
        self.mirror_button.clicked.connect(self._open_mirror_panel)
        self.statusBar().addPermanentWidget(self.mirror_button)
        self.statusBar().showMessage(
            'Hazır' if self._catalog.snapshot_ready() else 'Çekim listesi arka planda yükleniyor…'
        )
        self.setStyleSheet('''
            QMainWindow { background: #f5f7fa; }
            #brand { font-size: 20px; font-weight: 700; color: #123b5d; padding: 12px; }
            #rootPath { color: #536878; padding: 0 12px 12px 12px; }
            #pageTitle { font-size: 22px; font-weight: 700; color: #123b5d; }
            QListWidget { border: none; background: #eaf0f5; font-size: 14px; }
            QListWidget::item { padding: 13px; }
            QListWidget::item:selected { background: #1f6f9f; color: white; }
            QPushButton { padding: 7px 12px; }
            QTableView { background: white; gridline-color: #d8e0e8; }
        ''')

    def _ensure_page(self, name: str) -> QWidget:
        existing = self._page_instances.get(name)
        if existing is not None:
            return existing
        page = self._PAGE_CLASSES[name](self.config, self.layout)
        index = self._page_names.index(name)
        placeholder = self.stack.widget(index)
        self.stack.removeWidget(placeholder)
        placeholder.deleteLater()
        self.stack.insertWidget(index, page)
        self._page_instances[name] = page
        if name == 'trash_page':
            page.data_changed.connect(self._reload_data_pages)
        if name == 'column_dictionary_page':
            page.dictionary_changed.connect(self._dictionary_changed)
        return page

    @property
    def data_management(self):
        return self._ensure_page('data_management')

    @property
    def column_dictionary_page(self):
        return self._ensure_page('column_dictionary_page')

    @property
    def error_page(self):
        return self._ensure_page('error_page')

    @property
    def monthly_page(self):
        return self._ensure_page('monthly_page')

    @property
    def meter_page(self):
        return self._ensure_page('meter_page')

    @property
    def merged_page(self):
        return self._ensure_page('merged_page')

    @property
    def hourly_production_page(self):
        return self._ensure_page('hourly_production_page')

    @property
    def hourly_consumption_page(self):
        return self._ensure_page('hourly_consumption_page')

    @property
    def hourly_irregularity_page(self):
        if not self.config.services.hourly_irregularity_enabled:
            return None
        return self._ensure_page('hourly_irregularity_page')

    @property
    def future_page(self):
        return self._ensure_page('future_page')

    @property
    def phase_hourly_page(self):
        return self._ensure_page('phase_hourly_page')

    def _activate_page(self, index: int) -> None:
        if 0 <= index < len(self._page_names):
            name = self._page_names[index]
            existed = name in self._page_instances
            page = self._ensure_page(name)
            if existed and name != 'data_management':
                if name == 'meter_page':
                    # Refresh off-thread; even cache epoch checks touch SMB.
                    page.reload()
                elif name == 'column_dictionary_page':
                    page.reload()
                elif name == 'trash_page':
                    # TrashPage has no RunCatalog. Its reload is asynchronous.
                    page.reload()
                elif name in self._dirty_pages:
                    # Memory-only since v0.1.35: selectors come from the snapshot.
                    page.reload()
            self._dirty_pages.discard(name)
            # Never scan here: a stale snapshot is refreshed by a daemon thread
            # and _catalog_changed() updates pages when content really changed.
            if getattr(self, '_catalog_warm_started', False):
                self._catalog.refresh_if_stale()
            self.stack.setCurrentIndex(index)
            if existed and hasattr(page, 'refresh_dictionary_display'):
                page.refresh_dictionary_display()

    def closeEvent(self, event) -> None:
        management = self._page_instances.get('data_management')
        if management is not None and management.running:
            management.stop()
            event.ignore()
            self.statusBar().showMessage(
                'Aktif çekim durduruluyor. Kaydedilen verilerin tamamlanmasını bekleyin.'
            )
            return
        self._catalog.remove_listener(self._catalog_listener)
        super().closeEvent(event)

    def _start_catalog_warmup(self) -> None:
        self._catalog_warm_started = True
        self._catalog.request_refresh()

    def _current_page_name(self) -> str | None:
        index = self.stack.currentIndex()
        return self._page_names[index] if 0 <= index < len(self._page_names) else None

    def _catalog_changed(self) -> None:
        """GUI thread: the background snapshot changed (or first arrived)."""
        error = self._catalog.last_error()
        visited = [name for name in self._page_instances if name in SNAPSHOT_PAGES]
        self._dirty_pages.update(visited)
        current = self._current_page_name()
        if current in visited:
            page = self._page_instances[current]
            combo = getattr(page, 'period_combo', None)
            # Fill an empty page at once. A populated page keeps the user's
            # filters; it is refreshed on the next visit (selection preserved).
            if combo is None or combo.count() == 0:
                page.reload()
                self._dirty_pages.discard(current)
        if error:
            self.statusBar().showMessage(
                f'Çekim listesi yenilenemedi; son liste gösteriliyor ({error})', 10000)
        else:
            self.statusBar().showMessage('Çekim listesi güncel', 4000)

    def _dictionary_changed(self) -> None:
        # Only presentation metadata changes: do not reload source manifests
        # or requery millions of rows when another user renames a column.
        for page in self._page_instances.values():
            if hasattr(page, 'refresh_dictionary_display'):
                page.refresh_dictionary_display()
        self.statusBar().showMessage('Ortak sütun başlıkları yenilendi', 5000)

    def _reload_data_pages(self) -> None:
        # Do not synchronously read every visited screen's manifest selection
        # after a long-running Trash move. That blocked the GUI *again*.
        # Visiting a page next time reloads its selectors on demand.
        self.data_management.catalog.invalidate_cache()
        self._dirty_pages.update(
            name for name in self._page_instances if name != 'data_management'
        )
        self.statusBar().showMessage('Katalog değişti; sayfalar açıldığında yenilenecek', 5000)

    def _open_mirror_panel(self) -> None:
        from PySide6.QtWidgets import QMessageBox
        from lum_app.desktop.mirror_panel import MirrorPanel
        from lum_app.storage.catalog import RunCatalog
        from lum_app.storage.mirror import default_mirror
        mirror = default_mirror()
        if mirror is None:
            QMessageBox.information(self, 'Yerel önbellek',
                                    'Yerel önbellek kapalı ([desktop] mirror_enabled = false).')
            return
        MirrorPanel(mirror, self.layout, RunCatalog(self.layout), self).exec()
