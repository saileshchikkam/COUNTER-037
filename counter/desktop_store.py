"""Windows release-candidate store registration and upgrade checks."""

from contextlib import closing, contextmanager
import ctypes
import json
from pathlib import Path
import os
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import winreg

from PySide6.QtCore import QLockFile

from .branding import edition_name
from .edition import edition_id
from .documents import Documents
from .domain import require
from .storage import SCHEMA, Store
from .operating import CANDIDATE, PRODUCTION, read_environment
from .web import open_environment


KEY = r'Software\COUNTER-037\ReleaseCandidate'
PUBLIC_KEY = r'Software\COUNTER-037\Public'
PRODUCTION_KEY = r'Software\COUNTER-037\Production'
PERSONALIZED_PRODUCTION_KEY = r'Software\COUNTER-037\PersonalizedProduction'
VALUE = 'DataDirectory'


def store_key(mode):
    if mode == CANDIDATE:
        return PUBLIC_KEY if edition_id() == 'public' else KEY
    return PERSONALIZED_PRODUCTION_KEY if edition_name() else PRODUCTION_KEY


ACCESS = winreg.KEY_WOW64_64KEY


def configured_root(mode=CANDIDATE):
    return registered_root(store_key(mode))


def registered_root(registry_key):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, registry_key, 0,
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
        if mode == CANDIDATE and edition_id() == 'public':
            marked = db.execute("SELECT value FROM settings WHERE key='counter_edition'").fetchone()
            require(marked is not None and json.loads(marked[0]) == 'public',
                    'This database is not a registered public edition store. Choose a new public data folder.')
            if db.execute('SELECT 1 FROM invoices LIMIT 1').fetchone():
                witness = root / 'witness' / 'desktop-witness.sqlite3'
                require(witness.is_file() and witness.resolve() == witness,
                        'The public numbering ledger is missing. Use verified linked recovery before opening this store.')
                require((witness.parent / 'witness.crt').is_file() and
                        (witness.parent / 'witness.dpapi').is_file(),
                        'The original desktop identity is missing. Use verified linked recovery.')
                with closing(sqlite3.connect(witness.as_uri() + '?mode=ro', uri=True)) as ledger:
                    require(ledger.execute("SELECT edition FROM link_edition WHERE id=1").fetchone() == ('public',),
                            'The numbering ledger belongs to a different edition.')
                    from .private_recovery import verified_ledger
                    verified_ledger(ledger, db)
        require(db.execute('PRAGMA user_version').fetchone() == (SCHEMA,),
                'This version requires a compatible database. Recover or migrate it separately.')
    return folder


@contextmanager
def upgrade_guard(name):
    """Keep Setup blocked until both the UI and its local financial worker exit."""
    if sys.platform != 'win32':
        yield
        return
    api = ctypes.windll.kernel32
    api.CreateMutexW.restype = ctypes.c_void_p
    mutex = api.CreateMutexW(None, False, ctypes.c_wchar_p('Local\\' + name))
    require(mutex, 'Could not register this running desktop application with Windows.')
    try:
        yield
    finally:
        api.CloseHandle(ctypes.c_void_p(mutex))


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
    previous = configured_root(mode)
    require(previous is None or previous == root, 'Keep the configured data location. Use verified recovery to move an existing store.')
    reconnect = previous is not None or (root / 'Store' / 'counter.sqlite3').exists()
    install_store(root, 'reconnect' if reconnect else 'fresh', mode=mode)


def _current_user_sid():
    advapi = ctypes.WinDLL('advapi32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    advapi.OpenProcessToken.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
    advapi.GetTokenInformation.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32)]
    advapi.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_wchar_p)]
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    token = ctypes.c_void_p()
    require(advapi.OpenProcessToken(kernel.GetCurrentProcess(), 0x0008, ctypes.byref(token)),
            'Could not read the current Windows account identity.')
    try:
        needed = ctypes.c_uint32()
        advapi.GetTokenInformation(token, 1, None, 0, ctypes.byref(needed))
        require(needed.value >= 8, 'Could not query the current Windows account identity.')
        buf = ctypes.create_string_buffer(needed.value)
        require(advapi.GetTokenInformation(token, 1, buf, needed.value, ctypes.byref(needed)),
                'Could not read the current Windows account SID.')
        sid_ptr = ctypes.c_void_p.from_buffer_copy(buf.raw[:ctypes.sizeof(ctypes.c_void_p)])
        sid_str = ctypes.c_wchar_p()
        require(advapi.ConvertSidToStringSidW(sid_ptr, ctypes.byref(sid_str)),
                'Could not format the current Windows account SID.')
        try:
            return sid_str.value
        finally:
            kernel.LocalFree(sid_str)
    finally:
        kernel.CloseHandle(token)


