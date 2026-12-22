from __future__ import annotations

import shutil
import tomllib
from pathlib import Path

import PyInstaller.__main__

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RELEASE_ROOT = PROJECT_ROOT / "release"
TARGET = RELEASE_ROOT / "LUMDesktop"


def project_version() -> str:
    with (PROJECT_ROOT / "pyproject.toml").open("rb") as handle:
        return str(tomllib.load(handle)["project"]["version"])


def main() -> None:
    if TARGET.exists():
        raise RuntimeError(
            f"Çıktı zaten mevcut: {TARGET}\n"
            "Mevcut sürümü korumak için klasörü yeniden adlandırın; script otomatik silmez."
        )
    (PROJECT_ROOT / "build" / "pyinstaller").mkdir(parents=True, exist_ok=True)
    RELEASE_ROOT.mkdir(parents=True, exist_ok=True)
    PyInstaller.__main__.run(
        [
            str(PROJECT_ROOT / "scripts" / "run_desktop.py"),
            "--name=LUMDesktop",
            "--onedir",
            "--windowed",
            f"--paths={PROJECT_ROOT / 'src'}",
            f"--distpath={RELEASE_ROOT}",
            f"--workpath={PROJECT_ROOT / 'build' / 'pyinstaller'}",
            f"--specpath={PROJECT_ROOT / 'build'}",
            "--collect-submodules=pyarrow",
            "--hidden-import=pyarrow.parquet",
            "--hidden-import=pandas",
            "--hidden-import=openpyxl",
            "--collect-submodules=sklearn",
            "--collect-data=sklearn",
            "--clean",
        ]
    )
    shutil.copy2(PROJECT_ROOT / "config.example.toml", TARGET / "config.example.toml")
    shutil.copy2(PROJECT_ROOT / "README.md", TARGET / "README.md")
    shutil.copy2(PROJECT_ROOT / "EXE_DAGITIM_REHBERI.md", TARGET / "EXE_DAGITIM_REHBERI.md")
    archive_base = RELEASE_ROOT / f"LUMDesktop-v{project_version()}-windows-x64"
    archive = Path(shutil.make_archive(str(archive_base), "zip", RELEASE_ROOT, TARGET.name))
    print(f"Oluşturuldu: {TARGET}")
    print(f"Dağıtım paketi: {archive}")


if __name__ == "__main__":
    main()
