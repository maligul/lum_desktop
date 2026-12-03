#!/usr/bin/env python3
"""P4 two-PC acceptance helper (v0.1.40). No EPYS/CAS requests, ever.

Runs only on the developer PC (Python). The second PC uses the normal EXE.

Read-only (any root, including the live one):
  status            Runs, Trash journals, writer locks and read leases.
  snapshot          SHA-256 of one run's manifest and data files (before a move).
  verify-run        Compare that run byte-for-byte after move/restore; finds it
                    in its original place or inside Trash.

Lock holders (what a query/export or a running extraction does), using the
application's real lock code. On the live root they need an explicit --live:
  hold-lease        Hold a read lease on a run.
  hold-writer-lock  Hold the ETL writer lock(s) of a group/period.

Optional isolated mode (v0.1.39): prepare / verify on a separate TEST root.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import sys
import time
from typing import Any

MARKER = '.lum_p4_test_root'
BASELINE_NAME = 'p4_baseline.json'


# ------------------------------------------------------------------ helpers

def _load(config_path: str):
    src = Path.cwd() / 'src'
    if src.is_dir() and str(src) not in sys.path:
        sys.path.insert(0, str(src))
    from lum_app.config import load_config
    from lum_app.paths import RootLayout
    if os.environ.get('LUM_COMMON_ROOT_DIR'):
        raise SystemExit('LUM_COMMON_ROOT_DIR ortam degiskeni tanimli; config yolunu gecersiz kilar. '
                         'Bu oturumda kaldirin: Remove-Item Env:LUM_COMMON_ROOT_DIR')
    config = load_config(config_path)
    return config, RootLayout(config.common_root)


def _norm(path: Path) -> str:
    try:
        path = path.resolve()
    except OSError:
        path = path.absolute()
    return os.path.normcase(str(path)).rstrip('\\/')


def _inside(child: Path, parent: Path) -> bool:
    c, p = _norm(child), _norm(parent)
    return c == p or c.startswith(p + os.sep)


def require_test_root_or_live(layout, live: bool) -> None:
    if live or (layout.root / MARKER).is_file():
        return
    raise SystemExit('Canli kokte kilit tutmak icin komuta --live ekleyin (bilincli onay). '
                     'Kilit, sure dolunca veya Ctrl+C ile birakilir.')


def require_test_root(layout) -> None:
    if not (layout.root / MARKER).is_file():
        raise SystemExit(f'Bu bir P4 TEST koku degil ({MARKER} yok). Canli koku kilitlememek icin '
                         'durduruldu. --config config.p4.toml kullanin.')


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _tracked_files(root: Path) -> list[Path]:
    files = []
    for top in (root / 'data', root / 'manifests' / 'runs'):
        if top.is_dir():
            files.extend(p for p in top.rglob('*') if p.is_file())
    return sorted(files)


def _copy_run(src_layout, dst_layout, manifest: dict[str, Any], new_run_id: str | None = None) -> dict:
    run_id = manifest['run_id']
    group, period = manifest['group'], manifest['period']
    src_dir = src_layout.run_data_dir(group, period, run_id)
    target_id = new_run_id or run_id
    dst_dir = dst_layout.run_data_dir(group, period, target_id)
    if src_dir.is_dir():
        shutil.copytree(src_dir, dst_dir)
    else:
        dst_dir.mkdir(parents=True)
    doc = json.loads(json.dumps(manifest))
    if new_run_id:
        old_seg, new_seg = f'run_id={run_id}', f'run_id={new_run_id}'
        text = json.dumps(doc).replace(old_seg, new_seg)
        doc = json.loads(text)
        doc['run_id'] = new_run_id
    dst_layout.run_manifest_path(target_id).parent.mkdir(parents=True, exist_ok=True)
    dst_layout.run_manifest_path(target_id).write_text(json.dumps(doc, ensure_ascii=False, indent=2),
                                                       encoding='utf-8')
    return doc


def _first_file(doc: dict[str, Any]) -> str | None:
    for meta in (doc.get('datasets') or {}).values():
        for entry in (meta or {}).get('files') or []:
            raw = entry.get('path') if isinstance(entry, dict) else entry
            if isinstance(raw, str):
                return raw
    return None


def _write_p4_config(source_config: Path, test_root: Path, target: Path) -> None:
    text = source_config.read_text(encoding='utf-8')
    pattern = re.compile(r'^(\s*common_root_dir\s*=\s*).*$', re.MULTILINE)
    replacement = "common_root_dir = '" + str(test_root).replace("'", "") + "'"
    if pattern.search(text):
        text = pattern.sub(lambda m: replacement, text, count=1)
    elif '[paths]' in text:
        text = text.replace('[paths]', '[paths]\n' + replacement, 1)
    else:
        text = '[paths]\n' + replacement + '\n\n' + text
    header = ('# P4 TEST yapilandirmasi — yalniz TEST kokune isaret eder.\n'
              f'# Olusturuldu: {datetime.now().isoformat(timespec="seconds")}\n')
    target.write_text(header + text, encoding='utf-8')


# ------------------------------------------------------------------ commands

def cmd_prepare(args) -> int:
    config, live = _load(args.config)
    from lum_app.paths import RootLayout
    test_root = Path(args.test_root)
    if _inside(test_root, live.root) or _inside(live.root, test_root):
        raise SystemExit('TEST koku canli kokun icinde/ustunde olamaz; ayri bir klasor secin.')
    if test_root.exists() and any(test_root.iterdir()):
        raise SystemExit('TEST koku bos degil. Yeni ve bos bir klasor verin.')
    out = Path(args.output_dir)
    if _inside(out, live.root) or _inside(out, test_root):
        raise SystemExit('Rapor klasoru yerel olmali.')
    manifests = []
    for path in sorted(live.run_manifests.glob('*.json')):
        try:
            doc = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if doc.get('group') == 'monthly_summary' and doc.get('status') == 'success':
            files = sum(len((m or {}).get('files') or []) for m in (doc.get('datasets') or {}).values())
            if files:
                manifests.append((files, path.stem, doc))
    manifests.sort(key=lambda item: (item[0], item[1]))
    if len(manifests) < args.runs + 1:
        raise SystemExit('Kopyalanacak yeterli tamamlanmis monthly_summary cekimi yok.')
    layout = RootLayout(test_root)
    layout.ensure()
    (test_root / MARKER).write_text(json.dumps({
        'created_at': datetime.now(UTC).isoformat(timespec='seconds'),
        'host': socket.gethostname(), 'purpose': 'LUM P4 two-PC acceptance'}), encoding='utf-8')
    copied = []
    for _files, _rid, doc in manifests[:args.runs]:
        copied.append(_copy_run(live, layout, doc))
        print(f"kopyalandi: {doc['run_id']} ({doc['period']})", flush=True)
    stamp = datetime.now().strftime('%Y%m%d%H%M%S')
    # B2.1: a third run references run 1's Parquet -> moving run 1 must be refused.
    ref_id = f'r-p4-ref-{stamp}'
    first = copied[0]
    reference = {
        'run_id': ref_id, 'group': 'monthly_summary', 'period': first['period'],
        'status': 'success', 'started_at': datetime.now(UTC).isoformat(timespec='seconds'),
        'finished_at': datetime.now(UTC).isoformat(timespec='seconds'),
        'extracted_at': datetime.now(UTC).isoformat(timespec='seconds'),
        'parameters': {'pipeline': 'monthly_summary', 'p4_note': 'test referans cekimi'},
        'datasets': {'production': {'files': [_first_file(first)], 'rows': 0, 'columns': []}},
    }
    layout.run_data_dir('monthly_summary', first['period'], ref_id).mkdir(parents=True)
    layout.run_manifest_path(ref_id).write_text(json.dumps(reference, indent=2), encoding='utf-8')
    # Stuck run: a copy left in "running" for 48 h (closable by "Takili Cekimleri Bul").
    stuck_id = f'r-p4-stuck-{stamp}'
    stuck = _copy_run(live, layout, manifests[args.runs][2], new_run_id=stuck_id)
    stuck['status'] = 'running'
    stuck.pop('finished_at', None)
    stuck_path = layout.run_manifest_path(stuck_id)
    stuck_path.write_text(json.dumps(stuck, indent=2), encoding='utf-8')
    old = time.time() - 48 * 3600
    stuck_dir = layout.run_data_dir(stuck['group'], stuck['period'], stuck_id)
    for item in [stuck_path, *stuck_dir.rglob('*'), stuck_dir]:
        os.utime(item, (old, old))
    print(f'referans cekimi: {ref_id}\ntakili cekim: {stuck_id}', flush=True)
    baseline = {
        'created_at': datetime.now(UTC).isoformat(timespec='seconds'),
        'test_root': str(test_root), 'runs': [d['run_id'] for d in copied],
        'reference_run': ref_id, 'stuck_run': stuck_id,
        'files': {p.relative_to(test_root).as_posix(): sha256(p) for p in _tracked_files(test_root)},
    }
    out.mkdir(parents=True, exist_ok=True)
    (out / BASELINE_NAME).write_text(json.dumps(baseline, indent=2), encoding='utf-8')
    _write_p4_config(Path(args.config), test_root, Path(args.p4_config))
    print(f"\nTEST koku hazir: {len(copied)} cekim + referans + takili cekim, "
          f"{len(baseline['files'])} dosya SHA-256 ile kayitli.")
    print(f'Baseline: {out / BASELINE_NAME}\nTEST config: {args.p4_config} '
          '(ikinci bilgisayara da kopyalayin)')
    return 0


def _status(layout) -> dict[str, Any]:
    runs = []
    for path in sorted(layout.run_manifests.glob('*.json')):
        try:
            doc = json.loads(path.read_text(encoding='utf-8'))
            runs.append((doc.get('run_id'), doc.get('group'), doc.get('period'), doc.get('status')))
        except (OSError, ValueError):
            runs.append((path.stem, '?', '?', 'OKUNAMADI'))
    journals = []
    if layout.trash.is_dir():
        for folder in sorted(layout.trash.iterdir()):
            journal = folder / 'journal.json'
            if folder.is_dir() and journal.is_file():
                doc = json.loads(journal.read_text(encoding='utf-8'))
                journals.append((doc.get('trash_id'), doc.get('run_id'), doc.get('state')))
    locks = []
    if layout.locks.is_dir():
        for path in sorted(layout.locks.glob('*.lock')):
            try:
                doc = json.loads(path.read_text(encoding='utf-8'))
                locks.append((path.name, doc.get('host'), doc.get('pid')))
            except (OSError, ValueError):
                locks.append((path.name, '?', '?'))
    leases = sorted(p.parent.name for p in layout.run_leases.rglob('*.json')) if layout.run_leases.is_dir() else []
    active = {r[0] for r in runs}
    duplicates = sorted({rid for _t, rid, state in journals
                         if rid in active and state not in {'restored'}})
    return {'runs': runs, 'journals': journals, 'locks': locks, 'leases': leases,
            'active_and_trashed': duplicates}


def _print_status(state: dict[str, Any]) -> None:
    print('== Cekimler (run_id, grup, donem, durum) ==')
    for row in state['runs']:
        print('  ', *row)
    print('== Cop Kutusu jurnalleri (trash_id, run_id, durum) ==')
    for row in state['journals'] or [('(yok)',)]:
        print('  ', *row)
    print('== Yazici kilitleri (dosya, bilgisayar, PID) ==')
    for row in state['locks'] or [('(yok)',)]:
        print('  ', *row)
    print('== Okuma kilitleri (run_id) ==', ', '.join(state['leases']) or '(yok)')
    if state['active_and_trashed']:
        print('!! HEM AKTIF HEM COP KUTUSUNDA:', ', '.join(state['active_and_trashed']))


def cmd_status(args) -> int:
    _config, layout = _load(args.config)          # read-only: any root
    _print_status(_status(layout))
    return 0


def _run_files(layout, run_id: str) -> tuple[str, Path, Path] | None:
    """(where, data_dir, manifest) of a run: active place or inside Trash."""
    manifest = layout.run_manifest_path(run_id)
    if manifest.is_file():
        doc = json.loads(manifest.read_text(encoding='utf-8'))
        return 'AKTIF', layout.run_data_dir(doc['group'], doc['period'], run_id), manifest
    if layout.trash.is_dir():
        for folder in layout.trash.iterdir():
            journal = folder / 'journal.json'
            if folder.is_dir() and journal.is_file():
                doc = json.loads(journal.read_text(encoding='utf-8'))
                if doc.get('run_id') == run_id and (folder / 'manifest.json').is_file():
                    return f"COP_KUTUSUNDA ({doc.get('state')})", folder / 'data', folder / 'manifest.json'
    return None


def _hash_run(data_dir: Path, manifest: Path) -> dict[str, str]:
    files = {'manifest.json': sha256(manifest)}
    if data_dir.is_dir():
        for path in sorted(p for p in data_dir.rglob('*') if p.is_file()):
            files[path.relative_to(data_dir).as_posix()] = sha256(path)
    return files


def cmd_snapshot(args) -> int:
    _config, layout = _load(args.config)          # read-only
    found = _run_files(layout, args.run_id)
    if found is None:
        raise SystemExit(f'Cekim bulunamadi: {args.run_id}')
    where, data_dir, manifest = found
    files = _hash_run(data_dir, manifest)
    out = Path(args.output_dir)
    if _inside(out, layout.root):
        raise SystemExit('Rapor klasoru yerel olmali.')
    out.mkdir(parents=True, exist_ok=True)
    target = out / f'p4_snapshot_{args.run_id}.json'
    target.write_text(json.dumps({'run_id': args.run_id, 'where': where,
                                  'created_at': datetime.now(UTC).isoformat(timespec='seconds'),
                                  'files': files}, indent=2), encoding='utf-8')
    print(f'{args.run_id}: {where}, {len(files)} dosya kaydedildi -> {target}')
    return 0


def cmd_verify_run(args) -> int:
    _config, layout = _load(args.config)          # read-only
    path = Path(args.snapshot) if args.snapshot else Path(args.output_dir) / f'p4_snapshot_{args.run_id}.json'
    snap = json.loads(path.read_text(encoding='utf-8'))
    found = _run_files(layout, snap['run_id'])
    if found is None:
        print(f"{snap['run_id']}: BULUNAMADI (kalici silinmis olabilir)")
        return 1
    where, data_dir, manifest = found
    now = _hash_run(data_dir, manifest)
    same = [k for k, v in snap['files'].items() if now.get(k) == v]
    changed = [k for k, v in snap['files'].items() if k in now and now[k] != v]
    missing = [k for k in snap['files'] if k not in now]
    extra = [k for k in now if k not in snap['files']]
    print(f"{snap['run_id']}: {where}")
    print(f'  ayni: {len(same)}  degisen: {len(changed)}  eksik: {len(missing)}  fazla: {len(extra)}')
    for key in (changed + missing + extra)[:20]:
        print('   ', key)
    ok = not changed and not missing and not extra
    print('SONUC:', 'BAYT BAYT AYNI' if ok else 'INCELEME GEREKLI')
    return 0 if ok else 1


def cmd_verify(args) -> int:
    _config, layout = _load(args.config)
    require_test_root(layout)
    baseline = json.loads(Path(args.baseline).read_text(encoding='utf-8'))
    trash_index: dict[str, str] = {}
    if layout.trash.is_dir():
        for path in layout.trash.rglob('*'):
            if path.is_file() and path.name not in {'journal.json'}:
                trash_index.setdefault(sha256(path), path.relative_to(layout.root).as_posix())
    counts = {'AYNI': 0, 'COP_KUTUSUNDA_AYNI': 0, 'BILEREK_SILINDI': 0, 'DEGISTI': 0, 'YOK': 0}
    problems = []
    purged = {f'run_id={rid}' for rid in args.expect_purged} | {f'{rid}.json' for rid in args.expect_purged}
    for rel, digest in sorted(baseline['files'].items()):
        path = layout.root / rel
        if not path.exists() and any(token in rel for token in purged):
            counts['BILEREK_SILINDI'] += 1
            continue
        if path.is_file():
            if sha256(path) == digest:
                counts['AYNI'] += 1
            else:
                counts['DEGISTI'] += 1
                problems.append(f'DEGISTI  {rel}')
        elif digest in trash_index:
            counts['COP_KUTUSUNDA_AYNI'] += 1
        else:
            counts['YOK'] += 1
            problems.append(f'YOK      {rel}')
    state = _status(layout)
    _print_status(state)
    print('\n== SHA-256 dogrulama ==')
    for key, value in counts.items():
        print(f'  {key}: {value}')
    for line in problems[:50]:
        print('  ', line)
    # Manifests may legitimately change (status of the stuck run). Data must not.
    data_problems = [p for p in problems if '/manifests/' not in p and 'manifests/runs' not in p]
    ok = not data_problems and not state['active_and_trashed']
    print('\nSONUC:', 'VERI KORUNDU' if ok else 'INCELEME GEREKLI')
    return 0 if ok else 1


def _countdown(seconds: int, label: str) -> None:
    print(f'{label} — {seconds} sn tutulacak. Erken birakmak icin Ctrl+C.', flush=True)
    try:
        for left in range(seconds, 0, -1):
            if left % 10 == 0 or left <= 5:
                print(f'  kalan {left} sn', flush=True)
            time.sleep(1)
    except KeyboardInterrupt:
        print('  erken birakiliyor…', flush=True)


def cmd_hold_lease(args) -> int:
    _config, layout = _load(args.config)
    require_test_root_or_live(layout, args.live)
    from lum_app.storage.run_use import run_read_lease
    with run_read_lease(layout, (args.run_id,)):
        _countdown(args.seconds, f'OKUMA KILIDI alindi: {args.run_id} ({socket.gethostname()})')
    print('Okuma kilidi birakildi.')
    return 0


def cmd_hold_writer_lock(args) -> int:
    _config, layout = _load(args.config)
    require_test_root_or_live(layout, args.live)
    from lum_app.atomic import FileLock
    from lum_app.storage.run_maintenance import writer_lock_paths
    paths = writer_lock_paths(layout, args.group, args.period)
    with ExitStack() as stack:
        for path in paths:
            stack.enter_context(FileLock(path, timedelta(hours=12)))
        _countdown(args.seconds, f"YAZICI KILIDI alindi: {', '.join(p.name for p in paths)} "
                                 f'({socket.gethostname()} / PID {os.getpid()})')
    print('Yazici kilidi birakildi.')
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='LUM P4 iki bilgisayarli kabul yardimcisi')
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('prepare')
    p.add_argument('--config', default='config.toml', help='CANLI config (yalniz okunur)')
    p.add_argument('--test-root', required=True)
    p.add_argument('--runs', type=int, default=3)
    p.add_argument('--p4-config', default='config.p4.toml')
    p.add_argument('--output-dir', default='lum_health_reports')
    p.set_defaults(func=cmd_prepare)
    for name, func in (('status', cmd_status), ('verify', cmd_verify)):
        q = sub.add_parser(name)
        q.add_argument('--config', default='config.toml')
        if name == 'verify':
            q.add_argument('--baseline', default=f'lum_health_reports/{BASELINE_NAME}')
            q.add_argument('--expect-purged', nargs='*', default=[],
                           help='kalici silme testinde bilerek silinen Run ID(ler)')
        q.set_defaults(func=func)
    for name, func in (('snapshot', cmd_snapshot), ('verify-run', cmd_verify_run)):
        q = sub.add_parser(name)
        q.add_argument('--config', default='config.toml')
        q.add_argument('--run-id', required=(name == 'snapshot'))
        q.add_argument('--output-dir', default='lum_health_reports')
        if name == 'verify-run':
            q.add_argument('--snapshot')
        q.set_defaults(func=func)
    q = sub.add_parser('hold-lease')
    q.add_argument('--live', action='store_true', help='canli kokte bilincli calistirma')
    q.add_argument('--config', default='config.toml')
    q.add_argument('--run-id', required=True)
    q.add_argument('--seconds', type=int, default=120)
    q.set_defaults(func=cmd_hold_lease)
    q = sub.add_parser('hold-writer-lock')
    q.add_argument('--live', action='store_true', help='canli kokte bilincli calistirma')
    q.add_argument('--config', default='config.toml')
    q.add_argument('--group', default='monthly_summary')
    q.add_argument('--period', required=True)
    q.add_argument('--seconds', type=int, default=120)
    q.set_defaults(func=cmd_hold_writer_lock)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == '__main__':
    raise SystemExit(main())
