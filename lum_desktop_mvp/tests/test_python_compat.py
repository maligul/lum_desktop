import tomllib
from pathlib import Path


def test_python_314_dependency_markers() -> None:
    project_root = Path(__file__).resolve().parents[1]
    with (project_root / "pyproject.toml").open("rb") as handle:
        project = tomllib.load(handle)["project"]

    assert project["requires-python"] == ">=3.12,<3.15"
    dependencies = set(project["dependencies"])
    assert "numpy>=2.4,<3; python_version >= '3.14'" in dependencies
    assert "pandas>=2.3.3,<4; python_version >= '3.14'" in dependencies
    assert "pyarrow>=24,<26; python_version >= '3.14'" in dependencies
