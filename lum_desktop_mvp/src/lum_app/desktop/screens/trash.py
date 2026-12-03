"""On-demand, shared-root Trash inventory, recovery and explicit restore/purge UI."""
from __future__ import annotations

from PySide6.QtCore import Qt, QThreadPool, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QHBoxLayout, QInputDialog, QLabel,
    QListWidget, QListWidgetItem, QMessageBox, QProgressBar, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from lum_app.config import AppConfig
from lum_app.desktop.workers import FunctionWorker
from lum_app.paths import RootLayout
from lum_app.storage.run_maintenance import (
    AbandonedRun, RunMaintenanceError, find_abandoned_runs, mark_abandoned,
)
from lum_app.storage.trash import TrashService


class AbandonedRunsDialog(QDialog):
    """One-step picker: all stuck runs checked; one button closes the selection."""

    def __init__(self, candidates: list[AbandonedRun], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle('Takılı Kalmış Çekimler')
        self.resize(640, 360)
        info = QLabel(
            'Bu çekimler uygulama veri çekerken kapandığı için "çalışıyor" durumunda kalmış. '
            'En az 24 saattir değişmiyorlar ve hiçbir bilgisayarda aktif kilitleri yok.\n\n'
            'Seçilenler "başarısız" olarak kapatılır; veri dosyalarına dokunulmaz. '
            'Kapatılan çekimleri daha sonra Veri Yönetimi\'nden Çöp Kutusuna taşıyabilirsiniz.'
        )
        info.setWordWrap(True)
        self.list = QListWidget()
        for item in candidates:
            row = QListWidgetItem(TrashPage._abandoned_label(item))
            row.setData(Qt.UserRole, item.run_id)
            row.setFlags(row.flags() | Qt.ItemIsUserCheckable)
            row.setCheckState(Qt.Checked)
            self.list.addItem(row)
        buttons = QDialogButtonBox()
        self.close_button = buttons.addButton('Seçilenleri Kapat', QDialogButtonBox.AcceptRole)
        buttons.addButton('Vazgeç', QDialogButtonBox.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.list.itemChanged.connect(self._update_button)
        layout = QVBoxLayout(self)
        layout.addWidget(info)
        layout.addWidget(self.list, 1)
        layout.addWidget(buttons)

    def selected_run_ids(self) -> list[str]:
        return [str(self.list.item(i).data(Qt.UserRole)) for i in range(self.list.count())
                if self.list.item(i).checkState() == Qt.Checked]

    def _update_button(self, *_args) -> None:
        self.close_button.setEnabled(bool(self.selected_run_ids()))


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
        self._notice = ''   # result message kept visible across the list reload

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
        self.abandoned_button = QPushButton('Takılı Çekimleri Bul')
        self.abandoned_button.setToolTip(
            'Uygulama kapandığı için "çalışıyor" durumunda kalmış, 24 saattir değişmeyen ve '
            'aktif kilidi olmayan çekimleri bulur; seçileni "başarısız" olarak kapatır. '
            'Veri dosyalarına dokunmaz.'
        )
        buttons = QHBoxLayout()
        buttons.addWidget(self.reload_button)
        buttons.addWidget(self.restore_button)
        buttons.addWidget(self.purge_button)
        buttons.addWidget(self.recover_button)
        buttons.addWidget(self.abandoned_button)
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
        self.abandoned_button.clicked.connect(self.find_abandoned)
        self.reload()

    def _action_buttons(self):
        return (self.reload_button, self.restore_button, self.purge_button,
                self.recover_button, self.abandoned_button)

    def _start_worker(self, worker: FunctionWorker) -> None:
        key = id(worker)
        worker.setAutoDelete(False)
        self._workers[key] = worker
        worker.signals.finished.connect(lambda key=key: self._workers.pop(key, None))
        self.pool.start(worker)

    def reload(self) -> None:
        if self._busy:
            return
        message = 'Çöp Kutusu listesi ağdan okunuyor...'
        if self._notice:
            message = f'{self._notice}  {message}'
        self._execute(self.service.list_items, message=message,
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
        text = f'{len(rows)} Çöp Kutusu kaydı bulundu.'
        if self._notice:
            text = f'{self._notice}  {text}'
            self._notice = ''
        self.status_label.setText(text)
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
        for button in self._action_buttons():
            button.setEnabled(False)
        worker = FunctionWorker(action)
        worker.signals.result.connect(on_result or self._success)
        worker.signals.error.connect(self._error)
        worker.signals.finished.connect(self._finish)
        self._start_worker(worker)

    def _finish(self) -> None:
        self._busy = False
        self.activity_bar.hide()
        for button in self._action_buttons():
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

    # ------------------------------------------------ stuck "running" runs
    @staticmethod
    def _abandoned_label(item: AbandonedRun) -> str:
        days = item.age_hours / 24
        return (f'{item.period}  {item.group}  {item.run_id}  '
                f'({days:.0f} gündür değişmedi, {item.file_count} dosya)')

    def find_abandoned(self) -> None:
        if self._busy:
            return
        layout = self.layout
        self._execute(lambda: find_abandoned_runs(layout), on_result=self._abandoned_found,
                      message='Takılı kalmış çekimler aranıyor (salt okunur)…')

    def _abandoned_found(self, result: object) -> None:
        candidates = list(result or [])
        if not candidates:
            self.status_label.setText(
                'Takılı kalmış çekim bulunamadı (24 saattir değişmeyen, kilitsiz "çalışıyor" çekim yok).')
            return
        labels = [self._abandoned_label(item) for item in candidates]
        self.status_label.setText(f'{len(candidates)} takılı kalmış çekim bulundu.')
        # Dialogs run after the worker's finished() re-enabled the buttons.
        QTimer.singleShot(0, lambda: self._choose_abandoned(candidates, labels))

    def _choose_abandoned(self, candidates: list[AbandonedRun], labels: list[str]) -> None:
        if self._busy:
            return
        dialog = AbandonedRunsDialog(candidates, self)
        if dialog.exec() != QDialog.Accepted:
            return
        run_ids = dialog.selected_run_ids()
        if not run_ids:
            return
        layout = self.layout

        def close_all() -> dict:
            # Each run is re-checked under the shared guard and its writer locks.
            closed, failed = [], []
            for run_id in run_ids:
                try:
                    mark_abandoned(layout, run_id)
                    closed.append(run_id)
                except (RunMaintenanceError, ValueError, OSError) as exc:
                    failed.append((run_id, str(exc)))
            return {'closed': closed, 'failed': failed}
        self._execute(close_all, on_result=self._abandoned_closed,
                      message=f'{len(run_ids)} çekim kapatılıyor (kilitler doğrulanıyor)…')

    def _abandoned_closed(self, result: object) -> None:
        closed = list(result.get('closed', [])) if isinstance(result, dict) else []
        failed = list(result.get('failed', [])) if isinstance(result, dict) else []
        text = f'{len(closed)} çekim kapatıldı.'
        if failed:
            text += ' Kapatılamayan: ' + '; '.join(f'{rid} ({msg})' for rid, msg in failed)
        self.status_label.setText(text)
        if closed:
            self._notice = text
            self._reload_after_finish = True
            self.data_changed.emit()
