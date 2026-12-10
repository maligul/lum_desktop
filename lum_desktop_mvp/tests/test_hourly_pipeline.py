from pathlib import Path
from typing import Any

import lum_app.etl.hourly as hourly_module
from lum_app.config import AppConfig
from lum_app.etl.hourly import HourlyDetailPipeline
from lum_app.etl.run_store import RunStore
from lum_app.paths import RootLayout


class FakeHourlyClient:
    def post_all_pages(
        self,
        url: str,
        payload: dict[str, Any],
        *,
        page_size: int,
        max_pages: int = 10000,
    ) -> list[dict[str, Any]]:
        source_id = payload["id"]
        return [{"detailId": source_id, "hour": 1, "value": 10}]


def test_hourly_pipeline_uses_dedicated_concurrency_settings(
    tmp_path: Path, monkeypatch
) -> None:
    config = AppConfig()
    config.paths.common_root_dir = str(tmp_path / "common")
    config.auth.cas_url = "https://cas.example.test"
    config.services.hourly_production_url = "hourly-production"
    config.etl.hourly_max_workers = 7
    config.etl.hourly_pending_factor = 9
    config.etl.hourly_write_queue_size = 2
    config.etl.hourly_checkpoint_every = 20
    layout = RootLayout(config.common_root)
    layout.ensure()

    summary = RunStore(layout, "monthly_summary", "2026-08")
    summary.commit_batch(
        {"production": [{"id": value} for value in range(25)]},
        [{"dataset": "production", "source_id": "summary", "status": "success"}],
        batch_name="summary",
    )
    summary.finish()

    observed: dict[str, int] = {}
    original = hourly_module.bounded_parallel_map

    def recording_map(function, items, *, max_workers, pending_factor=3, **_scheduler_extras):  # on_idle (v0.1.44)
        observed["max_workers"] = max_workers
        observed["pending_factor"] = pending_factor
        yield from original(
            function,
            items,
            max_workers=max_workers,
            pending_factor=pending_factor,
        )

    monkeypatch.setattr(hourly_module, "bounded_parallel_map", recording_map)
    messages: list[str] = []
    manifest = HourlyDetailPipeline(
        config, layout, FakeHourlyClient()  # type: ignore[arg-type]
    ).run(
        "2026-08",
        datasets=("production",),
        refresh_mode="full",
        progress=lambda _done, _total, message: messages.append(message),
    )

    assert manifest["status"] == "success"
    assert observed == {"max_workers": 7, "pending_factor": 9}
    assert manifest["datasets"]["production"]["rows"] == 25
    assert any("25 satır" in message for message in messages)
    assert any("ID/sn" in message and "yazma kuyruğu" in message for message in messages)
