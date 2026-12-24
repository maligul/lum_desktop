from __future__ import annotations

import argparse
import sys

from PySide6.QtWidgets import QApplication, QMessageBox

from lum_app.config import load_config
from lum_app.desktop.main_window import MainWindow
from lum_app.paths import RootLayout


def main() -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--config")
    parser.add_argument("--self-check", action="store_true")      # 24.12: packaged build check
    parser.add_argument("--self-check-report")
    args, qt_args = parser.parse_known_args()
    if args.self_check:
        from lum_app.selfcheck import run_self_check
        return run_self_check(args.self_check_report)
    app = QApplication([sys.argv[0], *qt_args])
    app.setApplicationName("LÜM Desktop")
    app.setOrganizationName("LÜM Birimi")
    try:
        config = load_config(args.config)
        layout = RootLayout(config.common_root)
        from lum_app.storage.mirror import configure_mirror
        configure_mirror(config)
        layout.ensure()
        window = MainWindow(config, layout)
        window.show()
        return app.exec()
    except Exception as exc:
        QMessageBox.critical(None, "LÜM Desktop Başlatılamadı", str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
