"""Compare local approved-meter rows with hourly request payloads; no API calls."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from lum_app.config import load_config
from lum_app.etl.approved_meter_hourly import (
    ApprovedMeterHourlyPipeline,
    ApprovedMeterPhaseHourlyPipeline,
)
from lum_app.paths import RootLayout


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config.toml")
    parser.add_argument("--period", required=True, help="Kaynak çekim dönemi: YYYY-AA")
    parser.add_argument("--route", choices=("other", "phase", "both"), default="both")
    parser.add_argument("meter_ids", nargs="+", type=int)
    args = parser.parse_args()

    config = load_config(args.config)
    wanted = set(args.meter_ids)
    found = set()
    routes = (("other", ApprovedMeterHourlyPipeline),
              ("phase", ApprovedMeterPhaseHourlyPipeline))
    for route, pipeline_type in routes:
        if args.route not in ("both", route):
            continue
        pipeline = pipeline_type(config, RootLayout(config.common_root), None)
        keys = pipeline._source_ids(args.period, "meter_hourly")
        print(f"{route} kaynak onaylı sayaç run_id:", pipeline.source_run_id)
        for source_id in keys:
            period, version, meter_id = json.loads(source_id)
            if meter_id in wanted:
                found.add(meter_id)
                print(json.dumps({"route": route, "source_run_id": pipeline.source_run_id,
                                  "period": period, "version": version,
                                  "meterId": meter_id}, ensure_ascii=False))
    for meter_id in sorted(wanted - found):
        print(f"Kaynak ham onaylı sayaç verisinde meterId={meter_id} bulunamadı.")


if __name__ == "__main__":
    main()
