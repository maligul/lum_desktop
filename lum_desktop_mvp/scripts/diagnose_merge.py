"""Diagnose existing LUM summary/meter parquet joins without EPYS/CAS access."""
from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from lum_app.config import load_config  # noqa: E402
from lum_app.errors import ConfigurationError, DatasetNotFoundError  # noqa: E402
from lum_app.storage.merge_diagnostics import run_merge_diagnostic  # noqa: E402
from lum_app.storage.report_locations import diagnostic_report_location_lines  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description='LÜM özet ve onaylı sayaç eşleşmesini salt okunur, çevrimdışı teşhis eder.'
    )
    parser.add_argument('--config', default='config.toml', help='Yerel config.toml yolu')
    parser.add_argument('--period', required=True, help='Dönem, örn. 2026-08')
    parser.add_argument('--dataset', choices=('production', 'consumption', 'irregularity'),
                        required=True, help='LÜM özet veri türü')
    parser.add_argument('--summary-run-id', required=True, help='LÜM özet çekiminin teknik Run ID')
    parser.add_argument('--meter-run-id', required=True, help='Onaylı sayaç çekiminin teknik Run ID')
    parser.add_argument('--output-dir', type=Path, default=None, help='Yerel rapor klasörü')
    parser.add_argument('--sample-size', type=int, default=30, help='CSV örnek adedi: 20-50')
    parser.add_argument('--unmasked-sample', action='store_true',
                        help='UYARI: examples.csv dosyasına tam kimlikleri yazar, paylaşmayın')
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
        paths = run_merge_diagnostic(
            config,
            period=args.period, dataset=args.dataset,
            summary_run_id=args.summary_run_id, meter_run_id=args.meter_run_id,
            output_root=args.output_dir, sample_size=args.sample_size,
            mask_sample=not args.unmasked_sample,
        )
        import json
        payload = json.loads(paths['summary'].read_text(encoding='utf-8'))
        baseline = payload['baseline']
        print('Teşhis tamamlandı (EPYS/CAS isteği yapılmadı).')
        for location in diagnostic_report_location_lines(paths):
            print(location)
        print(f'Özet satırı: {baseline["summary_rows"]:,} | '
              f'Eşleşmeyen: {baseline["unmatched_summary_rows"]:,}')
        if args.unmasked_sample:
            print('UYARI: CSV örnek tam kimlik içerir; kuruluş dışına paylaşmayın.')
        else:
            print('Paylaşım için summary.json ve maskeli examples.csv dosyalarını kullanın.')
        return 0
    except (ConfigurationError, DatasetNotFoundError, OSError, ValueError) as exc:
        print(f'Hata: {exc}', file=sys.stderr)
        return 2
    except Exception as exc:
        # E0 failures must not claim success or echo credentials / raw identifiers.
        print(f'Hata: tanılama tamamlanamadı ({type(exc).__name__}).', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
