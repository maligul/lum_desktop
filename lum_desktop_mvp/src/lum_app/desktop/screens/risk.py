"""8  Risk Analizi (v0.1.49, spec §7).

Pick a period range and kinds, adjust weights, run. The run builds the
meter-month features period by period (İptal: stop now; Güvenli durdur: finish
the current period and keep the result as 'kısmi'), runs the checks, scores the
facilities and fills the tabs. Results stay in the local cache and can be
reopened; Excel export writes the requested sheets.
"""
from __future__ import annotations

import threading
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt, QThreadPool, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from lum_app.analysis.workspace.fields import periods_with_data
from lum_app.config import AppConfig
from lum_app.desktop.workers import FunctionWorker
from lum_app.desktop.workspace_chart import ChartView
from lum_app.paths import RootLayout
from lum_app.risk.report import (
    CHECK_TITLES,
    COMPARISON_LABELS,
    HEADERS,
    KIND_LABELS,
    _format,
    write_excel,
)
from lum_app.risk.run import RiskContext, RiskRun, list_runs, load_table, rescore, run_risk
from lum_app.storage.catalog import RunCatalog
from lum_app.storage.column_dictionary import ColumnDictionaryStore
from lum_app.storage.common_fields import CommonFieldStore
from lum_app.storage.query import QueryCancel, QueryEngine

SHOW_LIMIT = 2000
SCOPE_CHOICES = (('Tümü', 'all'), ("Yalnız arazi (tesisat no'lu)", 'land'), ('Yalnız çatı (40Z)', 'roof'))
KIND_CHOICES = (('İkisi', ('production', 'consumption')), ('Üretim', ('production',)),
                ('Tüketim', ('consumption',)))


class _NoWheelDoubleSpin(QDoubleSpinBox):
    def wheelEvent(self, event) -> None:  # noqa: N802 (Qt override)
        event.ignore()


class _NoWheelSpin(QSpinBox):
    def wheelEvent(self, event) -> None:  # noqa: N802
        event.ignore()


PCT = 'pct'          # fraction stored, shown as %
# choice fields: name → ((stored value, label), …)
CHOICES = {'k10_roof_reference': (('land', 'Arazi profili (çatı ↔ arazi)'), ('roof', 'Çatı profili (çatı ↔ çatı)'))}


