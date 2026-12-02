from argparse import ArgumentParser
from pathlib import Path
import sys

from PySide6.QtCore import QLockFile, QStandardPaths
from PySide6.QtWidgets import QApplication, QMessageBox

from .storage import Store
from .studio import ERRORS, Studio


def main():
    parser = ArgumentParser(description='COUNTER-037 Billing Studio')
    parser.add_argument('--data-dir', type=Path, help='Use a separate local data directory')
    args = parser.parse_args()
    app = QApplication([sys.argv[0]])
    app.setApplicationName('COUNTER-037')
    app.setStyle('Fusion')
    root = args.data_dir or Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
    try:
        root.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(root / 'studio.lock'))
        if not lock.tryLock(0):
            QMessageBox.warning(None, 'COUNTER-037', 'Billing Studio is already open for this data folder, or the folder is unwritable.')
            return 1
        store = Store(root)
    except ERRORS:
        QMessageBox.critical(None, 'COUNTER-037', 'Could not open the billing data folder. Check access and available disk space.')
        return 1
    try:
        window = Studio(store)
        if app.platformName() == 'windows' and app.primaryScreen():
            bounds = app.primaryScreen().availableGeometry()
            window.resize(min(window.width(), bounds.width() - 20), min(window.height(), bounds.height() - 48))
        window.show()
        return app.exec()
    finally:
        store.close()
        lock.unlock()


if __name__ == '__main__':
    raise SystemExit(main())
