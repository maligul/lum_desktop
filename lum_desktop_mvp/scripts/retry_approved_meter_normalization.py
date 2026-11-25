"""Repair only the normalized view of an existing partial approved-meter run.

No EPYS/CAS requests are made. Without --execute, this is strictly read-only.
Execute only after verifying the same code on an isolated TEST common root.
"""
from __future__ import annotations

import argparse
import sys
from datetime import timedelta
from pathlib import Path
from time import monotonic

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from lum_app.atomic import FileLock, read_json
from lum_app.config import load_config
from lum_app.etl.approved_meter import ApprovedMeterPipeline
from lum_app.etl.meter_output_paths import normalized_partition_target
from lum_app.etl.run_store import RunStore
from lum_app.paths import RootLayout, normalize_period
from lum_app.storage.trash_inventory import valid_run_id


def _check_run(layout: RootLayout, period: str, run_id: str) -> dict:
    """Validate the selected on-disk run without modifying it."""
    valid_run_id(run_id)
    manifest = read_json(layout.run_manifest_path(run_id))
    if (manifest.get('run_id') != run_id or manifest.get('group') != 'approved_meter' or
            manifest.get('period') != period):
        raise ValueError('Run ID / dönem / veri grubu uyuşmuyor.')
    if manifest.get('status') != 'partial' or not manifest.get('finished_at'):
        raise ValueError('Sadece tamamlanmış partial onaylı sayaç çekimleri onarılabilir.')
    source = manifest.get('datasets', {}).get('approved_meter', {})
    if not source.get('files') or int(source.get('rows', 0)) <= 0:
        raise ValueError('Bu Run ID içinde normalizasyona uygun ham sayaç dosyası yok.')
    if not isinstance(manifest.get('parameters', {}), dict):
        raise ValueError('Run parametreleri geçersiz.')
    # Only fix a missing/failed normalization; never overwrite a healthy view.
    if (manifest.get('derived_generations', {})
            .get('approved_meter_normalized', {}).get('generation') and
            manifest.get('datasets', {}).get('approved_meter_normalized', {}).get('files')):
        raise ValueError('Bu Run ID için zaten yayımlanmış bir normalizasyon var.')
    return manifest


def _print_preview(layout: RootLayout, period: str, run_id: str, manifest: dict) -> None:
    raw = manifest['datasets']['approved_meter']
    run_dir = layout.run_data_dir('approved_meter', period, run_id)
    future = normalized_partition_target(run_dir, 'a' * 32, 0)
    print('Run ID:', run_id, '| dönem:', period, '| durum:', manifest['status'])
    print('Ham sayaç satırı:', int(raw['rows']), '| ham Parquet dosyası:', len(raw['files']))
    print('Yeni normalize dosya yolu uzunluğu:', len(str(future)), 'karakter')
    print('EPYS/CAS isteği: YOK. Var olan ham veri dosyaları korunacak.')


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', default='config.toml')
    parser.add_argument('--period', required=True)
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--execute', action='store_true', help='Run ID üzerinde yeni normalize nesli yayımla')
    args = parser.parse_args(argv)
    period = normalize_period(args.period)
    config = load_config(args.config)
    layout = RootLayout(config.common_root)
    manifest = _check_run(layout, period, args.run_id)
    _print_preview(layout, period, args.run_id, manifest)
    if not args.execute:
        print('ÖNİZLEME: ortak dosyalarda hiçbir değişiklik yapılmadı.')
        return 0

    started = monotonic()
    lock_path = layout.locks / f'approved_meter_{period}.lock'
    with FileLock(lock_path, timedelta(hours=config.etl.lock_stale_hours)):
        # A different process may have changed the manifest while waiting for
        # the lock; validate it again before setting status to running.
        current = _check_run(layout, period, args.run_id)
        if (current.get('started_at'), current.get('finished_at')) != (
            manifest.get('started_at'), manifest.get('finished_at')
        ):
            raise ValueError('Manifest değişmiş; yeniden önizleme yapın.')
        store = RunStore(layout, 'approved_meter', period,
                         parameters=current.get('parameters', {}), run_id=args.run_id)
        original_raw = current['datasets']['approved_meter']
        refreshed_raw = store.manifest.get('datasets', {}).get('approved_meter', {})
        if (set(refreshed_raw.get('files', [])) != set(original_raw.get('files', [])) or
                int(refreshed_raw.get('rows', -1)) != int(original_raw['rows'])):
            raise ValueError('Ham dosya manifestiyle batch kayıtları uyuşmuyor; onarım reddedildi.')
        outcomes = store._latest_outcomes
        if not any(dataset == 'normalization_errors' and outcome.get('status') == 'error'
                   for (dataset, _key), outcome in outcomes.items()):
            raise ValueError('Bu Run ID için doğrulanmış bir normalizasyon aşaması hatası yok.')
        if any(dataset == 'approved_meter' and outcome.get('status') in {'error', 'partial'}
               for (dataset, _key), outcome in outcomes.items()):
            raise ValueError('Ham EPYS isteklerinde çözülmemiş hata var; yalnız normalizasyon onarılamaz.')
        store.begin_resume(expected_group='approved_meter', expected_period=period,
                           expected_parameters=current.get('parameters', {}))
        try:
            pipeline = ApprovedMeterPipeline(config, layout, None)
            pipeline._normalize_run(
                store, lambda done, total, message: print(
                    f'[{done}/{total}] {message}', flush=True),
            )
            final = store.finish()
        except BaseException:
            # Preserve the original normalization_errors outcome and the
            # retryable `partial` state when interrupted. Never turn a known
            # partial run into failed just because the repair was interrupted.
            store.finish()
            raise

    normalized = final.get('datasets', {}).get('approved_meter_normalized', {})
    active = final.get('derived_generations', {}).get('approved_meter_normalized', {})
    print('Son durum:', final['status'], '| kalan hata:', final['error_count'])
    print('Normalize satır:', normalized.get('rows', 0), '| geçen saniye:', round(monotonic() - started, 2))
    if not active.get('generation') or not normalized.get('files'):
        print('Normalize veri YAYIMLANMADI. Son durum/hata kayıtlarını inceleyin.')
        return 1
    print('Normalize nesil yayımlandı; aynı Run ID korundu.')
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as exc:
        # Full exception strings may contain UNC paths. Do not echo them to
        # shared logs; use the redacted diagnosis tool for detailed errors.
        print(f'Onarım başlatılamadı: {type(exc).__name__}; winerror='
              f'{getattr(exc, "winerror", "-")}', file=sys.stderr)
        raise SystemExit(2)
