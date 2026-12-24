from __future__ import annotations

import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import PyInstaller.__main__

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RELEASE_ROOT = PROJECT_ROOT / "release"
TARGET = RELEASE_ROOT / "LUMDesktop"


def project_version() -> str:
    with (PROJECT_ROOT / "pyproject.toml").open("rb") as handle:
        return str(tomllib.load(handle)["project"]["version"])


def self_check() -> bool:
    """24.12: run the built EXE once with --self-check; a library PyInstaller missed shows here."""
    executable = TARGET / ("LUMDesktop.exe" if sys.platform == "win32" else "LUMDesktop")
    report = TARGET / "self_check.txt"
    try:
        code = subprocess.run([str(executable), "--self-check", f"--self-check-report={report}"],
                              timeout=600, capture_output=True).returncode
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"Öz denetim çalıştırılamadı: {exc}")
        return False
    text = report.read_text(encoding="utf-8") if report.is_file() else "(rapor yazılmadı)"
    print(text)
    report.unlink(missing_ok=True)                    # not shipped in the zip
    if code != 0:
        print("EXE öz denetimi BAŞARISIZ — paket oluşturulmadı. Ayrıntı yukarıda.")
    return code == 0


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
    for name in ("config.example.toml", "README.md", "EXE_DAGITIM_REHBERI.md"):
        if (PROJECT_ROOT / name).is_file():           # 24.12: a deleted guide stopped the build here
            shutil.copy2(PROJECT_ROOT / name, TARGET / name)
    if not self_check():
        raise SystemExit(1)
    archive_base = RELEASE_ROOT / f"LUMDesktop-v{project_version()}-windows-x64"
    archive = Path(shutil.make_archive(str(archive_base), "zip", RELEASE_ROOT, TARGET.name))
    print(f"Oluşturuldu: {TARGET}")
    print(f"Dağıtım paketi: {archive}")


if __name__ == "__main__":
    main()