class ThresholdDialog(QDialog):
    # (name, label, kind); kind None → section title. v0.1.53: K2/K4/K9/K10/K5/K6 thresholds (user 23.12).
    FIELDS = (('', 'Genel', None),
              ('min_hours', 'En az saat (ay)', int), ('min_peers', 'En az akran', int),
              ('min_group_meters', 'Grup için en az sayaç', int),
              ('', 'K2 akran / K4 grup içi sapma', None),
              ('peer_z', 'Akran z eşiği', float),
              ('k2_min_deviation', 'Akran sapması en az (%, 0 = yalnız z)', PCT),
              ('group_z', 'Grup içi z eşiği', float),
              ('k4_min_deviation', 'Grup içi sapma en az (%, 0 = yalnız z)', PCT),
              ('', 'K3 sıçrama · K1 gece · K8 sıfır · K7 kurum', None),
              ('jump_up_ratio', 'Sıçrama (artış oranı)', float),
              ('jump_down_ratio', 'Düşüş oranı', float), ('jump_floor_kwh', 'Sıçrama tabanı (kWh)', float),
              ('night_min_hours', 'Gece veriş saati eşiği', int),
              ('night_min_share', 'Gece üretim payı eşiği', float),
              ('zero_ratio_min', 'Sıfır saat oranı alt eşiği', float),
              ('count_jump_min', 'Kurum sayı değişimi (adet)', int),
              ('count_jump_ratio', 'Kurum sayı değişimi (oran)', float),
              ('', 'K9 güç sınırı', None),
              ('power_over_tolerance', 'Güç aşımı payı (%)', PCT),
              ('k9_over_hours', 'Güç üstü en az saat', int),
              ('k9_cap_hours', 'Tavan en az saat (yalnız üretim)', int),
              ('', 'K10 güneş baz profili', None),
              ('k10_min_deviation', 'kW başına üretimde sapma en az (%, iki yön)', PCT),
              ('k10_min_correlation', 'Saatlik biçim benzerliği alt sınırı (0–1)', float),
              ('k10_roof_reference', 'Çatı santrallerinin referansı', 'choice'),
              ('k10_min_reference', 'Bölge profili için en az santral', int),
              ('', 'K5 usulsüzlük benzerliği · K6 Isolation Forest', None),
              ('k5_similarity_min', 'K5 benzerlik eşiği (0–1)', float),
              ('k5_min_signatures', 'K5 en az usulsüz örnek', int),
              ('if_contamination', 'K6 aykırı payı (%)', PCT),
              ('if_min_rows', 'K6 model için en az satır', int))

    def __init__(self, settings, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle('Risk analizi ayarları (bu çalıştırma)')
        self.inputs = {}
        holder = QWidget()
        form = QFormLayout(holder)
        for name, label, kind in self.FIELDS:
            if kind is None:
                form.addRow(QLabel(f'<b>{label}</b>'))
                continue
            if kind == 'choice':
                box = QComboBox()
                for value, text in CHOICES[name]:
                    box.addItem(text, value)
                box.setCurrentIndex(max(0, box.findData(getattr(settings, name))))
                self.inputs[name] = (box, kind)
                form.addRow(label, box)
                continue
            box = _NoWheelSpin() if kind is int else _NoWheelDoubleSpin()
            if kind is int:
                box.setRange(1, 1_000_000)
                box.setValue(int(getattr(settings, name)))
            elif kind == PCT:
                box.setDecimals(1)
                box.setRange(0.0, 1000.0)
                box.setSuffix(' %')
                box.setValue(float(getattr(settings, name)) * 100)
            else:
                box.setDecimals(3)
                box.setRange(0.001, 1_000_000)
                box.setValue(float(getattr(settings, name)))
            self.inputs[name] = (box, kind)
            form.addRow(label, box)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(holder)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(scroll, 1)
        layout.addWidget(buttons)
        self.resize(520, 640)

    def values(self) -> dict:
        values = {}
        for name, (box, kind) in self.inputs.items():
            if kind == 'choice':
                values[name] = box.currentData()
            else:
                values[name] = box.value() / 100 if kind == PCT else kind(box.value())
        return values


class RiskPage(QWidget):
    TITLE = 'Risk Analizi'
    RISK_COLUMNS = ('risk', 'level', 'kind', 'facility_class', 'meter', 'vkn', 'group_no', 'distribution_region',
                    'reading_company_name', 'source_type', 'city', 'triggered_checks', 'anomaly_months', 'anomaly_periods', 'reasons')
    RISK_HEADERS = ('Risk', 'Seviye', 'Tür', 'Sınıf', 'Tesis', 'VKN', 'Grup No', 'Dağıtım Bölgesi (ED)',
                    'Okuyan Kurum', 'Kaynak', 'Şehir', 'Tetiklenen', 'Anomalili Ay', 'Anomalili Dönemler', 'Nedenler')

    def __init__(self, config: AppConfig, layout: RootLayout) -> None:
        super().__init__()
        self.config = config
        self.layout_root = layout
        self.catalog = RunCatalog(layout, cache_ttl=10.0)
        self.pool = QThreadPool()
        self.pool.setMaxThreadCount(2)
        self._workers: dict[int, FunctionWorker] = {}
        self._jobs = 0
        self._cancel: QueryCancel | None = None
        self._stop = threading.Event()
        self.ready = False
        self.settings = replace(config.risk, weights=dict(config.risk.weights))
        self.kinds: tuple[str, ...] = ('production', 'consumption')
        self.current: RiskRun | None = None
        self.risk_rows: list[dict] = []
        self.features: list[dict] = []
        self.findings: list[dict] = []
        self._periods: list[str] = []
        self._build()
        QTimer.singleShot(0, self, self.reload)

    # ------------------------------------------------------------------ UI
    def _build(self) -> None:
        self.start_box, self.end_box = QComboBox(), QComboBox()
        self.kind_box = QComboBox()
        for label, kinds in KIND_CHOICES:
            self.kind_box.addItem(label, kinds)
        self.kind_box.currentIndexChanged.connect(lambda _i: setattr(self, 'kinds',
                                                                     self.kind_box.currentData()))
        self.source_box = QComboBox()
        self.source_box.addItem('LÜM saatlik (Ekran 4)', 'lum')
        self.source_box.addItem('Onaylı sayaç saatlik (Ekran 5)', 'approved')
        self.source_box.setToolTip('Onaylı sayaçta üretim = kayıplı veriş, tüketim = kayıplı çekiş (MWh → kWh); '
                                   'güç, VKN, grup, kurum ve kaynak türü LÜM\'den (Ekran 1) aynı EIC ile alınır. '
                                   'Yalnız 40Z\'li sayaçlar.')
        self.source_box.currentIndexChanged.connect(lambda _i: self._source_changed())
        self.scope_box = QComboBox()
        for label, key in SCOPE_CHOICES:
            self.scope_box.addItem(label, key)
        self.scope_box.setToolTip('Üretim tesisleri: arazi (tesisat no) ve çatı (40Z) profilleri farklıdır; '
                                  'akran karşılaştırması sınıfları hiç karıştırmaz.')
        self.settings_button = QPushButton('Ayarlar…')
        self.settings_button.clicked.connect(self._ask_settings)
        self.run_button = QPushButton('Çalıştır')
        self.run_button.clicked.connect(self.run)
        self.cancel_button = QPushButton('İptal')
        self.cancel_button.clicked.connect(self.cancel)
        self.stop_button = QPushButton('Güvenli durdur')
        self.stop_button.setToolTip('Çalışan dönemi bitirip durur; biten dönemler korunur (kısmi sonuç).')
        self.stop_button.clicked.connect(self.safe_stop)
        self.rescore_button = QPushButton('Ağırlıklarla yeniden skorla')
        self.rescore_button.setToolTip('Gösterilen sonucu yeni ağırlık ve seviyelerle yeniden skorlar; '
                                       'veri yeniden okunmaz, bulgular değişmez (eşik değişikliği için '
                                       'yeniden çalıştırın).')
        self.rescore_button.clicked.connect(self.rescore)
        self.excel_button = QPushButton("Excel'e aktar…")
        self.excel_button.clicked.connect(self._ask_excel)
        self.previous_button = QToolButton()
        self.previous_button.setText('Önceki sonuçlar ▾')
        self.previous_button.setPopupMode(QToolButton.InstantPopup)
        self.previous_menu = QMenu(self)
        self.previous_menu.aboutToShow.connect(self._fill_previous)
        self.previous_button.setMenu(self.previous_menu)
        top = QHBoxLayout()
        for widget in (QLabel('Dönem:'), self.start_box, QLabel('–'), self.end_box, QLabel('Tür:'),
                       self.kind_box, QLabel('Kaynak:'), self.source_box,
                       QLabel('Üretim kapsamı:'), self.scope_box):
            top.addWidget(widget)
        top.addStretch(1)
        for widget in (self.settings_button, self.run_button, self.stop_button, self.cancel_button,
                       self.rescore_button, self.excel_button, self.previous_button):
            top.addWidget(widget)

        self.checks_table = QTableWidget(len(CHECK_TITLES), 2)
        self.checks_table.setHorizontalHeaderLabels(['Kontrol', 'Ağırlık'])
        self.checks_table.verticalHeader().setVisible(False)
        self._weights: dict[str, QDoubleSpinBox] = {}
        for row, (key, title) in enumerate(CHECK_TITLES.items()):
            self.checks_table.setItem(row, 0, QTableWidgetItem(f'{key} {title}'))
            spin = _NoWheelDoubleSpin()
            spin.setRange(0, 100)
            spin.setDecimals(1)
            spin.setValue(float(self.settings.weights.get(key, 0)))
            spin.setFocusPolicy(Qt.StrongFocus)
            if key == 'K7':
                spin.setEnabled(False)
                spin.setToolTip('Kurum bulgusu; tesis skoruna girmez.')
            self._weights[key] = spin
            self.checks_table.setCellWidget(row, 1, spin)
        self.checks_table.resizeColumnsToContents()
        self.checks_table.setMaximumWidth(300)

        self.progress = QProgressBar()
        self.progress.setTextVisible(True)
        self.status_label = QLabel('Dönem aralığı ve tür seçip Çalıştır’a basın.')
        self.filter_box = QLineEdit()
        self.filter_box.setPlaceholderText('Listede ara (tesis, VKN, kurum, kontrol…)')
        self.filter_box.textChanged.connect(lambda _t: self._show_risk())
        self.risk_table = self._table(self.RISK_HEADERS)
        self.risk_table.itemSelectionChanged.connect(self._selection_changed)
        self.groups_table = self._table(())
        self.companies_table = self._table(())
        self.findings_table = self._table(())
        self.comparison_label = QLabel('')
        self.comparison_label.setWordWrap(True)
        self.comparison_label.setTextFormat(Qt.RichText)
        self.comparison_table = self._table(())
        comparison_page = QWidget()
        comparison_layout = QVBoxLayout(comparison_page)
        comparison_layout.setContentsMargins(0, 0, 0, 0)
        comparison_layout.addWidget(self.comparison_label)
        comparison_layout.addWidget(self.comparison_table, 1)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.chart = ChartView()
        detail_box = QSplitter()
        detail_box.addWidget(self.detail)
        detail_box.addWidget(self.chart)
        risk_page = QWidget()
        risk_layout = QVBoxLayout(risk_page)
        risk_layout.setContentsMargins(0, 0, 0, 0)
        # v0.1.53 (user 23.12): instant filter by deviation from the reference, no re-run
        self.deviation_check = QComboBox()
        self.deviation_check.addItems(['Tümü', 'K2', 'K4', 'K9', 'K10'])
        self.deviation_min = _NoWheelDoubleSpin()
        self.deviation_min.setDecimals(1)
        self.deviation_min.setRange(0.0, 10000.0)
        self.deviation_min.setSuffix(' %')
        self.deviation_check.currentTextChanged.connect(lambda _t: self._apply_deviation_filter())
        self.deviation_min.valueChanged.connect(lambda _v: self._apply_deviation_filter())
        filter_row = QHBoxLayout()
        filter_row.addWidget(self.filter_box, 1)
        filter_row.addWidget(QLabel('Kontrol:'))
        filter_row.addWidget(self.deviation_check)
        filter_row.addWidget(QLabel('En az sapma:'))
        filter_row.addWidget(self.deviation_min)
        risk_layout.addLayout(filter_row)
        split = QSplitter(Qt.Vertical)
        split.addWidget(self.risk_table)
        split.addWidget(detail_box)
        split.setSizes([420, 220])
        risk_layout.addWidget(split, 1)
        self.tabs = QTabWidget()
        self.tabs.addTab(risk_page, 'Tesis risk listesi')
        self.tabs.addTab(self.groups_table, 'VKN-Grup özeti')
        self.tabs.addTab(self.companies_table, 'Kurum bulguları')
        self.tabs.addTab(self.findings_table, 'Bulgular')
        self.tabs.addTab(comparison_page, 'Usulsüzlük karşılaştırması')
        self.baseline_table = self._table(())
        self.tabs.addTab(self.baseline_table, 'Güneş baz profili (kurum)')

        body = QSplitter()
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.addWidget(QLabel('<b>Kontroller</b> (ağırlık 0 = skora girmez)'))
        left_layout.addWidget(self.checks_table, 1)
        body.addWidget(left)
        body.addWidget(self.tabs)
        body.setSizes([300, 1100])
        outer = QVBoxLayout(self)
        outer.addLayout(top)
        outer.addWidget(self.progress)
        outer.addWidget(body, 1)
        outer.addWidget(self.status_label)
        self._update_buttons()

    def _table(self, headers) -> QTableWidget:
        table = QTableWidget()
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setSortingEnabled(True)
        if headers:
            table.setColumnCount(len(headers))
            table.setHorizontalHeaderLabels(list(headers))
        return table

    # ------------------------------------------------------------------ workers
    @property
    def busy(self) -> bool:
        return self._jobs > 0

    def _start(self, function, on_result, on_error=None) -> None:
        worker = FunctionWorker(function)
        key = id(worker)
        worker.setAutoDelete(False)
        self._workers[key] = worker
        self._jobs += 1

        def finished():
            self._workers.pop(key, None)
            self._jobs -= 1
            if isValid(self):
                self._update_buttons()

        worker.signals.result.connect(lambda value: isValid(self) and on_result(value))
        worker.signals.error.connect(lambda text: isValid(self) and (on_error or self._failed)(text))
        worker.signals.finished.connect(finished)
        self._update_buttons()
        self.pool.start(worker)

    def _failed(self, text: str) -> None:
        line = text.strip().splitlines()[-1] if text.strip() else 'Bilinmeyen hata'
        self.status_label.setText(f'Hata: {line.split(": ", 1)[-1]}')

    def _engine(self) -> QueryEngine:
        return QueryEngine(threads=self.config.desktop.query_threads,
                           schema_cache_dir=self.config.local_cache / 'query_schemas')

    def _update_buttons(self) -> None:
        running = self._jobs > 0
        self.run_button.setEnabled(self.ready and not running)
        self.cancel_button.setEnabled(running)
        self.stop_button.setEnabled(running and self._cancel is not None)
        self.excel_button.setEnabled(not running and self.current is not None and bool(self.risk_rows))
        self.rescore_button.setEnabled(not running and self.current is not None and bool(self.risk_rows))

    # ------------------------------------------------------------------ loading
    def reload(self) -> None:
        catalog = self.catalog
        self._start(lambda: periods_with_data(catalog), self._loaded)

    def _loaded(self, periods) -> None:
        self._periods = list(periods)
        for box in (self.start_box, self.end_box):
            box.clear()
            box.addItems(self._periods)
        if self._periods:
            self.end_box.setCurrentIndex(0)
            self.start_box.setCurrentIndex(min(5, len(self._periods) - 1))
        self.ready = True
        self._update_buttons()

    def periods(self) -> list[str]:
        return list(self._periods)

    def set_range(self, start: str, end: str) -> None:
        self.start_box.setCurrentText(start)
        self.end_box.setCurrentText(end)

    def set_kinds(self, kinds) -> None:
        for index in range(self.kind_box.count()):
            if tuple(self.kind_box.itemData(index)) == tuple(kinds):
                self.kind_box.setCurrentIndex(index)
        self.kinds = tuple(kinds)

    def set_source(self, source: str) -> None:
        self.source_box.setCurrentIndex(self.source_box.findData(source))
        self._source_changed()

    def _source_changed(self) -> None:
        approved = self.source_box.currentData() == 'approved'
        if approved:
            self.set_scope('roof')
        self.scope_box.setEnabled(not approved)

    def set_scope(self, scope: str) -> None:
        self.scope_box.setCurrentIndex(self.scope_box.findData(scope))

    def weight_spin(self, check: str) -> QDoubleSpinBox:
        return self._weights[check]

    def run_settings(self):
        weights = {k: float(spin.value()) for k, spin in self._weights.items()}
        return replace(self.settings, weights=weights)

    def _selected_periods(self) -> tuple[str, ...]:
        start, end = self.start_box.currentText(), self.end_box.currentText()
        low, high = min(start, end), max(start, end)
        return tuple(p for p in sorted(self._periods) if low <= p <= high)

    # ------------------------------------------------------------------ running
    def run(self) -> None:
        periods = self._selected_periods()
        if not periods or self.busy:
            return
        cancel = QueryCancel()
        self._cancel = cancel
        self._stop = threading.Event()
        stop = self._stop
        settings, kinds = self.run_settings(), self.kinds
        scope = self.scope_box.currentData()
        source = self.source_box.currentData()
        config, layout, catalog, cache = self.config, self.layout_root, self.catalog, self.config.local_cache
        progress_state = {'text': '', 'done': 0, 'total': 1}

        def progress(text, done, total):
            progress_state.update(text=text, done=done, total=total)

        def work():
            snapshot = ColumnDictionaryStore(layout).read()
            store = CommonFieldStore(layout)
            context = RiskContext(catalog, self._engine(), config, snapshot, store.fields(store.read()), layout)
            run = run_risk(kinds, periods, context=context, cache_dir=cache, cancel=cancel, stop_flag=stop,
                           progress=progress, settings=settings, scope=scope, source=source)
            return run, _read_result(cache, run)

        timer = QTimer(self)
        timer.timeout.connect(lambda: self._show_progress(progress_state))
        timer.start(200)
        self._progress_timer = timer
        self.status_label.setText(f'Çalışıyor: {periods[0]} – {periods[-1]}')
        self._start(work, self._finished, self._run_failed)
        self._update_buttons()

    def _show_progress(self, state) -> None:
        self.progress.setMaximum(max(1, state['total']))
        self.progress.setValue(state['done'])
        self.progress.setFormat(state['text'] or '%p%')

    def _stop_timer(self) -> None:
        timer = getattr(self, '_progress_timer', None)
        if timer is not None:
            timer.stop()
            self._progress_timer = None

    def cancel(self) -> None:
        if self._cancel is not None:
            self._cancel.cancel()

    def safe_stop(self) -> None:
        self._stop.set()
        self.status_label.setText('Güvenli durdurma: çalışan dönem bitince duracak.')

    def _run_failed(self, text: str) -> None:
        self._stop_timer()
        self._cancel = None
        self._failed(text)

    def _finished(self, payload) -> None:
        self._stop_timer()
        self._cancel = None
        run, tables = payload
        self.progress.setFormat({'tamam': 'Bitti', 'kısmi': 'Kısmi sonuç', 'iptal': 'İptal edildi'}
                                .get(run.status, run.status))
        self._apply(run, tables)
        state = {'tamam': 'tamamlandı', 'kısmi': 'kısmi (güvenli durduruldu)', 'iptal': 'iptal edildi'}
        done = ', '.join(run.done_periods) or '-'
        self.status_label.setText(f'Risk analizi {state.get(run.status, run.status)} · dönemler: {done}'
                                  + (f' · {run.message}' if run.message else ''))
        self.progress.setValue(self.progress.maximum())

    def _apply(self, run: RiskRun, tables: dict) -> None:
        self.current = run
        self.risk_rows = tables.get('risk', [])
        self.features = tables.get('features', [])
        self.findings = tables.get('findings', [])
        has_deviation = any('deviation' in f for f in self.findings[:1])
        for widget in (self.deviation_check, self.deviation_min):
            widget.setEnabled(has_deviation)
            widget.setToolTip('' if has_deviation else 'Bu sonuçta sapma değeri yok (v0.1.53 öncesi).')
        self._apply_deviation_filter()
        self._fill(self.groups_table, tables.get('groups', []))
        self._fill(self.companies_table, tables.get('companies', []))
        self._fill(self.comparison_table, tables.get('comparison', []))
        self._fill(self.baseline_table, tables.get('baseline_summary', []) or [])
        self.comparison_label.setText(_comparison_html(run.comparison) if run.result_id else '')
        self.detail.clear()
        self.chart.clear()
        self._update_buttons()

    def clear_result(self) -> None:
        self._apply(RiskRun('', (), ()), {})
        self.current = None
        self._update_buttons()

    # ------------------------------------------------------------------ tables
    def _filtered_findings(self) -> list[dict] | None:
        """Findings passing the deviation filter; None when the filter is off."""
        check = self.deviation_check.currentText()
        minimum = self.deviation_min.value() / 100
        if not self.deviation_min.isEnabled() or (check == 'Tümü' and minimum <= 0):
            return None
        kept = []
        for finding in self.findings:
            if check != 'Tümü' and finding.get('check') != check:
                continue
            deviation = finding.get('deviation')
            if minimum > 0 and deviation is not None and abs(deviation) < minimum:
                continue
            if minimum > 0 and deviation is None and check != 'Tümü':
                continue
            kept.append(finding)
        return kept

    def _apply_deviation_filter(self) -> None:
        kept = self._filtered_findings()
        self._fill(self.findings_table, (self.findings if kept is None else kept)[:SHOW_LIMIT])
        self._show_risk()

    def _show_risk(self) -> None:
        needle = self.filter_box.text().strip().casefold()
        kept = self._filtered_findings()
        allowed = None if kept is None else {(f.get('kind'), f.get('meter')) for f in kept}
        rows = [r for r in self.risk_rows
                if (allowed is None or (r.get('kind'), r.get('meter')) in allowed)
                and (not needle or needle in ' '.join(str(v) for v in r.values() if v is not None).casefold())]
        table = self.risk_table
        table.setSortingEnabled(False)
        table.setRowCount(min(len(rows), SHOW_LIMIT))
        for r, row in enumerate(rows[:SHOW_LIMIT]):
            for c, column in enumerate(self.RISK_COLUMNS):
                value = row.get(column)
                if column == 'kind':
                    value = KIND_LABELS.get(value, value)
                item = QTableWidgetItem()
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    item.setData(Qt.DisplayRole, value)
                else:
                    item.setText('' if value is None else str(value))
                item.setData(Qt.UserRole, (row['kind'], row['meter']))
                table.setItem(r, c, item)
        table.resizeColumnsToContents()
        table.setColumnWidth(self.RISK_COLUMNS.index('reasons'), 520)
        table.setSortingEnabled(True)
        if len(rows) > SHOW_LIMIT:
            self.status_label.setText(f'İlk {SHOW_LIMIT} tesis gösteriliyor ({len(rows)} tesis); '
                                      "tamamı Excel'de.")

    def _fill(self, table: QTableWidget, rows: list[dict]) -> None:
        table.setSortingEnabled(False)
        columns = list(rows[0]) if rows else []
        table.setColumnCount(len(columns))
        table.setHorizontalHeaderLabels([HEADERS.get(c, c) for c in columns])
        table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, column in enumerate(columns):
                value = row[column]
                if column == 'kind':
                    value = KIND_LABELS.get(value, value)
                item = QTableWidgetItem()
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    item.setData(Qt.DisplayRole, round(value, 4) if isinstance(value, float) else value)
                else:
                    item.setText('' if value is None else str(value))
                table.setItem(r, c, item)
        table.resizeColumnsToContents()
        table.setSortingEnabled(True)

    def _selection_changed(self) -> None:
        items = self.risk_table.selectedItems()
        if items:
            kind, meter = items[0].data(Qt.UserRole)
            self.select_facility(kind, meter)

    def select_facility(self, kind: str, meter: str) -> None:
        reasons = [f for f in self.findings if f['kind'] == kind and f['meter'] == meter]
        reasons.sort(key=lambda f: (f['period'], f['check']), reverse=True)
        row = next((r for r in self.risk_rows if r['kind'] == kind and r['meter'] == meter), {})
        lines = [f"{KIND_LABELS.get(kind, kind)} · {meter} · risk {row.get('risk', '-')} "
                 f"({row.get('level', '-')})",
                 f"VKN {row.get('vkn') or '-'} · Grup {row.get('group_no') or '-'} · "
                 f"{row.get('reading_company_name') or row.get('reading_company') or '-'} · "
                 f"{row.get('source_type') or '-'} · {row.get('city') or '-'}", '']
        lines += [f"{f['period']}  {f['check']}: {f['reason']}" for f in reasons] or ['Bulgu yok.']
        self.detail.setPlainText('\n'.join(lines))
        months = sorted((f['period'], f['total_kwh']) for f in self.features
                        if f['kind'] == kind and f['meter'] == meter)[-12:]
        self.chart.show_result(('Dönem', 'kWh'), months, kind='line' if len(months) > 1 else 'bar', dims=1)

    # ------------------------------------------------------------------ results
    def previous_runs(self) -> list[RiskRun]:
        return list_runs(self.config.local_cache)

    def _fill_previous(self) -> None:
        self.previous_menu.clear()
        runs = self.previous_runs()[:20]
        if not runs:
            self.previous_menu.addAction('Önceki sonuç yok').setEnabled(False)
        for run in runs:
            label = (f"{run.result_id[:15]} · {'Onaylı' if run.source == 'approved' else 'LÜM'} · "
                     f"{', '.join(run.done_periods) or '-'} · "
                     f"{'/'.join(KIND_LABELS.get(k, k) for k in run.kinds)} · {run.status}")
            self.previous_menu.addAction(label, lambda rid=run.result_id: self.open_result(rid))

    def open_result(self, result_id: str) -> None:
        cache = self.config.local_cache

        def work():
            run = next(r for r in list_runs(cache) if r.result_id == result_id)
            return run, _read_result(cache, run)
        self._start(work, self._finished)

    def rescore(self) -> None:
        run, cache = self.current, self.config.local_cache
        if run is None or self.busy:
            return
        settings, engine = self.run_settings(), self._engine()

        def work():
            again = rescore(cache, run.result_id, settings, engine)
            return again, _read_result(cache, again)

        def done(payload):
            self._finished(payload)
            self.status_label.setText(f'{run.result_id} yeni ağırlıklarla yeniden skorlandı.')
        self._start(work, done)

    def _ask_settings(self) -> None:
        dialog = ThresholdDialog(self.settings, self)
        if dialog.exec():
            self.settings = replace(self.settings, **dialog.values())

    def _ask_excel(self) -> None:
        if self.current is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Excel'e aktar", f'risk_{self.current.result_id}.xlsx',
                                              'Excel (*.xlsx)')
        if path:
            self.export_excel(Path(path))

    def export_excel(self, path: Path) -> None:
        run, cache = self.current, self.config.local_cache
        if run is None:
            return

        def work():
            names = ('risk', 'night_points', 'groups', 'companies', 'findings', 'comparison', 'model_stats',
                     'baseline_summary')
            tables = {}
            for name in names:
                try:
                    tables[name] = load_table(cache, run.result_id, name)
                except (OSError, FileNotFoundError):          # results from before v0.1.51
                    tables[name] = None
            levels = {}
            for row in tables['risk'].select(['level']).to_pylist():
                levels[row['level']] = levels.get(row['level'], 0) + 1
            summary = {
                'Sonuç': run.result_id, 'Durum': run.status, 'Dönemler': ', '.join(run.done_periods),
                'Tür': ', '.join(KIND_LABELS.get(k, k) for k in run.kinds),
                'Veri kaynağı': ('Onaylı sayaç saatlik (Ekran 5; kayıplı veriş/çekiş, güç LÜM\'den)'
                                 if run.source == 'approved' else 'LÜM saatlik (Ekran 4)'),
                'Üretim kapsamı': {'all': 'Tümü', 'roof': 'Yalnız çatı (40Z)',
                                   'land': "Yalnız arazi (tesisat no'lu)"}.get(run.scope, run.scope),
                'Aylık karşılaştırma (K3/K7)': 'Ekran 1 aylık toplamlar',
                'Tesis sayısı': tables['risk'].num_rows,
                **{f'Seviye: {k}': v for k, v in sorted(levels.items())},
                **{f'Atlanan ({k})': _skip_text(v) for k, v in run.skips.items() if v},
                **{f'Ayar {k}': str(v) for k, v in run.settings.items()},
            }
            counts: dict[str, int] = {}
            if tables['findings'] is not None:
                for check in tables['findings'].column('check').to_pylist():
                    counts[check] = counts.get(check, 0) + 1
            notes = {k: _skip_text(v) for k, v in run.skips.items() if k in ('K5', 'K6') and v}
            write_excel(Path(path), summary=summary, risk=tables['risk'], hourly_points=tables['night_points'],
                        groups=tables['groups'], companies=tables['companies'],
                        comparison=tables['comparison'], comparison_summary=run.comparison,
                        model_stats=tables['model_stats'], check_counts=counts, model_notes=notes,
                        settings=run.settings, baseline=tables['baseline_summary'])
            return str(path)
        self._start(work, lambda p: self.status_label.setText(f'Excel yazıldı: {p}'))


