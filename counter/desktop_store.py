"""Windows release-candidate store registration and upgrade checks."""

from contextlib import closing, contextmanager
import ctypes
from pathlib import Path
import os
import sqlite3
import sys
import winreg

from PySide6.QtCore import QLockFile

from .documents import Documents
from .domain import require
from .storage import SCHEMA, Store
from .operating import CANDIDATE, PRODUCTION, read_environment
from .web import open_environment


KEY = r'Software\COUNTER-037\ReleaseCandidate'
PRODUCTION_KEY = r'Software\COUNTER-037\Production'
VALUE = 'DataDirectory'
ACCESS = winreg.KEY_WOW64_64KEY


def configured_root(mode=CANDIDATE):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, PRODUCTION_KEY if mode == PRODUCTION else KEY, 0,
                           winreg.KEY_READ | ACCESS) as key:
            value, kind = winreg.QueryValueEx(key, VALUE)
    except FileNotFoundError:
        return None
    require(kind == winreg.REG_SZ and value, 'The saved data location is invalid. Contact support before changing it.')
    return Path(value)


def validate_root(root, app_dir=None):
    require(root.is_absolute() and not str(root).startswith(('\\\\', '//')) and root != Path(root.anchor),
            'Choose a dedicated folder on a fixed local drive.')
    drive_type = ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(root.anchor))
    require(drive_type == 3 and root.resolve() == root, 'Choose a fixed local drive without redirected folders.')
    excluded = [Path(os.environ[name]).resolve() for name in ('WINDIR', 'ProgramFiles', 'ProgramFiles(x86)',
                'OneDrive', 'OneDriveCommercial', 'OneDriveConsumer') if os.environ.get(name)]
    excluded.extend(path for path in root.parents if path.name.casefold().startswith('onedrive'))
    if app_dir:
        excluded.append(app_dir.resolve())
    require(all(path not in (root, *root.parents) and root not in path.parents for path in excluded),
            'Choose a dedicated data folder outside Windows, the application files and cloud-synced folders.')
    return root


def checked_database(root, mode=CANDIDATE, *, legacy=False):
    folder = root / 'Store'
    path = folder / 'counter.sqlite3'
    require(path.is_file() and path == path.resolve(),
            'The configured database is missing or redirected. Reconnect it or recover a verified backup before opening the app.')
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        require(read_environment(db, legacy=CANDIDATE if legacy and mode == CANDIDATE else None) == mode,
                'The configured database belongs to a different store environment.')
        require(db.execute('PRAGMA user_version').fetchone() == (SCHEMA,),
                'This release candidate requires a compatible test database. Recover or migrate it separately.')
    return folder


@contextmanager
def exclusive_store(folder):
    lock = QLockFile(str(folder / 'studio.lock'))
    require(lock.tryLock(0), 'Close COUNTER-037 normally before changing its installation.')
    try:
        yield
    finally:
        lock.unlock()


def prepare_upgrade(root, mode=CANDIDATE, *, legacy=False):
    folder = checked_database(root, mode, legacy=legacy)
    with exclusive_store(folder), closing(open_environment(folder, mode, legacy=legacy)) as store:
        snapshot = store.backup(Documents(root).folder('Recovery Copies', create=True))
        Store.validate_backup(snapshot)


def register(root, mode=CANDIDATE):
    validate_root(root, Path(sys.executable).parent)
    previous = configured_root(mode)
    other = configured_root(CANDIDATE if mode == PRODUCTION else PRODUCTION)
    require(other is None or (other != root and other not in root.parents and root not in other.parents),
            'Choose separate folders for production and release-candidate data.')
    require(previous is None or previous == root, 'Keep the configured data location. Use verified recovery to move an existing store.')
    if previous or (root / 'Store' / 'counter.sqlite3').exists():
        prepare_upgrade(root, mode, legacy=previous == root)
    else:
        require(not root.exists() or (root.is_dir() and not any(root.iterdir())),
                'Choose an empty folder or an existing COUNTER-037 release-candidate data folder.')
        folder = Documents(root).folder('Store', create=True)
        with exclusive_store(folder), closing(open_environment(folder, mode, create=True)):
            Documents(root).ensure()
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, PRODUCTION_KEY if mode == PRODUCTION else KEY,
                           0, winreg.KEY_SET_VALUE | ACCESS) as key:
        winreg.SetValueEx(key, VALUE, 0, winreg.REG_SZ, str(root))
