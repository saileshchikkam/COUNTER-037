"""Windowed entry point bundled by the Windows release build."""

from argparse import ArgumentParser
import ctypes
import os
from pathlib import Path
import sqlite3
import sys

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication, QMessageBox

from counter.branding import edition_name
from counter.desktop_store import checked_database, configured_root, install_store, prepare_upgrade, register, validate_root
from counter.domain import require
from counter.operating import CANDIDATE, PRODUCTION
from counter.web import DIST, serve
from counter.web_desktop import release_desktop


def main():
    for key in ('QTWEBENGINE_DISABLE_SANDBOX', 'QTWEBENGINE_REMOTE_DEBUGGING', 'QTWEBENGINE_CHROMIUM_FLAGS'):
        os.environ.pop(key, None)
    parser = ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--worker', type=Path)
    mode.add_argument('--setup-store', type=Path)
    mode.add_argument('--install-data', type=Path)
    parser.add_argument('--install-mode', choices=('fresh', 'reconnect', 'restore'))
    parser.add_argument('--backup-folder', type=Path)
    parser.add_argument('--install-error', type=Path)
    mode.add_argument('--prepare-upgrade', action='store_true')
    parser.add_argument('--production', action='store_true')
    args = parser.parse_args()
    brand = edition_name()
    mode_file = Path(sys.executable).parent / 'store-mode.txt'
    use_installed_mode = not (args.worker or args.install_data or args.setup_store)
    production = args.production or bool(brand) or (
        use_installed_mode and mode_file.is_file() and mode_file.read_text(encoding='ascii').strip() == PRODUCTION)
    environment = PRODUCTION if production else CANDIDATE
    if args.worker:
        root = validate_root(args.worker, Path(sys.executable).parent)
        require(configured_root(environment) == root, 'The local engine needs its registered data folder.')
        token = os.environ.pop('COUNTER_DESKTOP_TOKEN', '')
        channel = os.environ.pop('COUNTER_DESKTOP_CHANNEL', '')
        require(len(token) == 64 and channel.startswith('COUNTER-037-worker-'),
                'Open the local engine through the desktop application.')
        serve(0, checked_database(root, environment), desktop=(root, token.encode('ascii'), channel), mode=environment)
        return 0

    if args.install_data:
        app = QCoreApplication([sys.argv[0]])
        try:
            require(args.install_mode and
                    (args.install_mode == 'restore') == (args.backup_folder is not None),
                    'Choose a valid release-candidate installation option.')
            install_store(args.install_data, args.install_mode, mode=environment, backup=args.backup_folder)
        except (OSError, ValueError, sqlite3.Error) as error:
            if args.install_error:
                message = str(error) if isinstance(error, ValueError) else 'Check folder permissions and the selected database or backup.'
                args.install_error.write_text(message, encoding='utf-8')
            return 1
        return 0

    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('COUNTER-037.Personalized' if brand else 'COUNTER-037.GSTBillingStudio')
    app = QApplication([sys.argv[0]])
    app.setApplicationName(brand or 'COUNTER-037')
    try:
        if args.setup_store:
            register(args.setup_store, environment)
            return 0
        root = configured_root(environment)
        require(root, 'Choose the data folder for this store environment before opening it.')
        validate_root(root, Path(sys.executable).parent)
        if args.prepare_upgrade:
            prepare_upgrade(root, environment, legacy=not production)
            return 0
        require((DIST / 'index.html').is_file(), 'The installed frontend is missing. Reinstall from the verified installer.')
        mutex_api = ctypes.windll.kernel32
        mutex_api.CreateMutexW.restype = ctypes.c_void_p
        mutex = mutex_api.CreateMutexW(None, False, ctypes.c_wchar_p(r'Local\COUNTER-037-Personalized' if brand else r'Local\COUNTER-037-ReleaseCandidate'))
        require(mutex, 'Could not register the running desktop application with Windows.')
        try:
            return release_desktop(app, checked_database(root, environment), root, production=production)
        finally:
            mutex_api.CloseHandle(ctypes.c_void_p(mutex))
    except (OSError, ValueError, sqlite3.Error) as error:
        if not (args.setup_store or args.prepare_upgrade):
            message = str(error) if isinstance(error, ValueError) else 'Check that the registered data folder is present and writable.'
            QMessageBox.critical(None, 'COUNTER-037 could not open', message)
        return 1


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(0)
    except (OSError, ValueError, sqlite3.Error):
        raise SystemExit(1)
