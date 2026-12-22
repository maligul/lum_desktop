"""Yerel önbellek penceresi (v0.1.50): usage, prefetch periods, clear."""
from __future__ import annotations

import threading

from PySide6.QtCore import Qt, QThreadPool, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QMessageBox, QProgressBar, QPushButton, QVBoxLayout,
)
from shiboken6 import isValid

from lum_app.analysis.workspace.fields import periods_with_data
from lum_app.desktop.workers import FunctionWorker

GROUPS = (('hourly_detail', 'Ekran 4 · LÜM saatlik', True),
          ('approved_meter_hourly_other', 'Ekran 5 · Onaylı sayaç saatlik', True),
          ('monthly_summary', 'Ekran 1 · LÜM aylık', True),
          ('approved_meter', 'Ekran 2 · Onaylı sayaç', True))


class MirrorPanel(QDialog):
    def __init__(self, mirror, layout, catalog, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle('Yerel önbellek')
        self.mirror, self.layout_root, self.catalog = mirror, layout, catalog
        self.pool = QThreadPool()
        self.pool.setMaxThreadCount(1)
        self._workers = {}
        self._jobs = 0
        self._cancel = threading.Event()
        self._progress = {'done': 0, 'total': 1, 'text': ''}
        self.usage_label = QLabel('')
        self.period_list = QListWidget()
        self.period_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.group_boxes = {}
        group_row = QVBoxLayout()
        for key, label, checked in GROUPS:
            box = QCheckBox(label)
            box.setChecked(checked)
            self.group_boxes[key] = box
            group_row.addWidget(box)
        self.fetch_button = QPushButton('Seçili dönemleri yerele al')
        self.fetch_button.clicked.connect(self._fetch_selected)
        self.cancel_button = QPushButton('İptal')
        self.cancel_button.clicked.connect(self._cancel.set)
        self.clear_button = QPushButton('Önbelleği temizle')
        self.clear_button.clicked.connect(self._ask_clear)
        self.progress = QProgressBar()
        note = QLabel('Tamamlanmış çekimlerin dosyaları bu bilgisayara bir kez kopyalanır; sorgular yerel '
                      'kopyayı okur. Ortak klasöre yazılmaz. Kopyası olmayan veri ağdan okunmaya devam eder.')
        note.setWordWrap(True)
        layout_ = QVBoxLayout(self)
        layout_.addWidget(note)
        layout_.addWidget(self.usage_label)
        row = QHBoxLayout()
        row.addWidget(self.period_list, 1)
        row.addLayout(group_row)
        layout_.addLayout(row)
        layout_.addWidget(self.progress)
        buttons = QHBoxLayout()
        for widget in (self.fetch_button, self.cancel_button, self.clear_button):
            buttons.addWidget(widget)
        layout_.addLayout(buttons)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._show_progress)
        self.resize(640, 420)
        self._refresh()

    @property
    def busy(self) -> bool:
        return self._jobs > 0

    def _start(self, function, on_result) -> None:
        worker = FunctionWorker(function)
        key = id(worker)
        worker.setAutoDelete(False)
        self._workers[key] = worker
        self._jobs += 1

        def finished():
            self._workers.pop(key, None)
            self._jobs -= 1
            if isValid(self):
                self._buttons()

        worker.signals.result.connect(lambda value: isValid(self) and on_result(value))
        worker.signals.error.connect(lambda text: isValid(self) and self.usage_label.setText(
            'Hata: ' + (text.strip().splitlines() or [''])[-1].split(': ', 1)[-1]))
        worker.signals.finished.connect(finished)
        self._buttons()
        self.pool.start(worker)

    def _buttons(self) -> None:
        self.fetch_button.setEnabled(not self.busy)
        self.clear_button.setEnabled(not self.busy)
        self.cancel_button.setEnabled(self.busy)

    def _refresh(self) -> None:
        mirror, catalog = self.mirror, self.catalog
        self._start(lambda: (mirror.usage(), periods_with_data(catalog)), self._show)

    def _show(self, payload) -> None:
        usage, periods = payload
        self.usage_label.setText(f"Yerel önbellek: {usage['runs']} çekim, {usage['files']} dosya, "
                                 f"{usage['bytes'] / 1e9:.2f} GB (sınır {self.mirror.max_bytes / 1e9:.0f} GB)")
        if self.period_list.count() == 0:
            for period in periods:
                QListWidgetItem(period, self.period_list)
        self._periods = list(periods)

    def periods(self) -> list[str]:
        return list(getattr(self, '_periods', []))

    def _fetch_selected(self) -> None:
        periods = [i.text() for i in self.period_list.selectedItems()]
        groups = [k for k, box in self.group_boxes.items() if box.isChecked()]
        if periods and groups:
            self.prefetch(periods, groups)

    def prefetch(self, periods, groups) -> None:
        self._cancel.clear()
        mirror, catalog, layout, cancel = self.mirror, self.catalog, self.layout_root, self._cancel
        state = self._progress

        def work():
            for period in periods:
                for group in groups:
                    runs = catalog.list_runs(group=group, period=period)
                    if not runs:
                        continue
                    if group not in ('hourly_detail', 'approved_meter_hourly_other', 'approved_meter_hourly'):
                        runs = [max(runs, key=lambda r: (r.extracted_at or '', r.run_id))]
                    datasets = sorted({d for r in runs for d in r.datasets})

                    def progress(done, total, text, p=period, g=group):
                        state.update(done=done, total=max(total, 1), text=f'{p} · {g}: {done / 1e6:.0f}/'
                                                                          f'{total / 1e6:.0f} MB')
                    result = mirror.ensure(catalog, layout, runs, datasets, cancel=cancel, progress=progress)
                    if result.cancelled:
                        return 'iptal'
            mirror.prune(catalog)
            return 'tamam'

        self._timer.start(200)
        self._start(work, self._prefetched)

    def _show_progress(self) -> None:
        self.progress.setMaximum(self._progress['total'])
        self.progress.setValue(min(self._progress['done'], self._progress['total']))
        self.progress.setFormat(self._progress['text'] or '%p%')

    def _prefetched(self, status) -> None:
        self._timer.stop()
        self.progress.setFormat('Bitti' if status == 'tamam' else 'İptal edildi')
        self._refresh()

    def _ask_clear(self) -> None:
        if QMessageBox.question(self, 'Yerel önbellek', 'Yerel kopyaların hepsi silinsin mi? '
                                '(Ortak klasördeki veri etkilenmez.)') == QMessageBox.Yes:
            self.clear_cache()

    def clear_cache(self) -> None:
        mirror = self.mirror
        self._start(lambda: mirror.clear(), lambda _r: self._refresh())
