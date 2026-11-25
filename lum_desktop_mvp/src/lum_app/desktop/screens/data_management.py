from __future__ import annotations

import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from PySide6.QtCore import QDate, QThreadPool, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from lum_app.atomic import read_json
from lum_app.api.auth import Credentials, TgtProvider
from lum_app.api.client import ApiClient
from lum_app.desktop.credential_input import resolve_credentials
from lum_app.desktop.job_activity import JobActivity, finish_label
from lum_app.config import AppConfig
from lum_app.desktop.workers import FunctionWorker
from lum_app.desktop.collapsible import CollapsibleSection
from lum_app.desktop.period_selector import PeriodDateEdit
from lum_app.temporal import format_period_label
from lum_app.desktop.resume_selection import group_for_job, validate_resume_selection
from lum_app.etl.cancellation import CancellationToken
from lum_app.etl.approved_meter import ApprovedMeterPipeline
from lum_app.etl.approved_meter_hourly import (
    ApprovedMeterHourlyPipeline,
    ApprovedMeterPhaseHourlyPipeline,
)
from lum_app.etl.hourly import HourlyDetailPipeline
from lum_app.etl.monthly import MonthlySummaryPipeline
from lum_app.paths import RootLayout
from lum_app.temporal import period_from_calendar
from lum_app.storage.catalog import RunCatalog
from lum_app.storage.trash import TrashService
from lum_app.storage.trash_inventory import RunDeletionInventory, build_deletion_inventory