def protect_directory(root):
    """Restrict Windows store folders to SYSTEM, Administrators, and the signed-in user."""
    if sys.platform != 'win32':
        return
    user_sid = _current_user_sid()
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    result = subprocess.run(
        ['icacls', str(root), '/inheritance:r', '/grant:r',
         '*S-1-5-18:(OI)(CI)F', '*S-1-5-32-544:(OI)(CI)F', f'*{user_sid}:(OI)(CI)F', '/Q'],
        capture_output=True, text=True, creationflags=flags,
    )
    require(result.returncode == 0, 'Could not apply account-only permissions to the data folder.')
    if any(Path(root).iterdir()):
        reset = subprocess.run(
            ['icacls', str(Path(root) / '*'), '/reset', '/T', '/C', '/Q'],
            capture_output=True, text=True, creationflags=flags,
        )
        require(reset.returncode == 0, 'Could not propagate account-only permissions to existing store files.')


def install_store(root, action, *, mode=CANDIDATE, backup=None):
    """Prepare an isolated store and switch registration only after validation."""
    validate_root(root, Path(sys.executable).parent)
    previous = configured_root(mode)
    other_keys = (key for key in (KEY, PUBLIC_KEY, PRODUCTION_KEY, PERSONALIZED_PRODUCTION_KEY) if key != store_key(mode))
    other_roots = (registered_root(key) for key in other_keys)
    for protected in (*other_roots, previous if root != previous else None):
        require(protected is None or (root != protected and root not in protected.parents
                                      and protected not in root.parents),
                'Choose a folder separate from the registered data locations.')
    if action == 'reconnect':
        prepare_upgrade(root, mode, legacy=mode == CANDIDATE and root == previous and edition_id() != 'public')
        protect_directory(root)
    else:
        require(root != previous, 'Choose a new folder for a fresh or restored store.')
        require(not root.exists() or (root.is_dir() and not any(root.iterdir())),
                'Choose a new or empty data folder.')
        if action == 'restore':
            source = backup.resolve()
            require(root != source and root not in source.parents and source not in root.parents,
                    'Choose a destination separate from the backup.')
            Store.validate_backup(source)
            uri = (source / 'counter.sqlite3').as_uri() + '?mode=ro&immutable=1'
            with closing(sqlite3.connect(uri, uri=True)) as copy:
                require(read_environment(copy) == mode,
                        'Choose a verified backup from this store environment.')
                if mode == CANDIDATE and edition_id() == 'public':
                    marked = copy.execute("SELECT value FROM settings WHERE key='counter_edition'").fetchone()
                    require(marked is not None and json.loads(marked[0]) == 'public',
                            'Choose a verified public edition backup.')
                    require(not copy.execute('SELECT 1 FROM invoices LIMIT 1').fetchone(),
                            'A billing-only backup cannot restore public invoice numbering. Use verified linked recovery.')
        root.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix='.counter-install-', dir=root.parent) as temporary:
            staging = Path(temporary) / 'Data'
            folder = Documents(staging).folder('Store', create=True)
            with closing(open_environment(folder, mode, create=True)) as store:
                if action == 'restore':
                    store.restore(source, Documents(staging).folder('Recovery Copies', create=True))
                if mode == CANDIDATE and edition_id() == 'public':
                    store.set_setting('counter_edition', 'public')
            Documents(staging).ensure()
            checked_database(staging, mode)
            root.mkdir(exist_ok=True)
            require(not any(root.iterdir()), 'The selected destination is no longer empty.')
            # On Windows rename refuses to replace an existing destination.
            (staging / 'Store').rename(root / 'Store')
            Documents(root).ensure()
            protect_directory(root)
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, store_key(mode), 0, winreg.KEY_SET_VALUE | ACCESS) as key:
        winreg.SetValueEx(key, VALUE, 0, winreg.REG_SZ, str(root))
