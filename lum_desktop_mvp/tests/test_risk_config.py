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
    assert config.risk.weights == {'K1': 3.0, 'K2': 2.0, 'K3': 2.0, 'K4': 2.0, 'K5': 3.0, 'K6': 2.0,
                                   'K7': 1.0, 'K8': 1.0, 'K9': 2.0, 'K10': 2.0}


def test_reads_section(tmp_path):
    config = load_config(_write(tmp_path, "[risk]\nmin_peers = 5\nsolar_source_types = ['Güneş', 'GES']\n"
                                          "[risk.weights]\nK1 = 5\n"))
    assert config.risk.min_peers == 5 and config.risk.solar_source_types == ['Güneş', 'GES']
    assert config.risk.weights['K1'] == 5.0 and config.risk.weights['K2'] == 2.0


@pytest.mark.parametrize('changes, message', [
    ({'night_hours': [25]}, 'night_hours 0–23'),
    ({'peer_z': 0}, 'peer_z sıfırdan büyük'),
    ({'levels': [60, 30, 80]}, 'levels artan'),
    ({'weights': {'K11': 1}}, 'Bilinmeyen kontrol: K11'),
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


def test_old_region_columns_config_still_read(tmp_path):
    """22.12: `region_columns` gave way to `city_column`; an old key keeps working (last = city)."""
    assert RiskConfig().city_column == 'city.value'
    config = load_config(_write(tmp_path, "[risk]\nregion_columns = ['region', 'sehir']\n"))
    assert config.risk.city_column == 'sehir'
    config = load_config(_write(tmp_path, "[risk]\ncity_column = 'il'\n"))
    assert config.risk.city_column == 'il'


def test_example_uses_city_column():
    text = (ROOT / 'config.example.toml').read_text(encoding='utf-8')
    assert "city_column = 'city.value'" in text and 'region_columns' not in text


def test_new_defaults():
    """v0.1.51 T1: K5 (usulsüzlük benzerliği) and K6 (Isolation Forest) settings."""
    risk = RiskConfig()
    assert risk.if_contamination == 0.02 and risk.if_min_rows == 200
    assert risk.if_features == ['cv', 'zero_hour_ratio', 'night_share', 'capacity_factor', 'per_kw_avg',
                                'peak_to_power', 'mom_ratio']
    assert (risk.k5_before_months, risk.k5_min_signatures, risk.k5_neighbors) == (3, 5, 5)
    assert risk.k5_similarity_min == 0.8


@pytest.mark.parametrize('text, message', [
    ('if_contamination = 0.6', 'if_contamination'),
    ('if_contamination = 0', 'if_contamination'),
    ('if_min_rows = 5', 'if_min_rows'),
    ("if_features = ['cv', 'yok']", 'if_features'),
    ('k5_before_months = 0', 'k5_before_months'),
    ('k5_min_signatures = 1', 'k5_min_signatures'),
    ('k5_neighbors = 0', 'k5_neighbors'),
    ('k5_similarity_min = 1.0', 'k5_similarity_min'),
])
def test_validation_new_fields(tmp_path, text, message):
    with pytest.raises(ConfigurationError, match=message):
        validate_config(load_config(_write(tmp_path, f'[risk]\n{text}\n')))


def test_build_script_mentions_sklearn():
    build = (ROOT / 'scripts' / 'build_windows.py').read_text(encoding='utf-8')
    assert '--collect-submodules=sklearn' in build and '--hidden-import=openpyxl' in build
    deps = (ROOT / 'pyproject.toml').read_text(encoding='utf-8').split('[project.optional-dependencies]')[0]
    assert 'scikit-learn' in deps and 'openpyxl' in deps


def test_power_defaults_and_validation(tmp_path):
    """v0.1.52 K9: LÜM is clipped at the power; Ekran 5 is raw."""
    risk = RiskConfig()
    assert (risk.power_over_tolerance, risk.power_cap_tolerance) == (0.02, 0.005)
    assert (risk.k9_over_hours, risk.k9_cap_hours) == (3, 10)
    for text in ('power_over_tolerance = 0.6', 'power_cap_tolerance = -0.1', 'k9_over_hours = 0',
                 'k9_cap_hours = 0'):
        with pytest.raises(ConfigurationError, match=text.split(' ')[0]):
            validate_config(load_config(_write(tmp_path, f'[risk]\n{text}\n')))