class DataManagementPage(QWidget):
    data_changed = Signal()

    def __init__(self, config: AppConfig, layout: RootLayout) -> None:
        super().__init__()
        self.config = config
        self.layout = layout
        # Do not cache resume candidates; in-progress manifests must be current.
        self.catalog = RunCatalog(layout)
        self.pool = QThreadPool.globalInstance()
        self._active_workers: dict[int, FunctionWorker] = {}
        self.running = False
        self._tgt_busy = False
        self._job_activity: JobActivity | None = None
        self._job_timer = QTimer(self)
        self._job_timer.setInterval(1000)
        self._job_timer.timeout.connect(self._refresh_job_activity)
        self._current_token: CancellationToken | None = None
        self._trash_busy = False
        self._trash_preview: RunDeletionInventory | None = None
        self._pending_move_confirmation = False
        self._trash_activity_stage = ''
        self._trash_started_at = 0.0
        self._trash_timer = QTimer(self)
        self._trash_timer.setInterval(1000)
        self._trash_timer.timeout.connect(self._update_trash_activity)

        title = QLabel("Veri Yönetimi")
        title.setObjectName("pageTitle")
        description = QLabel(
            "Veri çekme, güvenli devam etme ve silme işlemleri aşağıda ayrı bölümlerdedir. "
            "Ağ klasöründe uzun süren incelemeler arka planda çalışır; ilerleme durumu "
            "ilgili bölümde gösterilir. EPYS parola bilgisi ortak klasöre yazılmaz."
        )
        description.setWordWrap(True)

        now = datetime.now(ZoneInfo("Europe/Istanbul"))
        self.period_edit = PeriodDateEdit()
        self.period_edit.setDate(QDate(now.year, now.month, now.day))
        self.selected_period_label = QLabel('')
        self.selected_period_label.setStyleSheet('color: #536878; font-weight: 600;')
        self.period_edit.dateChanged.connect(self._update_period_label)
        self._update_period_label()
        self.job_combo = QComboBox()
        self.job_combo.addItem("1 — LÜM özetlerini çek", "monthly")
        self.job_combo.addItem("2 — Onaylı sayaç verilerini çek", "approved_meter")
        self.job_combo.addItem("4 — Saatlik Üretim", "hourly_production")
        self.job_combo.addItem("4 — Saatlik Tüketim", "hourly_consumption")
        if config.services.hourly_irregularity_enabled:
            self.job_combo.addItem("4 — Yalnız saatlik usulsüzlük", "hourly_irregularity")
        self.job_combo.addItem("5- Onaylı Sayaç Verileri- Saatlik", "hourly_meter")
        self.job_combo.addItem("6- Tek/Üç Zamanlı Sayaç Detay", "hourly_phase_meter")
        self.refresh_combo = QComboBox()
        self.refresh_combo.addItem("Eksik/hatalı ID'leri tamamla", "missing")
        self.refresh_combo.addItem("Tüm ID'leri yeniden çek", "full")
        self.resume_combo = QComboBox()
        self.resume_combo.setMinimumWidth(420)
        self.resume_combo.addItem("Yeni çekim oluştur (varsayılan)", None)
        self.resume_reload_button = QPushButton("Devam edilebilir çekimleri listele")
        self.delete_period_edit = PeriodDateEdit()
        self.delete_period_edit.setDate(self.period_edit.date())
        self.delete_group_combo = QComboBox()
        for title_text, group in (
            ('1 - LÜM Özet Verileri', 'monthly_summary'),
            ('2 - Onaylı Sayaç Verileri', 'approved_meter'),
            ('4 - Saatlik Üretim/Tüketim/Usulsüzlük', 'hourly_detail'),
            ('5 - Onaylı Sayaç Saatlik', 'approved_meter_hourly_other'),
            ('6 - Tek/Üç Zamanlı Sayaç Detay', 'approved_meter_phase_hourly'),
        ):
            self.delete_group_combo.addItem(title_text, group)
        self._delete_filters_customized = False
        self.delete_run_combo = QComboBox()
        self.delete_run_combo.setMinimumWidth(420)
        self.delete_run_combo.addItem('Silinecek çekimi seçin (liste henüz yüklenmedi)', None)
        self.delete_reload_button = QPushButton('Tamamlanmış çekimleri listele')
        self.trash_preview_button = QPushButton('Silme Önizlemesi')
        self.move_to_trash_button = QPushButton('Seçili Çekimi Çöp Kutusuna Taşı')
        self.trash_preview_label = QLabel('İşlem yapılmadı. Önce çekimleri listeleyin.')
        self.trash_preview_label.setWordWrap(True)
        self.trash_activity_label = QLabel('Silme işlemleri henüz başlatılmadı.')
        self.trash_activity_label.setWordWrap(True)
        self.trash_activity_bar = QProgressBar()
        self.trash_activity_bar.setRange(0, 0)
        self.trash_activity_bar.hide()
        self.username_edit = QLineEdit(os.environ.get(config.auth.username_env, ""))
        self.password_edit = QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.Password)
        self.password_edit.setPlaceholderText(
            f'Boşsa {config.auth.password_env} ortam değişkeni kullanılır.'
        )
        self.tgt_test_button = QPushButton('CAS / TGT Bağlantısını Sına')
        self.job_activity_label = QLabel('Çalışma başlatılmadı.')
        self.job_activity_label.setWordWrap(True)

        form = QFormLayout()
        period_row = QHBoxLayout()
        period_row.addWidget(self.period_edit)
        period_row.addWidget(self.selected_period_label)
        period_row.addStretch(1)
        form.addRow("Dönem tarihi (takvim):", period_row)
        form.addRow("İşlem:", self.job_combo)
        form.addRow("Sayaç / saatlik yenileme biçimi:", self.refresh_combo)
        resume_row = QHBoxLayout()
        resume_row.addWidget(self.resume_combo, 1)
        resume_row.addWidget(self.resume_reload_button)
        form.addRow("Çekime devam et:", resume_row)
        form.addRow("EPYS kullanıcı adı:", self.username_edit)
        form.addRow("EPYS parola:", self.password_edit)
        form.addRow("Kimlik doğrulama:", self.tgt_test_button)

        self.start_button = QPushButton("Veri Yenilemeyi Başlat")
        self.stop_button = QPushButton("Güvenli Durdur")
        self.stop_button.setEnabled(False)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.status_label = QLabel("Hazır")
        action = QHBoxLayout()
        action.addWidget(self.start_button)
        action.addWidget(self.stop_button)
        action.addWidget(self.progress, 1)
        action.addWidget(self.status_label)

        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("Çalışma durumu burada gösterilir.")

        self.fetch_section = CollapsibleSection('1  Yeni Veri Çekimi ve Devam Etme', expanded=True)
        self.fetch_section.content_layout.addLayout(form)
        self.fetch_section.content_layout.addLayout(action)
        self.fetch_section.content_layout.addWidget(self.job_activity_label)
        self.trash_section = CollapsibleSection('2  Silme İşlemleri ve Çöp Kutusu', expanded=False)
        trash_intro = QLabel(
            'Silinecek çekimleri önce listeleyin. Önizleme arka planda yapılır; '
            'taşıma önce yeniden güvenlik kontrolünden geçirilir. Kalıcı silme '
            'ayrı Çöp Kutusu ekranındadır.'
        )
        trash_intro.setWordWrap(True)
        trash_form = QFormLayout()
        trash_form.addRow('Silme dönemi:', self.delete_period_edit)
        trash_form.addRow('Veri grubu:', self.delete_group_combo)
        trash_row = QHBoxLayout()
        trash_row.addWidget(self.delete_run_combo, 1)
        trash_row.addWidget(self.delete_reload_button)
        trash_form.addRow('Silinecek çekim:', trash_row)
        confirm_row = QHBoxLayout()
        confirm_row.addWidget(self.trash_preview_button)
        confirm_row.addWidget(self.move_to_trash_button)
        trash_form.addRow('İşlemler:', confirm_row)
        trash_form.addRow('Silme önizlemesi:', self.trash_preview_label)
        self.trash_section.content_layout.addWidget(trash_intro)
        self.trash_section.content_layout.addLayout(trash_form)
        self.trash_section.content_layout.addWidget(self.trash_activity_label)
        self.trash_section.content_layout.addWidget(self.trash_activity_bar)

        self.log_section = CollapsibleSection('3  İşlem Günlüğü', expanded=False)
        self.log.setMinimumHeight(200)
        self.log_section.content_layout.addWidget(self.log)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll_content = QWidget()
        scroll_layout = QVBoxLayout(scroll_content)
        scroll_layout.setContentsMargins(0, 0, 6, 0)
        scroll_layout.setSpacing(10)
        scroll_layout.addWidget(self.fetch_section)
        scroll_layout.addWidget(self.trash_section)
        scroll_layout.addWidget(self.log_section)
        scroll_layout.addStretch(1)
        scroll.setWidget(scroll_content)
        layout_box = QVBoxLayout(self)
        layout_box.addWidget(title)
        layout_box.addWidget(description)
        layout_box.addWidget(scroll, 1)
        self.start_button.clicked.connect(self.start)
        self.tgt_test_button.clicked.connect(self.test_tgt)
        self.stop_button.clicked.connect(self.stop)
        self.resume_reload_button.clicked.connect(self.reload_resume_candidates)
        self.job_combo.currentIndexChanged.connect(self._clear_resume_selection)
        self.refresh_combo.currentIndexChanged.connect(self._clear_resume_selection)
        self.delete_reload_button.clicked.connect(self.list_delete_candidates)
        self.trash_preview_button.clicked.connect(
            lambda _checked=False: self.preview_selected_trash()
        )
        self.move_to_trash_button.clicked.connect(self.move_selected_to_trash)
        self.delete_run_combo.currentIndexChanged.connect(self._invalidate_trash_preview)
        self.delete_period_edit.dateChanged.connect(self._delete_filter_changed)
        self.delete_group_combo.currentIndexChanged.connect(self._delete_filter_changed)
        self.job_combo.currentIndexChanged.connect(self._sync_delete_filters)
        self.period_edit.dateChanged.connect(self._sync_delete_filters)

    def _update_period_label(self, *_args) -> None:
        value = self.period_edit.date()
        self.selected_period_label.setText(
            'Seçili ay: ' + format_period_label(f'{value.year():04d}-{value.month():02d}')
        )
        if hasattr(self, 'resume_combo'):
            self._clear_resume_selection()

    def _clear_resume_selection(self, *_args) -> None:
        # Do not scan the shared manifest directory on startup or every calendar click.
        self.resume_combo.clear()
        self.resume_combo.addItem("Yeni çekim oluştur (varsayılan)", None)

    def reload_resume_candidates(self) -> None:
        """Explicit user action: list *current* resumable manifests without a cache."""
        if self.running:
            return
        self._clear_resume_selection()
        day = self.period_edit.date()
        period = period_from_calendar(day.year(), day.month())
        job = str(self.job_combo.currentData())
        mode = str(self.refresh_combo.currentData())
        try:
            candidates = self.catalog.list_runs(
                group=group_for_job(job), period=period,
                statuses={'stopped_partial', 'stopped_empty', 'failed', 'partial', 'running'},
            )
            for run in candidates:
                try:
                    params = read_json(run.manifest_path).get('parameters', {})
                    validate_resume_selection(run, job, period, mode, params)
                except (ValueError, OSError, TypeError):
                    continue
                self.resume_combo.addItem(f'{run.label}  [{run.run_id}]', run.run_id)
            if self.resume_combo.count() == 1:
                self.log.append('Seçilen işlem ve dönem için güvenli devam adayı yok.')
        except Exception as exc:
            QMessageBox.warning(self, 'Devam Listesi', str(exc))

    def _sync_delete_filters(self, *_args) -> None:
        """Initial convenience sync; manually edited delete filters stay independent."""
        if self._delete_filters_customized:
            return
        self.delete_period_edit.blockSignals(True)
        self.delete_group_combo.blockSignals(True)
        try:
            self.delete_period_edit.setDate(self.period_edit.date())
            desired = group_for_job(str(self.job_combo.currentData()))
            index = self.delete_group_combo.findData(desired)
            if index >= 0:
                self.delete_group_combo.setCurrentIndex(index)
        finally:
            self.delete_period_edit.blockSignals(False)
            self.delete_group_combo.blockSignals(False)
        self._clear_delete_candidates()

    def _delete_filter_changed(self, *_args) -> None:
        self._delete_filters_customized = True
        self._clear_delete_candidates()

    def _invalidate_trash_preview(self, *_args) -> None:
        self._trash_preview = None
        if not self._trash_busy:
            self.trash_preview_label.setText('Seçilen çekim için önizleme henüz yapılmadı.')

    def _clear_delete_candidates(self, *_args) -> None:
        self._trash_preview = None
        self.delete_run_combo.clear()
        self.delete_run_combo.addItem('Önce çekimleri listeleyin', None)
        self.trash_preview_label.setText('İşlem yapılmadı. Çekimleri listeleyin.')

    def _begin_trash_work(self, action, on_result, *, message: str,
                          with_progress: bool = False) -> None:
        if self.running or self._trash_busy:
            return
        self._trash_busy = True
        self._trash_started_at = time.monotonic()
        self._trash_activity_stage = message
        self._update_trash_activity()
        self._trash_timer.start()
        self.trash_activity_bar.setRange(0, 0)
        self.trash_activity_bar.show()
        for control in (
            self.delete_reload_button, self.trash_preview_button,
            self.move_to_trash_button, self.delete_run_combo,
            self.delete_period_edit, self.delete_group_combo,
        ):
            control.setEnabled(False)
        self.start_button.setEnabled(False)
        worker = FunctionWorker(action, with_progress=with_progress)
        if with_progress:
            worker.signals.progress.connect(self._on_trash_progress)
        worker.signals.result.connect(on_result)
        worker.signals.error.connect(self._trash_error)
        worker.signals.finished.connect(self._trash_finished)
        self._start_worker(worker)

    def _update_trash_activity(self) -> None:
        seconds = max(0, int(time.monotonic() - self._trash_started_at))
        self.trash_activity_label.setText(f'{self._trash_activity_stage}  ({seconds} sn)')

    def _on_trash_progress(self, done: int, _total: int, stage: str) -> None:
        key = stage.partition(':')[0]
        labels = {
            'lock': 'Ortak ağ kilidi bekleniyor',
            'files': 'Veri dosyaları kontrol ediliyor',
            'references': 'Diğer çekimlerin manifestleri denetleniyor',
            'recheck': 'Kilit altında ikinci güvenlik kontrolü',
            'recheck_files': 'Kilit altında dosyalar yeniden inceleniyor',
            'recheck_references': 'Ortak dosya bağlantıları yeniden denetleniyor',
            'moving': 'Veri ve manifest Çöp Kutusuna taşınıyor',
            'complete': 'Çöp Kutusuna taşıma tamamlandı',
        }
        self._trash_activity_stage = labels.get(key, stage)
        if key.endswith('files'):
            self._trash_activity_stage += f' ({done:,} dosya)'
        elif key.endswith('references'):
            self._trash_activity_stage += f' ({done:,} manifest)'
        self._update_trash_activity()

    def list_delete_candidates(self) -> None:
        """Read the shared manifest catalog in a worker, never on the UI thread."""
        if self.running or self._trash_busy:
            return
        self._clear_delete_candidates()
        date = self.delete_period_edit.date()
        period = period_from_calendar(date.year(), date.month())
        group = str(self.delete_group_combo.currentData())
        catalog = self.catalog
        statuses = {'success', 'partial', 'failed', 'stopped_partial', 'stopped_empty'}
        self._begin_trash_work(
            lambda: catalog.list_runs(group=group, period=period, statuses=statuses),
            self._delete_candidates_loaded,
            message='Çekimler ağ klasöründen listeleniyor',
        )

    def _delete_candidates_loaded(self, runs: object) -> None:
        self.delete_run_combo.clear()
        self.delete_run_combo.addItem('Silinecek çekimi seçin', None)
        for run in runs:
            self.delete_run_combo.addItem(f'{run.label}  [{run.run_id}]', run.run_id)
        self._trash_activity_stage = f'{len(runs)} çekim listelendi'
        self._update_trash_activity()

    def preview_selected_trash(self, *, confirm_move_after: bool = False) -> None:
        run_id = self.delete_run_combo.currentData()
        if not run_id or self.running or self._trash_busy:
            return
        self._trash_preview = None
        self._pending_move_confirmation = False
        self.trash_preview_label.setText('Önizleme hazırlanıyor: dosyalar ve bağımlılıklar inceleniyor...')
        selected_id = str(run_id)
        layout = self.layout

        def work(emit):
            return build_deletion_inventory(
                layout, selected_id,
                progress=lambda stage, count: emit(count, 0, stage),
            )

        self._begin_trash_work(
            work,
            lambda info: self._trash_preview_ready(info, confirm_move_after),
            message='Silme önizlemesi hazırlanıyor', with_progress=True,
        )

    def _trash_preview_ready(self, info: RunDeletionInventory, confirm_move: bool) -> None:
        if str(self.delete_run_combo.currentData()) != info.run_id:
            return  # Ignore an obsolete result; selection never changes during a scan.
        self._trash_preview = info
        shared = ', '.join(info.shared_references) if info.shared_references else 'Yok'
        dependents = ', '.join(info.dependent_run_ids) if info.dependent_run_ids else 'Yok'
        self.trash_preview_label.setText(
            f'{info.run_id} | {info.group} | {info.period} | '
            f'{info.file_count:,} dosya | {info.total_bytes:,} bayt | '
            f'Ortak dosya kullanan: {shared} | Bağımlı çekimler: {dependents}'
        )
        self._trash_activity_stage = 'Silme önizlemesi tamamlandı'
        self._update_trash_activity()
        self._pending_move_confirmation = confirm_move

    def move_selected_to_trash(self) -> None:
        if self.running or self._trash_busy:
            return
        run_id = self.delete_run_combo.currentData()
        if not run_id:
            return
        # Do not repeat a synchronous preview. The service always verifies
        # ownership and references *again under the shared mutation guard*.
        preview = self._trash_preview
        if preview is None or preview.run_id != str(run_id):
            self.preview_selected_trash(confirm_move_after=True)
            return
        if preview.shared_references:
            QMessageBox.warning(self, 'Silme Engellendi',
                                'Ortak fiziksel veri kullanan başka çekimler bulundu.')
            return
        if QMessageBox.question(
            self, 'Çöp Kutusuna Taşı',
            f'{preview.run_id} çekimi ve {preview.total_bytes:,} bayt özel verisi '
            'Çöp Kutusuna taşınsın mı? Daha sonra geri yükleyebilirsiniz.',
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        self.trash_preview_label.setText('Çöp Kutusuna taşıma işlemi çalışıyor...')
        selected_id = preview.run_id
        layout = self.layout
        self._begin_trash_work(
            lambda emit: TrashService(layout).move_to_trash(
                selected_id, progress=lambda stage, count: emit(count, 0, stage),
            ),
            self._trash_moved,
            message='Çöp Kutusuna taşıma için kilit bekleniyor', with_progress=True,
        )

    def _trash_moved(self, info: object) -> None:
        self._clear_delete_candidates()
        self.trash_preview_label.setText('Çekim Çöp Kutusuna taşındı.')
        self._trash_activity_stage = 'Çöp Kutusuna taşıma tamamlandı'
        self._update_trash_activity()
        self.log.append('Çöp Kutusuna taşıma tamamlandı.')
        self.data_changed.emit()

    def _trash_error(self, message: str) -> None:
        self._pending_move_confirmation = False
        self._trash_preview = None
        self._trash_timer.stop()
        last = message.strip().splitlines()[-1] if message.strip() else 'Bilinmeyen hata'
        self.trash_preview_label.setText('İşlem başarısız: ' + last)
        self.trash_activity_label.setText('Ağ dosya işlemi başarısız. Ayrıntılar işlem günlüğünde.')
        self.log.append(message)
        QMessageBox.critical(self, 'Çöp Kutusu işlemi başarısız', last)

    def _trash_finished(self) -> None:
        self._trash_busy = False
        self._trash_timer.stop()
        self.trash_activity_bar.hide()
        for control in (
            self.delete_reload_button, self.trash_preview_button,
            self.move_to_trash_button, self.delete_run_combo,
            self.delete_period_edit, self.delete_group_combo,
        ):
            control.setEnabled(True)
        self.start_button.setEnabled(not self.running)
        if self._pending_move_confirmation:
            self._pending_move_confirmation = False
            if self.isVisible():
                QTimer.singleShot(0, self.move_selected_to_trash)
            else:
                self.trash_activity_label.setText(
                    'Önizleme tamamlandı. Ekrana dönerek taşımayı onaylayabilirsiniz.'
                )

    def _credentials(self) -> Credentials:
        return resolve_credentials(
            self.config.auth,
            self.username_edit.text(),
            self.password_edit.text(),
        )

    def _refresh_job_activity(self) -> None:
        if self.running and self._job_activity is not None:
            self.job_activity_label.setText(
                self._job_activity.describe(at=time.monotonic())
            )

    def test_tgt(self) -> None:
        """Preflight CAS in the thread pool; never emit/log the secret ticket."""
        if self.running or self._trash_busy or self._tgt_busy:
            return
        credentials = self._credentials()
        try:
            credentials.validate()
        except Exception as exc:
            QMessageBox.warning(self, 'Kimlik Bilgisi', str(exc))
            return
        self._tgt_busy = True
        self.tgt_test_button.setEnabled(False)
        self.start_button.setEnabled(False)
        self.job_activity_label.setText('CAS kimlik doğrulaması deneniyor (en çok 60 sn).')
        self.log.append('CAS/TGT bağlantı testi başladı; token ve parola günlüklenmez.')

        def verify_ticket() -> bool:
            TgtProvider(self.config.auth, self.config.http, credentials).get()
            return True

        worker = FunctionWorker(verify_ticket)
        worker.signals.result.connect(self._tgt_test_ok)
        worker.signals.error.connect(self._tgt_test_error)
        worker.signals.finished.connect(self._tgt_test_finished)
        self._start_worker(worker)

    def _tgt_test_ok(self, _result: object) -> None:
        self.job_activity_label.setText('CAS/TGT bağlantı testi başarılı. EPYS veri çekimini başlatabilirsiniz.')
        self.log.append('CAS/TGT testi başarılı. Token bellekte tutuldu; ekranda gösterilmiyor.')

    def _tgt_test_error(self, traceback_text: str) -> None:
        message = traceback_text.strip().splitlines()[-1] if traceback_text.strip() else 'Bilinmeyen CAS hatası'
        self.job_activity_label.setText(f'CAS/TGT testi başarısız: {message}')
        self.log.append(f'CAS/TGT testi başarısız: {message}')

    def _tgt_test_finished(self) -> None:
        self._tgt_busy = False
        self.tgt_test_button.setEnabled(True)
        self.start_button.setEnabled(not self.running and not self._trash_busy)

    def stop(self) -> None:
        """Request a cooperative stop; workers/draining writes remain alive."""
        token = self._current_token
        if not self.running or token is None or token.requested:
            return
        token.request()
        self.stop_button.setEnabled(False)
        self.status_label.setText('Durdurma isteniyor')
        if self._job_activity is not None:
            self._job_activity.note('Güvenli durdurma: devam eden ağ çağrıları bekleniyor',
                                    at=time.monotonic())
            self._refresh_job_activity()
        self.log.append(
            'Durdurma istendi. Devam eden servis istekleri tamamlanıp '
            'Parquet yazma kuyruğu boşalınca çekim kaydı kapatılacak.'
        )

    def _start_worker(self, worker: FunctionWorker) -> None:
        key = id(worker)
        worker.setAutoDelete(False)
        self._active_workers[key] = worker
        worker.signals.finished.connect(
            lambda worker_key=key: self._active_workers.pop(worker_key, None)
        )
        self.pool.start(worker)

    def start(self) -> None:
        if self.running or self._trash_busy or self._tgt_busy:
            return
        try:
            selected_date = self.period_edit.date()
            period = period_from_calendar(selected_date.year(), selected_date.month())
        except Exception as exc:
            QMessageBox.warning(self, "Geçersiz Dönem", str(exc))
            return
        credentials = self._credentials()
        try:
            credentials.validate()
        except Exception as exc:
            QMessageBox.warning(self, "Kimlik Bilgisi", str(exc))
            return
        job = str(self.job_combo.currentData())
        refresh_mode = str(self.refresh_combo.currentData())
        resume_run_id = self.resume_combo.currentData()
        # Shared manifest validation may trigger slow SMB access: never run
        # it on the Qt event loop. The worker must validate before any ETL.
        token = CancellationToken()
        self._current_token = token

        def work(progress_callback):
            if resume_run_id:
                progress_callback(0, 0, 'Devam edilecek Run ID manifesti kontrol ediliyor.')
                run = self.catalog.get(str(resume_run_id))
                parameters = read_json(run.manifest_path).get('parameters', {})
                validate_resume_selection(run, job, period, refresh_mode, parameters)
            provider = TgtProvider(self.config.auth, self.config.http, credentials)
            client = ApiClient(self.config.http, provider)
            # Keep older ApiClient constructors and test doubles compatible.
            if client is not None:
                client._cancellation = token
            if job == "monthly":
                pipeline = MonthlySummaryPipeline(self.config, self.layout, client)
                return pipeline.run(period, resume_run_id=resume_run_id,
                                    progress=progress_callback, cancellation=token)
            if job == "approved_meter":
                pipeline = ApprovedMeterPipeline(self.config, self.layout, client)
                return pipeline.run(
                    period,
                    resume_run_id=resume_run_id,
                    progress=progress_callback, cancellation=token,
                )
            if job == "hourly_meter":
                return ApprovedMeterHourlyPipeline(self.config, self.layout, client).run(
                    period, refresh_mode=refresh_mode, progress=progress_callback,
                    resume_run_id=resume_run_id, cancellation=token,
                )
            if job == "hourly_phase_meter":
                return ApprovedMeterPhaseHourlyPipeline(self.config, self.layout, client).run(
                    period, refresh_mode=refresh_mode, progress=progress_callback,
                    resume_run_id=resume_run_id, cancellation=token,
                )
            datasets = {
                "hourly_production": ("production",),
                "hourly_consumption": ("consumption",),
                "hourly_irregularity": ("irregularity",),
            }[job]
            pipeline = HourlyDetailPipeline(self.config, self.layout, client)
            return pipeline.run(
                period,
                datasets=datasets,
                refresh_mode=refresh_mode,
                progress=progress_callback,
                resume_run_id=resume_run_id, cancellation=token,
            )

        worker = FunctionWorker(work, with_progress=True)
        worker.signals.progress.connect(self._on_progress)
        worker.signals.result.connect(self._on_success)
        worker.signals.error.connect(self._on_error)
        worker.signals.finished.connect(self._on_finished)
        self.running = True
        self._job_activity = JobActivity.started(
            at=time.monotonic(), stage='Kimlik doğrulama / ağ işlemi başlatılıyor'
        )
        self.progress.setRange(0, 0)
        self._refresh_job_activity()
        self._job_timer.start()
        self.start_button.setEnabled(False)
        self.tgt_test_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.resume_combo.setEnabled(False)
        self.resume_reload_button.setEnabled(False)
        self.password_edit.setEnabled(False)
        self.status_label.setText("Çalışıyor")
        self.log.append(f"{period} dönemi için işlem başlatıldı.")
        if resume_run_id:
            self.log.append(f'Var olan çekime, aynı Run ID ile devam: {resume_run_id}')
        if job == "approved_meter":
            if refresh_mode == "full":
                self.log.append(
                    "Tam yenileme: yeni çekim oluşturuluyor; tüm sayaç ID'leri yeniden istenecek."
                )
            if resume_run_id:
                self.log.append(
                    f"Yarım kalan çekime devam ediliyor: run_id={resume_run_id}. "
                    "Tamamlanmış request'ler yeniden gönderilmeyecek."
                )
            self.log.append(
                "Onaylı sayaç paralelliği: "
                f"{self.config.etl.approved_meter_max_workers} worker."
            )
        elif job.startswith("hourly_"):
            self.log.append(
                f"Saatlik detay paralelliği: {self.config.etl.hourly_max_workers} worker."
            )
        else:
            self.log.append(f"LÜM özet paralelliği: {self.config.etl.max_workers} worker.")
        self._start_worker(worker)

    def _on_progress(self, done: int, total: int, message: str) -> None:
        if self._job_activity is not None:
            self._job_activity.note(message, at=time.monotonic())
            self._refresh_job_activity()
        if total > 0:
            self.progress.setRange(0, total)
            self.progress.setValue(done)
        else:
            self.progress.setRange(0, 0)
        if self._current_token is None or not self._current_token.requested:
            self.status_label.setText(f"{done:,}/{total:,}" if total else "Hazırlanıyor")
        self.log.append(message)

    def _on_success(self, manifest: object) -> None:
        status = manifest.get('status') if isinstance(manifest, dict) else None
        if isinstance(manifest, dict):
            self.log.append(
                f"Çekim sonuçlandı — durum: {status}, "
                f"hata: {manifest.get('error_count', 0)}, run_id: {manifest.get('run_id')}"
            )
        else:
            self.log.append('İşlem tamamlandı.')
        self.status_label.setText(finish_label(status))
        self.job_activity_label.setText(f'Çekim sonuçlandı. Durum: {status}.')
        self._finish_job()
        self.data_changed.emit()

    def _on_error(self, traceback_text: str) -> None:
        self.log.append(traceback_text)
        last_line = (
            traceback_text.strip().splitlines()[-1] if traceback_text.strip() else "Bilinmeyen hata"
        )
        self.status_label.setText("Hata")
        self.job_activity_label.setText('İşlem hata ile sonuçlandı. Ayrıntılar İşlem Günlüğü bölümünde.')
        self._finish_job()
        QMessageBox.critical(self, "Veri Yenileme Başarısız", last_line)

    def _on_finished(self) -> None:
        self._finish_job()

    def _finish_job(self) -> None:
        if not self.running:
            return
        self._job_timer.stop()
        self._job_activity = None
        self.running = False
        self._current_token = None
        self.start_button.setEnabled(not self._tgt_busy)
        self.tgt_test_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        self.resume_combo.setEnabled(True)
        self.resume_reload_button.setEnabled(True)
        self._clear_resume_selection()
        self.password_edit.clear()
        self.password_edit.setEnabled(True)
