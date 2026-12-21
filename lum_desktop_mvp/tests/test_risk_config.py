"""v0.1.49 T1: optional [risk] settings."""
from pathlib import Path

import pytest

from lum_app.config import AppConfig, RiskConfig, load_config, validate_config
from lum_app.errors import ConfigurationError

ROOT = Path(__file__).resolve().parents[1]


def _write(tmp_path, text):
    path = tmp_path / 'config.toml'
    path.write_text(f"[paths]\ncommon_root_dir = '{tmp_path.as_posix()}'\n" + text, encoding='utf-8')
    return path


def test_defaults_without_section(tmp_path):
    config = load_config(_write(tmp_path, ''))
    assert config.risk == RiskConfig()
    assert config.risk.solar_source_types == ['Güneş']
    assert config.risk.night_hours == [22, 23, 0, 1, 2, 3, 4]
    assert config.risk.weights == {'K1': 3.0, 'K2': 2.0, 'K3': 2.0, 'K4': 2.0, 'K7': 1.0, 'K8': 1.0}


def test_reads_section(tmp_path):
    config = load_config(_write(tmp_path, "[risk]\nmin_peers = 5\nsolar_source_types = ['Güneş', 'GES']\n"
                                          "[risk.weights]\nK1 = 5\n"))
    assert config.risk.min_peers == 5 and config.risk.solar_source_types == ['Güneş', 'GES']
    assert config.risk.weights['K1'] == 5.0 and config.risk.weights['K2'] == 2.0


@pytest.mark.parametrize('changes, message', [
    ({'night_hours': [25]}, 'night_hours 0–23'),
    ({'peer_z': 0}, 'peer_z sıfırdan büyük'),
    ({'levels': [60, 30, 80]}, 'levels artan'),
    ({'weights': {'K9': 1}}, 'Bilinmeyen kontrol: K9'),
    ({'weights': {'K1': -1}}, 'ağırlık negatif'),
])
def test_validation_messages(changes, message):
    config = AppConfig()
    for key, value in changes.items():
        setattr(config.risk, key, value)
    with pytest.raises(ConfigurationError, match=message):
        validate_config(config)


def test_example_config_parses(tmp_path):
    text = (ROOT / 'config.example.toml').read_text(encoding='utf-8')
    path = tmp_path / 'config.toml'
    path.write_text(text, encoding='utf-8')
    config = load_config(path)
    assert config.risk.min_hours == 500
