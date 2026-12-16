"""Raw latency probe against a local fake EPYS (no real requests)."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
from pathlib import Path
import threading
import time

import pytest

_SPEC = importlib.util.spec_from_file_location(
    'epys_latency_probe', Path(__file__).resolve().parents[1] / 'scripts' / 'epys_latency_probe.py')
probe = importlib.util.module_from_spec(_SPEC)
import sys
sys.modules[_SPEC.name] = probe  # dataclasses need the module registered
_SPEC.loader.exec_module(probe)


def _server(delays, concurrency_penalty=0.0, per_row=None, total_rows=720):
    per_row = per_row or {}
    state = {'active': 0, 'lock': threading.Lock(), 'seen': []}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            with state['lock']:
                state['active'] += 1
                active = state['active']
                state['seen'].append((self.path, body, self.headers.get('TGT')))
            page, size = body['page']['number'], body['page']['size']
            items = max(0, min(size, total_rows - (page - 1) * size))
            time.sleep(delays[self.path] + per_row.get(self.path, 0.0) * items
                       + concurrency_penalty * (active - 1))
            if body.get('id') == 'missing':
                payload = json.dumps({'status': '400 BAD_REQUEST', 'errors': [
                    {'errorCode': '(VAL)LUY-389', 'errorMessage': 'yok'}]}).encode()
                code = 400
            else:
                payload = json.dumps({'body': {'content': {
                    'items': [{'v': 1}] * items, 'totalPages': -(-total_rows // size)}}}).encode()
                code = 200
            self.send_response(code)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            with state['lock']:
                state['active'] -= 1

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, state


def _targets(server):
    base = f'http://127.0.0.1:{server.server_address[1]}'
    return {'production': probe.Target(base + '/p', 'id', 2000),
            'consumption': probe.Target(base + '/c', 'id', 2000)}


def _ids(n):
    return {'production': [f'p{i}' for i in range(2 * n + 2)],
            'consumption': [f'c{i}' for i in range(2 * n + 2)]}


def test_detects_slow_consumption_service_and_no_concurrency_effect():
    probe._QUIET[0] = True
    server, state = _server({'/p': 0.05, '/c': 0.15})
    try:
        result = probe.run_probe(_targets(server), _ids(6), lambda: 'TGT-x', per_dataset=6,
                                 gap=0.5, workers=4, jitter=(0.2, 0.3), timeout=10,
                                 verify=True, phases='both', seed=1, sleep=lambda s: time.sleep(0.01))
    finally:
        server.shutdown()
    text = '\n'.join(probe.report_lines(result, {'x': 1}))
    assert 'tuketim servisinin kendisinde' in text
    assert 'paralel istek hizlandirir' in text
    real = [s for s in result.samples if not s.warmup]
    assert len(real) == 24 and all(s.status == 200 for s in real)
    # one POST per ID, first page only, parameter 'id', TGT header sent, IDs never reused
    bodies = [b for _, b, _ in state['seen']]
    assert all(b['page'] == {'number': 1, 'size': 2000} for b in bodies)
    assert len({b['id'] for b in bodies}) == len(bodies)
    assert all(t == 'TGT-x' for _, _, t in state['seen'])
    seq = [s.dataset for s in real if s.phase == 'sirali']
    assert seq[:4] == ['production', 'consumption', 'production', 'consumption']


def test_detects_that_concurrency_slows_the_server():
    probe._QUIET[0] = True
    server, _ = _server({'/p': 0.02, '/c': 0.02}, concurrency_penalty=0.15)
    try:
        result = probe.run_probe(_targets(server), _ids(8), lambda: 'TGT-x', per_dataset=8,
                                 gap=0.5, workers=6, jitter=(0.2, 0.2), timeout=10,
                                 verify=True, phases='both', seed=2, sleep=lambda s: None)
    finally:
        server.shutdown()
    text = '\n'.join(probe.report_lines(result, {}))
    assert 'Paralel istek sayisini artirmak hizlandirmaz' in text
    assert 'benzer' in text


def test_epys_error_codes_are_reported_not_raised():
    probe._QUIET[0] = True
    server, _ = _server({'/p': 0.01, '/c': 0.01})
    ids = {'production': ['p0', 'missing', 'p2', 'p3'], 'consumption': ['c0', 'c1', 'c2', 'c3']}
    try:
        result = probe.run_probe(_targets(server), ids, lambda: 't', per_dataset=1, gap=0.5,
                                 workers=2, jitter=(0.2, 0.2), timeout=5, verify=True,
                                 phases='both', seed=3, sleep=lambda s: None)
    finally:
        server.shutdown()
    errors = [s.error for s in result.samples if s.error]
    assert errors == ['HTTP 400 (VAL)LUY-389']


def _page_run(delays, per_row, sizes, total_rows=720):
    probe._QUIET[0] = True
    server, state = _server(delays, per_row=per_row, total_rows=total_rows)
    ids = {'production': [f'p{i}' for i in range(1 + 2 * len(sizes))],
           'consumption': [f'c{i}' for i in range(1 + 2 * len(sizes))]}
    try:
        result = probe.run_page_sizes(_targets(server), ids, lambda: 't', sizes=sizes,
                                      ids_per_size=2, gap=0.2, timeout=10, verify=True,
                                      seed=4, sleep=lambda s: None)
    finally:
        server.shutdown()
    return result, state


def test_page_mode_fetches_every_page_with_distinct_ids():
    result, state = _page_run({'/p': 0.001, '/c': 0.001}, {}, [100, 2000])
    real = [s for s in result.samples if not s.warmup]
    for size, pages in ((100, 8), (2000, 1)):
        by_id = {}
        for sample in real:
            if sample.page_size == size:
                by_id.setdefault((sample.dataset, sample.source_id), []).append(sample)
        assert len(by_id) == 4
        assert all(len(v) == pages and sum(s.rows for s in v) == 720 for v in by_id.values())
    ids_by_size = {}
    for path, body, _ in state['seen']:
        ids_by_size.setdefault(body['id'], set()).add(body['page']['size'])
    assert all(len(v) == 1 for v in ids_by_size.values()), 'an ID must not be reused across sizes'


def test_page_report_finds_best_size_for_fixed_cost_service():
    # consumption: fixed 30 ms per request -> fewer, bigger pages win
    result, _ = _page_run({'/p': 0.0, '/c': 0.03}, {'/p': 0.0001}, [100, 2000])
    text = '\n'.join(probe.page_report_lines(result, {}, {'production': 1000, 'consumption': 1000}))
    assert 'Tuketim: en iyi sayfa boyutu 2000' in text


def test_probe_session_honours_relaxed_x509_setting():
    from lum_app.api.tls import TlsAdapter
    probe._X509_STRICT[0] = False
    try:
        session = probe.make_session(True)
        adapter = session.get_adapter('https://epys.example/')
        assert isinstance(adapter, TlsAdapter) and adapter._x509_strict is False
        assert adapter.max_retries.total == 0
    finally:
        probe._X509_STRICT[0] = True