def _read_result(cache: Path, run: RiskRun) -> dict:
    if run.status == 'iptal':
        return {}
    tables = {}
    for name in ('risk', 'groups', 'companies', 'findings', 'features', 'comparison', 'baseline_summary'):
        try:
            tables[name] = load_table(cache, run.result_id, name).to_pylist()
        except (OSError, FileNotFoundError):
            tables[name] = []
    return tables


def _comparison_html(comparison: dict) -> str:
    if not comparison:
        return ('Seçili dönemlerde usulsüzlük kaydı yok (Ekran 1 · Usulsüzlük) ya da kayıtlı tesisler '
                'analizde bulunamadı; karşılaştırma yapılamadı.')
    kinds = sorted(comparison)
    head = ''.join(f'<th>{KIND_LABELS.get(k, k)}</th>' for k in kinds)
    body = ''.join(
        f'<tr><td>{label}</td>' + ''.join(f'<td align="right">{_format(comparison[k].get(key), fmt)}</td>'
                                          for k in kinds) + '</tr>'
        for key, label, fmt in COMPARISON_LABELS)
    return f'<table cellspacing="2"><tr><th align="left">Gösterge</th>{head}</tr>{body}</table>'


def _skip_text(value) -> str:
    """run.skips values are dicts (per check), lists (missing months) or numbers."""
    if isinstance(value, dict):
        return ', '.join(f'{k}={_skip_text(v)}' for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return ', '.join(str(v) for v in value)
    return str(value)
