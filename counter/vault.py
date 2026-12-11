"""Verified local backup scheduling and destination management."""

from datetime import date, timedelta
import os
from pathlib import Path
import re
import shutil
import sqlite3
from time import monotonic

from .domain import BillingError, require


class Vault:
    def __init__(self, store, primary, legacy=None, *, environment='development'):
        self.store = store
        self.primary = primary
        self.legacy = legacy
        self.backup_folder = {'production': 'COUNTER-037-production-backups',
                              'candidate': 'COUNTER-037-candidate-backups'}.get(environment, 'COUNTER-037-backups')
        self.next_check = 0

    def secondary(self):
        value = self.store.setting('secondary_backup', '')
        return Path(value) / self.backup_folder if value else None

    def save_destination(self, value):
        require(isinstance(value, str) and len(value) <= 240, 'Choose an existing local backup folder.')
        if value:
            path = Path(value)
            require(path.is_absolute() and not value.startswith(('\\\\', '//')) and path.is_dir(),
                    'Choose an existing local or removable-drive folder.')
            value = str(path.resolve())
            target = Path(value) / self.backup_folder
            protected = (self.store.root, self.primary, *((self.legacy,) if self.legacy else ()))
            require(target.resolve() == target and all(root not in (target, *target.parents) and target not in root.parents
                                                       for root in protected),
                    'Choose a secondary folder outside the database and primary backups.')
        if self.store.setting('secondary_backup', '') != value:
            self.store.set_setting('vault_secondary_verified', '')
        self.store.set_setting('secondary_backup', value)
        self.next_check = 0
        self.store.set_setting('daily_backup', '')

    def folders(self):
        folders = [(self.primary, 'Manual'), (self.primary / 'automatic', 'Automatic')]
        if self.legacy and self.legacy.is_dir():
            folders.extend(((self.legacy, 'Earlier manual'), (self.legacy / 'automatic', 'Earlier automatic')))
        if secondary := self.secondary():
            folders.extend(((secondary, 'Secondary manual'), (secondary / 'automatic', 'Secondary automatic')))
        return folders

    def history(self):
        found = [(path.name, label) for folder, label in self.folders()
                 for path in folder.glob('COUNTER-037-*') if path.is_dir()]
        return [{'name': name, 'type': label} for name, label in sorted(found, reverse=True)]

    def status(self):
        result = self.store.db.execute('PRAGMA quick_check').fetchone()[0]
        return {'database': str(self.store.path), 'healthy': result == 'ok', 'primary': str(self.primary),
                'secondary': self.store.setting('secondary_backup', ''), 'history': self.history(),
                'secondary_path': str(self.secondary() or ''), 'last_primary': self.store.setting('vault_primary', ''),
                'last_secondary': self.store.setting('vault_secondary_verified', ''),
                'last': self.store.setting('vault_last', {}), 'error': self.store.setting('vault_error', '')}

    def create(self, automatic=False):
        primary = self.primary / 'automatic' if automatic else self.primary
        destinations = [primary]
        if secondary := self.secondary():
            destinations.append(secondary / 'automatic' if automatic else secondary)
        saved = []
        try:
            for destination in destinations:
                if secondary and secondary in (destination, *destination.parents):
                    require(secondary.parent.is_dir(), 'Secondary backup folder is unavailable.')
                require(destination.resolve() == destination, 'The backup folder is redirected or unavailable.')
                saved.append(self.store.backup(destination))
                self.store.set_setting('vault_primary' if len(saved) == 1 else 'vault_secondary_verified', saved[-1].name)
        except (BillingError, OSError, ValueError) as error:
            message = f'Backup incomplete. {"Primary copy was saved. " if saved else ""}{error}'
            self.store.set_setting('vault_error', message)
            raise BillingError(message) from error
        self.store.set_setting('vault_error', '')
        self.store.set_setting('vault_last', {'name': saved[0].name, 'copies': len(saved)})
        if automatic:
            self.store.set_setting('daily_backup', date.today().isoformat())
            for destination in destinations:
                self.retain(destination)
        return saved[0]

    @staticmethod
    def retain(folder):
        today = date.today()
        weeks, months = set(), set()
        for path in sorted(folder.glob('COUNTER-037-*'), reverse=True):
            match = re.fullmatch(r'COUNTER-037-(\d{4})(\d{2})(\d{2})-\d{6}-[\da-f]{6}', path.name)
            if not match or not path.is_dir() or path.is_symlink() or os.path.isjunction(path):
                continue
            try:
                stamp = date(*(int(value) for value in match.groups()))
                age = (today - stamp).days
                week, month = stamp.isocalendar()[:2], (stamp.year, stamp.month)
                keep = age <= 7 or (age <= 56 and week not in weeks) or (age <= 365 and month not in months)
                if keep:
                    weeks.add(week)
                    months.add(month)
                else:
                    shutil.rmtree(path)
            except (ValueError, OSError):
                continue

    def tick(self):
        if monotonic() < self.next_check:
            return
        self.next_check = monotonic() + 300
        try:
            if self.store.setting('daily_backup') != date.today().isoformat():
                self.create(automatic=True)
        except (BillingError, OSError, sqlite3.Error):
            # A scheduled backup can retry while the local server remains available.
            pass
