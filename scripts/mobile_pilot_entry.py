"""Portable/installed private edition launcher. This never opens a public or registered store."""
from argparse import ArgumentParser
from contextlib import closing, contextmanager
import ctypes
import os
from pathlib import Path
import sys

from PySide6.QtWidgets import QApplication, QMessageBox

from counter.branding import edition_name
from counter.domain import require
from counter.edition import edition_config, windows_config
from counter.operating import CANDIDATE
from counter.web import DIST, open_environment, serve
from counter.web_desktop import release_desktop
from mobile.phase00.key_link import PROFILE


def pilot_home():
    development_drive = Path('D:/COUNTER-037/Data/Mobile-Pilot')
    return (development_drive if development_drive.is_dir() else Path(os.environ['LOCALAPPDATA'])) / 'counter-phase02-private-pilot'


def guarded_root(root):
    root = root.absolute()
    require(root.name.startswith('counter-phase02-') and root.resolve() == root,
            'Use a dedicated private mobile pilot folder.')
    marker = root / '.counter-phase02-synthetic'
    if root.exists() and not marker.is_file():
        require(not any(root.iterdir()), 'Choose an empty pilot folder. Existing stores must remain separate.')
    root.mkdir(parents=True, exist_ok=True)
    if not marker.exists():
        marker.write_text('Synthetic pilot only\n', encoding='ascii')
    return root


@contextmanager
def upgrade_guard(name):
    """Keep Setup blocked until both the UI and its local financial worker exit."""
    if sys.platform != 'win32':
        yield
        return
    api = ctypes.windll.kernel32
    api.CreateMutexW.restype = ctypes.c_void_p
    mutex = api.CreateMutexW(None, False, ctypes.c_wchar_p('Local\\' + name))
    require(mutex, 'Could not register this running private application with Windows.')
    try:
        yield
    finally:
        api.CloseHandle(ctypes.c_void_p(mutex))

def main():
    for key in ('QTWEBENGINE_DISABLE_SANDBOX', 'QTWEBENGINE_REMOTE_DEBUGGING', 'QTWEBENGINE_CHROMIUM_FLAGS'):
        os.environ.pop(key, None)
    frozen = getattr(sys, 'frozen', False)
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--worker', action='store_true')
    if not frozen:
        parser.add_argument('--dev-root', type=Path, required=True)
        parser.add_argument('--lab', action='store_true')
    args = parser.parse_args()
    root = guarded_root(pilot_home() if frozen else args.dev_root)
    lab = not frozen and args.lab
    edition = edition_config()
    win = windows_config()
    data, documents = root / 'store', root / 'COUNTER-037 Data'
    if args.worker:
        token = os.environ.pop('COUNTER_DESKTOP_TOKEN', '')
        channel = os.environ.pop('COUNTER_DESKTOP_CHANNEL', '')
        require(len(token) == 64 and channel.startswith('COUNTER-037-worker-'),
                'Open the engine from the private desktop launcher.')
        with upgrade_guard(win['mutex']):
            serve(0, data, desktop=(documents, token.encode('ascii'), channel), mode=CANDIDATE,
                  mobile_pilot=True, mobile_lab=lab, edition=edition)
        return 0
    if sys.platform == 'win32':
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(win['aumid'])
    app = QApplication([sys.argv[0]])
    app.setApplicationName(edition_name() or win['appName'])
    try:
        with upgrade_guard(win['mutex']):
            require((DIST / 'index.html').is_file(), 'Build the Billing Studio frontend first.')
            with closing(open_environment(data, CANDIDATE, create=True)) as store:
                if edition.get('seedFixtureProfile') and not store.profile()['name']:
                    store.save_profile(PROFILE)
            arguments = [] if frozen else ['-m', 'scripts.mobile_pilot_entry', '--dev-root', str(root),
                                           *(['--lab'] if lab else [])]
            return release_desktop(app, data, documents, mobile_arguments=arguments)
    except (OSError, ValueError) as error:
        QMessageBox.critical(None, win['appName'], str(error))
        return 1


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(0)
