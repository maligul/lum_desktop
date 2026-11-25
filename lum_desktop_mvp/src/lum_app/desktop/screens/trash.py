"""On-demand, shared-root Trash inventory, recovery and explicit restore/purge UI."""
from __future__ import annotations

from PySide6.QtCore import Qt, QThreadPool, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QHBoxLayout, QInputDialog, QLabel, QMessageBox,
    QProgressBar, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from lum_app.config import AppConfig
from lum_app.desktop.workers import FunctionWorker
from lum_app.paths import RootLayout
from lum_app.storage.trash import TrashService


class TrashPage(QWidget):
    data_changed = Signal()

    def __init__(self, config: AppConfig, layout: RootLayout) -> None:
        super().__init__()
        self.config = config
        self.layout = layout
        self.service = TrashService(layout)
        self.pool = QThreadPool.globalInstance()
        self._workers: dict[int, FunctionWorker] = {}
        self._items: dict[str, dict] = {}
        self._busy = False
        self._reload_after_finish = False
        self._show_error_dialog = False

        title = QLabel('Çöp Kutusu')
        title.setObjectName('pageTitle')
        description = QLabel(
            'Silinen çekimler ortak veri kökünde korunur. Geri Yükle eski Run ID ve '
            'dosyaları aynen geri getirir. Kalıcı Sil geri alınamaz; ayrı Run ID onayı ister.'
        )
        description.setWordWrap(True)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels([
            'Silinme zamanı', 'Dönem', 'Grup', 'Teknik Run ID', 'Boyut', 'Durum',
        ])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.status_label = QLabel('Çöp Kutusu listesi henüz yüklenmedi.')
        self.activity_bar = QProgressBar()
        self.activity_bar.setRange(0, 0)
        self.activity_bar.hide()
        self.reload_button = QPushButton('Listeyi Yenile')
        self.restore_button = QPushButton('Seçili Çekimi Geri Yükle')
        self.purge_button = QPushButton('Seçili Çekimi Kalıcı Sil')
        self.purge_button.setStyleSheet('color: #9c241d; font-weight: bold;')
        self.recover_button = QPushButton('Yarım Kalan İşlemleri Kontrol Et')
        buttons = QHBoxLayout()
        buttons.addWidget(self.reload_button)
        buttons.addWidget(self.restore_button)
        buttons.addWidget(self.purge_button)
        buttons.addWidget(self.recover_button)
        buttons.addStretch(1)
        root = QVBoxLayout(self)
        root.addWidget(title)
        root.addWidget(description)
        root.addLayout(buttons)
        root.addWidget(self.status_label)
        root.addWidget(self.activity_bar)
        root.addWidget(self.table, 1)
        self.reload_button.clicked.connect(self.reload)
        self.restore_button.clicked.connect(self.restore_selected)
        self.purge_button.clicked.connect(self.purge_selected)
        self.recover_button.clicked.connect(self.recover_incomplete)
        self.reload()

    def _start_worker(self, worker: FunctionWorker) -> None:
        key = id(worker)
        worker.setAutoDelete(False)
        self._workers[key] = worker
        worker.signals.finished.connect(lambda key=key: self._workers.pop(key, None))
        self.pool.start(worker)

    def reload(self) -> None:
        if self._busy:
            return
        self._execute(self.service.list_items, message='Çöp Kutusu listesi ağdan okunuyor...',
                      on_result=self._items_loaded, show_error_dialog=False)

    def _items_loaded(self, rows: object) -> None:
        self.table.setRowCount(0)
        self._items = {str(row['trash_id']): row for row in rows}
        for row_number, entry in enumerate(rows):
            self.table.insertRow(row_number)
            fields = (
                str(entry.get('created_at', ''))[:19], str(entry['period']),
                str(entry['group']), str(entry['run_id']),
                f"{int(entry.get('total_bytes', 0)):,} bayt", str(entry['state']),
            )
            for index, value in enumerate(fields):
                cell = QTableWidgetItem(value)
                if index == 0:
                    cell.setData(Qt.UserRole, entry['trash_id'])
                self.table.setItem(row_number, index, cell)
        self.status_label.setText(f'{len(rows)} Çöp Kutusu kaydı bulundu.')
        if rows:
            self.table.selectRow(0)

    def _selected(self) -> dict | None:
        row = self.table.currentRow()
        if row < 0 or self.table.item(row, 0) is None:
            return None
        key = self.table.item(row, 0).data(Qt.UserRole)
        return self._items.get(str(key))

    def _execute(self, action, *, message: str, on_result=None,
                 show_error_dialog: bool = True) -> None:
        if self._busy:
            return
        self._busy = True
        self._show_error_dialog = show_error_dialog
        self.status_label.setText(message)
        self.activity_bar.show()
        for button in (self.reload_button, self.restore_button, self.purge_button, self.recover_button):
            button.setEnabled(False)
        worker = FunctionWorker(action)
        worker.signals.result.connect(on_result or self._success)
        worker.signals.error.connect(self._error)
        worker.signals.finished.connect(self._finish)
        self._start_worker(worker)

    def _finish(self) -> None:
        self._busy = False
        self.activity_bar.hide()
        for button in (self.reload_button, self.restore_button, self.purge_button, self.recover_button):
            button.setEnabled(True)
        if self._reload_after_finish:
            self._reload_after_finish = False
            QTimer.singleShot(0, self.reload)

    def _success(self, result: object) -> None:
        self._reload_after_finish = True
        self.data_changed.emit()
        self.status_label.setText('İşlem tamamlandı. Liste yenileniyor...')

    def _error(self, traceback_text: str) -> None:
        last = traceback_text.strip().splitlines()[-1] if traceback_text.strip() else 'Bilinmeyen hata'
        self.status_label.setText('İşlem başarısız: ' + last)
        if self._show_error_dialog:
            QMessageBox.critical(self, 'Çöp Kutusu işlemi başarısız', last)

    def restore_selected(self) -> None:
        selected = self._selected()
        if selected is None or selected['state'] != 'trashed' or self._busy:
            return
        if QMessageBox.question(
            self, 'Çekimi Geri Yükle',
            f"{selected['run_id']} çekimi özgün konumuna geri yüklensin mi?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        identifier = str(selected['trash_id'])
        self._execute(lambda: self.service.restore(identifier), message='Geri yükleniyor…')

    def purge_selected(self) -> None:
        selected = self._selected()
        if selected is None or selected['state'] != 'trashed' or self._busy:
            return
        exact = str(selected['run_id'])
        entered, ok = QInputDialog.getText(
            self, 'Geri Alınamaz Silme',
            f'Kalıcı silmeyi onaylamak için teknik Run ID’yi aynen girin: {exact}',
        )
        if not ok or entered != exact:
            return
        if QMessageBox.question(
            self, 'SON ONAY — Kalıcı Silme',
            f'{exact} ve bu çekime ait özel veriler geri alınamayacak şekilde silinecek. Devam edilsin mi?',
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        identifier = str(selected['trash_id'])
        self._execute(
            lambda: self.service.permanently_delete(identifier, confirmed_run_id=exact),
            message='Kalıcı silme denetleniyor…',
        )

    def recover_incomplete(self) -> None:
        if self._busy:
            return
        if QMessageBox.question(
            self, 'Yarım kalan işlemler',
            'Yarım kalan Çöp Kutusu işlemlerini doğrulayarak kurtarma denensin mi?',
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        self._execute(self.service.recover_incomplete, message='İşlem günlükleri kontrol ediliyor…')
