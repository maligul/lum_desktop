#!/usr/bin/env python3
"""Read-only: why do extractions / resumes stall or stop half way?  (v3, LUM 0.1.45)

For runs started in the last --days days it reports, from the shared root only:
  * manifest status, start/finish, resume/stop events, fatal error
  * checkpoint (batch) count and the time of the LAST committed batch
    -> "last batch 40 min ago while status=running" means requests are stuck
  * per-dataset outcome counts (success / empty / error) and the most common
    error messages (HTTP 429/503, timeouts, TGT, connection reset ...)
  * lock files in locks/ with owner host/PID and age
  * the [http]/[etl] settings that bound how long a single request may wait

No EPYS requests, no writes to the shared root. Output:
lum_health_reports/lum_fetch_stall_<stamp>.txt (local). Messages are cut to
200 characters; review before sharing.

Usage (project folder):
  .\\.venv\\Scripts\\python.exe scripts\\diagnose_fetch_stall.py --config config.toml --days 3
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import re
import sys
from typing import Any

_SECRET = re.compile(r'(TGT-[A-Za-z0-9\-_.]+|ST-[A-Za-z0-9\-_.]+)')
_LONG_NUMBER = re.compile(r'\d{5,}')
_CORRELATION = re.compile(r'"?correlationId"?\s*:\s*"[^"]*",?\s*', re.IGNORECASE)
_URL_HOST = re.compile(r'https?://[^/\s]+')


def normalize_error(text: str) -> str:
    """Group equal errors that differ only by IDs; never leak tickets.

    v2: the per-request correlationId is removed (it made every EPYS 400 unique)
    and up to 400 characters are kept so the service's own message is visible.
    """
    text = _SECRET.sub('<TICKET>', str(text))
    text = _CORRELATION.sub('', text)
    text = _URL_HOST.sub('', text)
    text = _LONG_NUMBER.sub('#', text)
    text = re.sub(r'\s+', ' ', text).strip()
    return text[:400]


def rate_text(commits: list[datetime], sources: int) -> str:
    if len(commits) < 2 or sources <= 0:
        return '-'
    seconds = (commits[-1] - commits[0]).total_seconds()
    return f'{sources / seconds:.1f} kaynak/sn' if seconds > 0 else '-'


def column_gaps(batches: list[dict[str, Any]]) -> dict[str, set[str]]:
    """Columns present in some checkpoint files of a dataset but not in others."""
    per_dataset: dict[str, list[set[str]]] = {}
    for batch in batches:
        for dataset, entries in (batch.get('files') or {}).items():
            for entry in entries or []:
                names = {str(column.get('name')) for column in entry.get('columns') or []}
                if names:
                    per_dataset.setdefault(dataset, []).append(names)
    gaps = {}
    for dataset, sets in per_dataset.items():
        missing = set.union(*sets) - set.intersection(*sets)
        if missing:
            gaps[dataset] = missing
    return gaps


def pinned_source_lines(manifest: dict[str, Any], summaries: list[dict[str, Any]]) -> list[str]:
    """Hourly runs fetch detail IDs of ONE pinned screen-1 run, also on resume."""
    pins = (manifest.get('parameters') or {}).get('source_run_ids') or {}
    if not pins:
        return []
    usable = sorted((m for m in summaries if m.get('status') in {'success', 'partial'}),
                    key=lambda m: str(m.get('started_at', '')))
    newest = usable[-1] if usable else None
    lines = []
    for dataset, run_id in sorted(pins.items()):
        if newest is None:
            lines.append(f'  sabitlenen kaynak ({dataset}): {run_id} (donemde kullanilabilir ozet yok)')
        elif newest.get('run_id') == run_id:
            lines.append(f'  sabitlenen kaynak ({dataset}): {run_id} = en yeni ozet cekimi')
        else:
            newer = [m for m in usable if str(m.get('started_at', '')) >
                     str(next((x.get('started_at', '') for x in usable if x.get('run_id') == run_id), ''))]
            lines.append(f'  !! sabitlenen kaynak ({dataset}): {run_id} EN YENI DEGIL; sonrasinda '
                         f'{len(newer)} ozet cekimi daha var, en yenisi {newest.get("run_id")} '
                         f'({newest.get("started_at")}). Eski detay ID\'leri EPYS\'te 400 alabilir.')
    return lines


def _parse(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _age(moment: datetime | None, now: datetime) -> str:
    if moment is None:
        return '?'
    minutes = (now - moment).total_seconds() / 60
    return f'{minutes:.0f} dk once' if minutes < 180 else f'{minutes / 60:.1f} saat once'


def summarize_run(manifest: dict[str, Any], batch_dir: Path, now: datetime,
                  summaries: list[dict[str, Any]] | None = None) -> list[str]:
    lines = [
        f"=== {manifest.get('run_id')}  grup={manifest.get('group')} donem={manifest.get('period')}",
        f"  durum={manifest.get('status')}  host={manifest.get('host')}  "
        f"surum={manifest.get('app_version')}",
        f"  basladi={manifest.get('started_at')}  bitti={manifest.get('finished_at')}",
    ]
    lines += pinned_source_lines(manifest, summaries or [])
    if manifest.get('fatal_error'):
        lines.append(f"  OLUMCUL HATA: {normalize_error(manifest['fatal_error'])}")
    for event in manifest.get('events', [])[-6:]:
        lines.append(f"  olay: {event.get('event')} {event.get('at')} "
                     f"(onceki durum {event.get('previous_status', '-')})")
    batches = []
    for path in sorted(batch_dir.glob('*.json')) if batch_dir.is_dir() else []:
        try:
            batches.append(json.loads(path.read_text(encoding='utf-8')))
        except (OSError, ValueError):
            lines.append(f'  okunamayan batch: {path.name}')
    commits = sorted(filter(None, (_parse(b.get('committed_at')) for b in batches)))
    last = commits[-1] if commits else None
    lines.append(f'  checkpoint sayisi={len(batches)}  son checkpoint={last.isoformat() if last else "-"} '
                 f'({_age(last, now)})')
    if len(commits) >= 3:
        gaps = [(b - a).total_seconds() for a, b in zip(commits, commits[1:])]
        lines.append(f'  checkpoint araligi: ortanca {sorted(gaps)[len(gaps) // 2]:.0f} sn, '
                     f'en uzun {max(gaps):.0f} sn')
    if manifest.get('status') == 'running' and last and now - last > timedelta(minutes=20):
        lines.append('  !! durum running ama 20 dk+ yeni checkpoint yok: istekler veya yazma takili')
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    for batch in sorted(batches, key=lambda b: str(b.get('committed_at', ''))):
        for outcome in batch.get('outcomes', []):
            latest[(str(outcome.get('dataset')), str(outcome.get('source_id')))] = outcome
    by_dataset: dict[str, Counter] = {}
    errors: Counter = Counter()
    for (dataset, _), outcome in latest.items():
        by_dataset.setdefault(dataset, Counter())[str(outcome.get('status'))] += 1
        if outcome.get('status') == 'error':
            errors[normalize_error(outcome.get('error', ''))] += 1
    for dataset, counts in sorted(by_dataset.items()):
        lines.append(f'  {dataset}: ' + ', '.join(f'{k}={v:,}' for k, v in sorted(counts.items())))
    lines.append(f'  hiz: {rate_text(commits, len(latest))}')
    seconds = [float(o['seconds']) for o in latest.values() if o.get('seconds') is not None]
    if seconds:
        ordered = sorted(seconds)
        lines.append(f'  istek suresi (v0.1.45+): ortalama {sum(seconds) / len(seconds):.2f} sn, '
                     f'ortanca {ordered[len(ordered) // 2]:.2f} sn, en uzun {ordered[-1]:.1f} sn '
                     f'({len(seconds):,} istek)')
    adaptive = manifest.get('adaptive_concurrency')
    if adaptive:
        lines.append(f"  uyarlamali paralellik: baslangic {adaptive.get('initial')}, en yuksek "
                     f"{adaptive.get('peak')}, son {adaptive.get('final')} (ust sinir "
                     f"{adaptive.get('maximum')}, {adaptive.get('changes')} degisiklik)")
    not_found = Counter(normalize_error(o.get('error', '')) for o in latest.values()
                        if o.get('status') == 'not_found')
    if not_found:
        codes = Counter()
        for message, count in not_found.items():
            for code in re.findall(r'\(VAL\)[A-Z]+-\d+', message) or ['?']:
                codes[code] += count
        lines.append('  veri yok (EPYS, hata sayilmaz): ' +
                     ', '.join(f'{code}={count:,}' for code, count in codes.most_common()))
    for dataset, missing in sorted(column_gaps(batches).items()):
        shown = ', '.join(sorted(missing)[:8]) + (' ...' if len(missing) > 8 else '')
        lines.append(f'  sutun farki ({dataset}): bazi checkpointlerde yok -> {shown}')
        if 'meterId' in missing:
            lines.append('  !! meterId bazi checkpointlerde tamamen yok (v0.1.44 oncesi yazici hatasi); '
                         'bu donemi v0.1.44 ile yeniden cekin, aksi halde 1+2 eslesmesinde satir kaybi olur.')
    if errors:
        lines.append('  en sik hatalar:')
        lines += [f'    {count:>6,} x {message}' for count, message in
                  sorted(((c, m) for m, c in errors.items()), reverse=True)[:6]]
        if errors_samples := [o for o in latest.values() if o.get('status') == 'error'][:3]:
            lines.append('  ornek hatali kaynak IDleri: ' +
                         ', '.join(str(o.get('source_id')) for o in errors_samples))
    return lines + ['']


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', default='config.toml')
    parser.add_argument('--output-dir', default='lum_health_reports')
    parser.add_argument('--days', type=float, default=3.0)
    args = parser.parse_args()
    src = Path.cwd() / 'src'
    if src.is_dir():
        sys.path.insert(0, str(src))
    from lum_app.config import load_config
    from lum_app.paths import RootLayout

    config = load_config(args.config)
    layout = RootLayout(config.common_root)          # no ensure(): read-only
    if not layout.run_manifests.is_dir():
        print('Ortak kok bulunamadi; config kontrol edilmeli.')
        return 2
    now = datetime.now(UTC)
    since = now - timedelta(days=args.days)
    http, etl = config.http, config.etl
    worst = (http.worst_case_request_seconds() if hasattr(http, 'worst_case_request_seconds')
             else http.max_attempts * (http.connect_timeout_seconds + http.read_timeout_seconds))
    from lum_app import __version__
    lines = [
        f'LUM cekim donma tanisi v3 {datetime.now().isoformat(timespec="seconds")}  '
        f'(son {args.days:g} gun, kurulu surum {__version__})',
        f'http: connect={http.connect_timeout_seconds}s read={http.read_timeout_seconds}s '
        f'max_attempts={http.max_attempts} read_attempts={getattr(http, "read_attempts", "-")} '
        f'retry_after_max={getattr(http, "retry_after_max_seconds", "6 saat")}s backoff={http.backoff_factor}',
        f'etl: hourly_max_workers={etl.hourly_max_workers} max_workers={etl.max_workers} '
        f'approved_meter_max_workers={etl.approved_meter_max_workers} '
        f'hourly_checkpoint_every={etl.hourly_checkpoint_every} '
        f'monthly_checkpoint_every={etl.monthly_checkpoint_every} '
        f'yerel_hazirlama={etl.hourly_local_staging} '
        f'uyarlamali_ust={getattr(etl, "hourly_adaptive_max_workers", "-")} '
        f'saatlik_kisa_zaman_asimi={getattr(etl, "hourly_read_timeout_seconds", "-")}s',
        f'sayfa: hourly_page_size={etl.hourly_page_size} monthly_page_size={etl.monthly_page_size} '
        f'facility_page_size={etl.facility_page_size} tax_groups_page_size={etl.tax_groups_page_size}',
        f'Tek istegin hata vermeden bekleyebilecegi en uzun sure: ~{worst / 60:.0f} dk',
        '',
        '== Kilitler ==',
    ]
    lock_files = sorted(layout.locks.glob('*.lock')) if layout.locks.is_dir() else []
    for path in lock_files:
        try:
            owner = json.loads(path.read_text(encoding='utf-8'))
            lines.append(f"  {path.name}: host={owner.get('host')} pid={owner.get('pid')} "
                         f"olusturma={owner.get('created_at')} ({_age(_parse(owner.get('created_at')), now)})")
        except (OSError, ValueError):
            lines.append(f'  {path.name}: okunamadi')
    if not lock_files:
        lines.append('  (yok)')
    lines.append('')
    selected = []
    for path in layout.run_manifests.glob('*.json'):
        try:
            manifest = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        started = _parse(manifest.get('started_at'))
        touched = datetime.fromtimestamp(path.stat().st_mtime, UTC)
        if (started and started >= since) or touched >= since:
            selected.append((started or touched, manifest))
    # Screen-1 runs of every period, also older than --days (hourly runs pin them).
    summaries: dict[str, list[dict[str, Any]]] = {}
    for path in layout.run_manifests.glob('*.json'):
        try:
            manifest = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if manifest.get('group') == 'monthly_summary':
            summaries.setdefault(str(manifest.get('period')), []).append(manifest)
    for _, manifest in sorted(selected, key=lambda item: item[0], reverse=True):
        batch_dir = layout.run_data_dir(str(manifest.get('group')), str(manifest.get('period')),
                                        str(manifest.get('run_id'))) / '_batches'
        lines += summarize_run(manifest, batch_dir, now,
                               summaries.get(str(manifest.get('period')), []))
    if not selected:
        lines.append('(Bu aralikta cekim yok)')
    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    target = output / f'lum_fetch_stall_{datetime.now().strftime("%Y%m%d_%H%M%S")}.txt'
    target.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print('\n'.join(lines[:120]))
    print(f'\nRapor: {target}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
