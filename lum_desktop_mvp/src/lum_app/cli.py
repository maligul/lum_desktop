from __future__ import annotations

import argparse
import csv
import getpass
import json
import os
from pathlib import Path

from lum_app.api.auth import Credentials, TgtProvider
from lum_app.api.client import ApiClient
from lum_app.config import AppConfig, load_config
from lum_app.etl.approved_meter import ApprovedMeterPipeline
from lum_app.etl.hourly import HourlyDetailPipeline
from lum_app.etl.monthly import MonthlySummaryPipeline
from lum_app.paths import RootLayout


def credentials_from_environment_or_prompt(config: AppConfig) -> Credentials:
    username = os.environ.get(config.auth.username_env) or input("EPYS kullanıcı adı: ").strip()
    password = os.environ.get(config.auth.password_env) or getpass.getpass("EPYS parola: ")
    return Credentials(username=username, password=password)


def progress(done: int, total: int, message: str) -> None:
    prefix = f"[{done:,}/{total:,}]" if total else "[hazırlanıyor]"
    print(prefix, message, flush=True)


def _read_meter_pairs(path: Path) -> list[tuple[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        pairs: list[tuple[str, str]] = []
        for row in reader:
            mrc = row.get("meterReadingCompanyId", "").strip()
            eic = (row.get("uniqueId/eic") or row.get("uniqueId") or row.get("eic") or "").strip()
            if mrc and eic:
                pairs.append((mrc, eic))
        return pairs


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lum-etl", description="LÜM ETL komut satırı")
    parser.add_argument("--config", help="config.toml yolu")
    subparsers = parser.add_subparsers(dest="command", required=True)

    monthly = subparsers.add_parser("monthly", help="LÜM özet verilerini çek")
    monthly.add_argument("--period", required=True, help="YYYY-AA")
    monthly.add_argument("--resume-run-id")

    meter = subparsers.add_parser("approved-meter", help="Onaylı sayaç verilerini çek")
    meter.add_argument("--period", required=True, help="YYYY-AA")
    meter.add_argument(
        "--meter-pairs-file",
        type=Path,
        help="Opsiyonel CSV: meterReadingCompanyId ve uniqueId/eic sütunları",
    )
    meter.add_argument("--resume-run-id")

    hourly = subparsers.add_parser("hourly", help="Saatlik detay verilerini çek")
    hourly.add_argument("--period", required=True, help="YYYY-AA")
    hourly.add_argument(
        "--datasets",
        nargs="+",
        choices=("production", "consumption", "irregularity"),
        default=("production", "consumption"),
    )
    hourly.add_argument("--refresh-mode", choices=("missing", "full"), default="missing")
    hourly.add_argument("--resume-run-id")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    config = load_config(args.config)
    layout = RootLayout(config.common_root)
    layout.ensure()
    credentials = credentials_from_environment_or_prompt(config)
    provider = TgtProvider(config.auth, config.http, credentials)
    client = ApiClient(config.http, provider)

    if args.command == "monthly":
        result = MonthlySummaryPipeline(config, layout, client).run(
            args.period, resume_run_id=args.resume_run_id, progress=progress
        )
    elif args.command == "approved-meter":
        meter_pairs = _read_meter_pairs(args.meter_pairs_file) if args.meter_pairs_file else None
        result = ApprovedMeterPipeline(config, layout, client).run(
            args.period,
            meter_pairs=meter_pairs,
            resume_run_id=args.resume_run_id,
            progress=progress,
        )
    else:
        result = HourlyDetailPipeline(config, layout, client).run(
            args.period,
            datasets=args.datasets,
            refresh_mode=args.refresh_mode,
            resume_run_id=args.resume_run_id,
            progress=progress,
        )
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
