from pathlib import Path

from lum_app.config import load_config


def test_load_config_and_root_override(tmp_path: Path, monkeypatch) -> None:
    config_path = tmp_path / "config.toml"
    config_path.write_text(
        """
[paths]
common_root_dir = 'C:\\LUM'

[auth]
cas_url = 'https://cas.example.test'

[http]

[services]

[columns]

[etl]
max_workers = 3

[desktop]
page_size = 250
""",
        encoding="utf-8",
    )
    config = load_config(config_path)
    assert config.etl.max_workers == 3
    assert config.desktop.page_size == 250
    monkeypatch.setenv("LUM_COMMON_ROOT_DIR", str(tmp_path / "override"))
    assert config.common_root == tmp_path / "override"
