"""Package metadata must stay in sync even when the release number changes."""
from pathlib import Path
import re
import tomllib

import lum_app


def test_package_version_matches_python_module_and_is_a_release():
    pyproject = tomllib.loads(
        (Path(__file__).resolve().parents[1] / 'pyproject.toml').read_text(encoding='utf-8')
    )
    package_version = pyproject['project']['version']
    assert package_version == lum_app.__version__
    assert re.fullmatch(r'\d+\.\d+\.\d+(?:\.post\d+)?', package_version)
