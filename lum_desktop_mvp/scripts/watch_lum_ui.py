#!/usr/bin/env python3
"""Optional LUM desktop GUI-stall monitor, run in place of the usual launcher.

v2 (LUM 0.1.35 diagnosis):
  * Runs the ORIGINAL PySide6 desktop code. ETL/EPYS logic is not patched.
  * Wraps (timing only, behaviour unchanged) page navigation, page creation,
    page reload/source_changed and RunCatalog / dictionary file operations.
    Every call records duration and whether it ran on the GUI (main) thread.
  * On a stall longer than --stall-seconds, dumps Python stacks of all threads,
    and re-samples every --resample-seconds while the stall lasts (max 5).
  * On exit writes lum_ui_summary.txt (per-operation and per-navigation table)
    and lum_ui_timings.jsonl to the local --output-dir.

Stack dumps contain code paths and Windows usernames (not Python locals).
Review the files locally before sharing. Never paste credentials or TGT.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime
import faulthandler
import functools
import json
from pathlib import Path
import sys
import threading
import time
from typing import Any, Callable


def needs_stall_dump(*, last_gui_beat: float, now: float,
                     threshold: float, already_reported: bool) -> bool:
    return not already_reported and (now - last_gui_beat) >= threshold


def _max_positional(func: Callable) -> int | None:
    """Positional parameters func accepts; None when it takes *args."""
    import inspect
    try:
        parameters = inspect.signature(func).parameters.values()
    except (TypeError, ValueError):
        return None
    count = 0
    for parameter in parameters:
        if parameter.kind is inspect.Parameter.VAR_POSITIONAL:
            return None
        if parameter.kind in (inspect.Parameter.POSITIONAL_ONLY,
                              inspect.Parameter.POSITIONAL_OR_KEYWORD):
            count += 1
    return count


class TimingRecorder:
    """Thread-safe, in-memory timing log; optional JSONL sink."""

    def __init__(self, sink=None, min_log_ms: float = 2.0) -> None:
        self.events: list[dict[str, Any]] = []
        self.lock = threading.Lock()
        self.sink = sink
        self.min_log_ms = min_log_ms
        self.context = {'page': None}
        self._depth = threading.local()
        self.started = time.monotonic()

    def depth(self) -> int:
        return getattr(self._depth, 'value', 0)

    def record(self, op: str, seconds: float, *, error: str | None = None, extra=None) -> None:
        main = threading.current_thread() is threading.main_thread()
        event = {
            't': round(time.monotonic() - self.started, 3), 'op': op,
            'ms': round(seconds * 1000, 2), 'main': main, 'depth': self.depth(),
            'page': self.context.get('page'),
        }
        if error:
            event['error'] = error
        if extra:
            event.update(extra)
        with self.lock:
            self.events.append(event)
            if self.sink is not None and event['ms'] >= self.min_log_ms:
                self.sink.write(json.dumps(event, ensure_ascii=False) + '\n')
                self.sink.flush()

    def wrap(self, op: str, func: Callable) -> Callable:
        if getattr(func, '__lum_timed__', False):
            return func

        # Qt hands signal arguments (e.g. currentIndexChanged's int) to a slot
        # only if it accepts them; a bare *args wrapper accepted everything and
        # source_changed(self) then raised TypeError. Keep the original arity.
        max_positional = _max_positional(func)

        @functools.wraps(func)
        def timed(*args, **kwargs):
            if max_positional is not None and len(args) > max_positional:
                args = args[:max_positional]
            self._depth.value = self.depth() + 1
            start = time.perf_counter()
            error = None
            try:
                return func(*args, **kwargs)
            except BaseException as exc:
                error = type(exc).__name__
                raise
            finally:
                elapsed = time.perf_counter() - start
                self._depth.value = self.depth() - 1
                self.record(op, elapsed, error=error)
        timed.__lum_timed__ = True
        return timed

    def patch(self, owner: type, name: str, label: str | None = None) -> bool:
        func = owner.__dict__.get(name)
        if func is None:
            func = getattr(owner, name, None)
        if func is None or not callable(func):
            return False
        setattr(owner, name, self.wrap(label or f'{owner.__name__}.{name}', func))
        return True

    def summary_lines(self) -> list[str]:
        with self.lock:
            events = list(self.events)
        agg: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
        for e in events:
            a = agg[e['op']]
            a['count'] += 1
            if e['main']:
                a['main_count'] += 1
                a['main_ms'] += e['ms']
                a['main_max'] = max(a['main_max'], e['ms'])
            else:
                a['worker_ms'] += e['ms']
                a['worker_max'] = max(a['worker_max'], e['ms'])
        lines = ['== Islem bazinda (ana thread toplam suresine gore) ==',
                 f"{'islem':<52}{'adet':>6}{'ana adet':>9}{'ana top ms':>12}{'ana max':>10}{'isci top':>11}{'isci max':>10}"]
        for op, a in sorted(agg.items(), key=lambda kv: -kv[1]['main_ms']):
            lines.append(f"{op[:51]:<52}{int(a['count']):>6}{int(a['main_count']):>9}"
                         f"{a['main_ms']:>12.0f}{a['main_max']:>10.0f}{a['worker_ms']:>11.0f}{a['worker_max']:>10.0f}")
        nav = [e for e in events if e['op'] == 'NAV']
        lines += ['', '== Ekran gecisleri (sirayla) ==',
                  f"{'t (sn)':>8}  {'ekran':<28}{'ilk ziyaret':>12}{'sure ms':>10}"]
        for e in nav:
            lines.append(f"{e['t']:>8.1f}  {str(e.get('target'))[:27]:<28}{str(e.get('first_visit')):>12}{e['ms']:>10.0f}")
        if nav:
            by_page: dict[str, list[float]] = defaultdict(list)
            for e in nav:
                by_page[str(e.get('target'))].append(e['ms'])
            lines += ['', '== Ekran bazinda gecis ozeti ==']
            for page, values in sorted(by_page.items(), key=lambda kv: -max(kv[1])):
                lines.append(f'{page:<28} adet={len(values):>3}  max={max(values):>8.0f} ms  '
                             f'ort={sum(values)/len(values):>8.0f} ms')
        return lines


def install_timing(recorder: TimingRecorder) -> list[str]:
    """Patch timing wrappers; returns the labels patched (for the report)."""
    from lum_app.storage.catalog import RunCatalog
    from lum_app.storage.column_dictionary import ColumnDictionaryStore
    from lum_app.desktop.main_window import MainWindow

    patched = []
    for name in ('_read_all_runs', '_epoch', '_tombstone_ids', 'cache_is_stale',
                 'list_runs', 'get', 'periods', 'resolve_columns', 'completed_source_ids'):
        if recorder.patch(RunCatalog, name, f'catalog.{name}'):
            patched.append(f'catalog.{name}')
    if recorder.patch(ColumnDictionaryStore, 'read', 'dictionary.read'):
        patched.append('dictionary.read')
    seen: set[type] = set()
    for page_cls in MainWindow._PAGE_CLASSES.values():
        if page_cls in seen:
            continue
        seen.add(page_cls)
        for method in ('__init__', 'reload', 'source_changed', 'refresh_dictionary_display',
                       '_load_filter_columns', 'query', 'reload_resume_candidates'):
            if method in page_cls.__dict__ or (method != '__init__' and hasattr(page_cls, method)):
                label = f'{page_cls.__name__}.{method}'
                if recorder.patch(page_cls, method, label):
                    patched.append(label)
    return patched


def make_window_class(recorder: TimingRecorder):
    from lum_app.desktop.main_window import MainWindow

    class TimedMainWindow(MainWindow):
        def _activate_page(self, index: int) -> None:  # noqa: D401 - same behaviour
            name = self._page_names[index] if 0 <= index < len(self._page_names) else None
            first = name not in getattr(self, '_page_instances', {})
            recorder.context['page'] = name
            start = time.perf_counter()
            try:
                super()._activate_page(index)
            finally:
                recorder.record('NAV', time.perf_counter() - start,
                                extra={'target': name, 'first_visit': first})

    return TimedMainWindow


def main() -> int:
    parser = argparse.ArgumentParser(description='LUM GUI hang watchdog (local traces only)')
    parser.add_argument('--config', default='config.toml')
    parser.add_argument('--output-dir', default='lum_health_reports')
    parser.add_argument('--stall-seconds', type=float, default=5.0)
    parser.add_argument('--resample-seconds', type=float, default=3.0)
    parser.add_argument('--no-timing', action='store_true', help='yalnizca eski donma izi davranisi')
    parser.add_argument('--thread-dump-every', type=float, default=0.0,
                        help='Veri cekimi donmasi icin: N saniyede bir tum thread stacklerini yaz (0=kapali)')
    args = parser.parse_args()
    if args.thread_dump_every and not 15.0 <= args.thread_dump_every <= 3600.0:
        parser.error('thread-dump-every must be 15-3600')
    if not 0.5 <= args.stall_seconds <= 120.0:
        parser.error('stall-seconds must be 0.5-120')

    project = Path.cwd()
    src = project / 'src'
    if not src.is_dir():
        parser.error('Run from the lum_desktop_mvp project folder containing src/')
    sys.path.insert(0, str(src))
    try:
        from diagnose_lum_storage import validate_output_dir
    except ImportError:  # older local layout
        from diagnose_lum_health import validate_output_dir
    from lum_app.config import load_config
    from lum_app.paths import RootLayout
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    config = load_config(args.config)
    layout = RootLayout(config.common_root)
    # Unlike the ordinary launcher, deliberately avoid layout.ensure() here.
    if not layout.run_manifests.is_dir():
        raise FileNotFoundError('Run manifest dizini bulunamadi; config kontrol edilmeli')
    output = validate_output_dir(Path(args.output_dir), layout.root)
    output.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    path = output / 'lum_ui_stall_traces.txt'
    log = path.open('a', encoding='utf-8')
    timings_path = output / f'lum_ui_timings_{stamp}.jsonl'
    summary_path = output / f'lum_ui_summary_{stamp}.txt'
    sink = None if args.no_timing else timings_path.open('w', encoding='utf-8')
    recorder = TimingRecorder(sink)
    patched = [] if args.no_timing else install_timing(recorder)
    log_lock = threading.Lock()

    app = QApplication([sys.argv[0]])
    app.setApplicationName('LUM Desktop (UI diagnosis)')
    app.setOrganizationName('LUM Birimi')
    if args.no_timing:
        from lum_app.desktop.main_window import MainWindow as WindowClass
    else:
        WindowClass = make_window_class(recorder)
    start_window = time.perf_counter()
    window = WindowClass(config, layout)
    recorder.record('STARTUP.MainWindow', time.perf_counter() - start_window)
    window.show()

    heartbeat = {'at': time.monotonic()}
    stopped = threading.Event()
    timer = QTimer()
    timer.setInterval(300)
    timer.timeout.connect(lambda: heartbeat.__setitem__('at', time.monotonic()))
    timer.start()
    heartbeat['at'] = time.monotonic()
    stalls: list[dict[str, Any]] = []

    def watchdog() -> None:
        was_reported = False
        samples = 0
        last_sample = 0.0
        current: dict[str, Any] | None = None
        while not stopped.wait(0.2):
            now = time.monotonic()
            gap = now - heartbeat['at']
            resample = (was_reported and samples < 5 and now - last_sample >= args.resample_seconds)
            if needs_stall_dump(last_gui_beat=heartbeat['at'], now=now,
                                threshold=args.stall_seconds, already_reported=was_reported) or resample:
                with log_lock:
                    kind = 'UI STALL' if not was_reported else 'UI STALL (devam ornegi)'
                    log.write(f'\n===== {kind} {datetime.now().isoformat(timespec="seconds")} '
                              f'gap={gap:.1f}s page={recorder.context.get("page")} =====\n')
                    log.flush()
                    faulthandler.dump_traceback(file=log, all_threads=True)
                    log.flush()
                if not was_reported:
                    print(f'[UI STALL] {gap:.1f} s (ekran: {recorder.context.get("page")}). '
                          f'Stack: {path}', flush=True)
                    current = {'page': recorder.context.get('page'),
                               'at': round(now - recorder.started, 1)}
                    samples = 0
                was_reported = True
                samples += 1
                last_sample = now
                if current is not None:
                    current['max_gap_s'] = round(gap, 1)
            elif gap < 1.1 and was_reported:
                with log_lock:
                    log.write(f'===== UI RESPONSIVE AGAIN {datetime.now().isoformat(timespec="seconds")} =====\n')
                    log.flush()
                if current is not None:
                    stalls.append(current)
                    current = None
                was_reported = False
            elif was_reported and current is not None:
                current['max_gap_s'] = max(current.get('max_gap_s', 0), round(gap, 1))

    thread = threading.Thread(target=watchdog, daemon=True, name='LUM-UI-Watchdog')
    thread.start()
    etl_dump = None
    if args.thread_dump_every:
        etl_dump_path = output / f'lum_etl_threads_{stamp}.txt'
        etl_dump = etl_dump_path.open('w', encoding='utf-8')
        # Arka plan cekim threadleri (HTTP, Retry-After uykusu, ortak alana yazma)
        # GUI'yi dondurmadigi icin stall izine dusmez; periyodik dokum gerekir.
        faulthandler.dump_traceback_later(args.thread_dump_every, repeat=True, file=etl_dump)
        print(f'Cekim thread dokumu her {args.thread_dump_every:.0f} sn: {etl_dump_path}', flush=True)
    print('GUI watchdog v2 active. UI stall trace file:', path, flush=True)
    if not args.no_timing:
        print(f'Sure olcumu aktif ({len(patched)} nokta). Ozet kapanista yazilacak: {summary_path}', flush=True)
    if not args.thread_dump_every:
        print('Close other LUM windows first; do not start new data extraction in this diagnosis.', flush=True)
    try:
        return app.exec()
    finally:
        if etl_dump is not None:
            faulthandler.cancel_dump_traceback_later()
            etl_dump.close()
        stopped.set()
        thread.join(timeout=3.0)
        log.close()
        if sink is not None:
            sink.close()
        if not args.no_timing:
            lines = [f'LUM UI ozet {datetime.now().isoformat(timespec="seconds")}',
                     f'Olcum noktasi: {len(patched)}  stall esigi: {args.stall_seconds}s', '']
            lines += recorder.summary_lines()
            lines += ['', '== Donmalar ==']
            lines += [f"t={s['at']}s ekran={s['page']} en uzun={s.get('max_gap_s')}s" for s in stalls] or ['(yok)']
            summary_path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
            print('\n'.join(lines[:60]))
            print(f'\nOzet: {summary_path}\nAyrinti: {timings_path}\nIzler: {path}')


if __name__ == '__main__':
    raise SystemExit(main())
