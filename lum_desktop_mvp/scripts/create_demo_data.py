from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from lum_app.etl.approved_meter import enrich_approved_meter_record
from lum_app.etl.meter_normalize import normalize_approved_meter_frame
from lum_app.etl.run_store import RunStore
from lum_app.paths import RootLayout


def main() -> None:
    parser = argparse.ArgumentParser(description="LÜM Desktop demo verisi üret")
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--period", default="2026-08")
    args = parser.parse_args()
    layout = RootLayout(args.root)
    layout.ensure()

    monthly = RunStore(layout, "monthly_summary", args.period, parameters={"demo": True})
    monthly.commit_batch(
        {
            "tax_groups": [
                {"facilityGroupDetailId": 101, "taxNo": "1111111111", "groupNo": 1},
                {"facilityGroupDetailId": 102, "taxNo": "2222222222", "groupNo": 1},
            ],
            "production": [
                {
                    "_lum_source_id": "101",
                    "id": 9001,
                    "taxNo": "1111111111",
                    "groupNo": 1,
                    "meterReadingCompanyId": 7,
                    "uniqueId": "40Z000116579036D",
                    "meterId": 116579036,
                    "production": 200.0,
                    "organizationName": "Demo Üretim AŞ",
                }
            ],
            "consumption": [
                {
                    "_lum_source_id": "102",
                    "id": 9002,
                    "taxNo": "2222222222",
                    "groupNo": 1,
                    "meterReadingCompanyId": 7,
                    "eic": "40Z000116579037E",
                    "meterId": 116579037,
                    "consumption": 100.0,
                    "organizationName": "Demo Tüketim AŞ",
                }
            ],
            "irregularity": [
                {
                    "_lum_source_id": "101",
                    "id": 9003,
                    "taxNo": "1111111111",
                    "groupNo": 1,
                    "irregularityType": "DEMO",
                }
            ],
        },
        [
            {"dataset": "tax_groups", "source_id": "__period__", "status": "success"},
            {"dataset": "production", "source_id": "101", "status": "success"},
            {"dataset": "consumption", "source_id": "102", "status": "success"},
            {"dataset": "irregularity", "source_id": "101", "status": "success"},
        ],
        batch_name="demo",
    )
    monthly.finish()

    raw_meter_rows = [
        enrich_approved_meter_record(
            {
                "_lum_source_id": str(meter_id),
                "meterId": meter_id,
                "version": args.period,
                "effectiveDateStart": f"{args.period}-01T00:00:00+03:00",
                "effectiveDateEnd": f"{args.period}-31T23:59:59+03:00",
                "supply": supply,
                "withdrawal": withdrawal,
                "lossesSupply": supply * 1.01,
                "lossesWithdrawal": withdrawal * 1.01,
                "organization": {"id": org_id, "name": org_name},
                "meterReadingCompany": {"id": 7, "name": "Demo Sayaç Okuyan Kurum"},
                "readingType": {"key": "AUTO", "value": "Otomatik"},
                "usageType": {"key": usage_key, "value": usage_name},
            }
        )
        for meter_id, supply, withdrawal, org_id, org_name, usage_key, usage_name in (
            (116579036, 200.0, 0.0, 501, "Demo Üretim AŞ", "GEN", "Üretim"),
            (116579037, 0.0, 100.0, 502, "Demo Tüketim AŞ", "CON", "Tüketim"),
        )
    ]
    normalized = normalize_approved_meter_frame(pd.DataFrame(raw_meter_rows))
    normalized_rows = normalized.astype(object).where(pd.notna(normalized), None).to_dict("records")
    meter = RunStore(layout, "approved_meter", args.period, parameters={"demo": True})
    meter.commit_batch(
        {
            "approved_meter": raw_meter_rows,
            "approved_meter_normalized": normalized_rows,
        },
        [
            {"dataset": "approved_meter", "source_id": "demo", "status": "success"},
            {
                "dataset": "approved_meter_normalized",
                "source_id": "partition=demo",
                "status": "success",
            },
        ],
        batch_name="demo",
    )
    meter.finish()

    hourly = RunStore(layout, "hourly_detail", args.period, parameters={"demo": True})
    production_rows = [
        {
            "_lum_source_id": "9001",
            "_lum_parent_detail_id": 9001,
            "date": f"{args.period}-01",
            "hour": hour,
            "production": value,
        }
        for hour, value in ((0, 10.0), (1, 12.5), (2, 11.0))
    ]
    consumption_rows = [
        {
            "_lum_source_id": "9002",
            "_lum_parent_detail_id": 9002,
            "date": f"{args.period}-01",
            "hour": hour,
            "consumption": value,
        }
        for hour, value in ((0, 5.0), (1, 6.0), (2, 4.5))
    ]
    hourly.commit_batch(
        {"production": production_rows, "consumption": consumption_rows},
        [
            {"dataset": "production", "source_id": "9001", "status": "success"},
            {"dataset": "consumption", "source_id": "9002", "status": "success"},
        ],
        batch_name="demo",
    )
    hourly.finish()
    print(f"Demo verisi oluşturuldu: {layout.root}")


if __name__ == "__main__":
    main()
