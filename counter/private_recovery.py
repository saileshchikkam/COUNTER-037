"""Linked pilot snapshots and conservative, isolated recovery inspection."""
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from hashlib import sha256
import json
import os
import shutil
import sqlite3
from time import monotonic

from .domain import BillingError, require
from .storage import Store, file_hash
from .private_update import VERSION
from mobile.phase01a.desktop import ZERO


def readonly(path):
    return closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True))


def verified_ledger(witness, billing):
    last = ZERO
    cursor = 0
    financial = {}
    for sequence, key, raw, digest in witness.execute('SELECT cursor,uuid,record,digest FROM receipts ORDER BY cursor'):
        row = json.loads(raw)
        cursor += 1
        require(sequence == cursor == row['cursor'] and key == row['id'] and row['previous'] == last
                and sha256(raw.encode('utf-8')).hexdigest() == digest, 'The synchronized ledger needs review.')
        if row.get('billing') == 2:
            financial[key] = (row['number'], row['date'])
        last = digest
    rows = billing.execute('SELECT id,display_number,issue_date FROM invoices').fetchall()
    # Archived records store the rendered sequence separately from the immutable internal ID.
    require(all(key in financial and day == financial[key][1] for key, _, day in rows),
            'The archive includes records outside the verified witness history.')
    documents = dict(billing.execute("SELECT invoice_id,checksum FROM documents WHERE status='ready'"))
    archives = dict(witness.execute('SELECT uuid,digest FROM archive_receipts'))
    require(all(documents.get(key) == digest for key,digest in archives.items()),
            'The original PDF index differs from the witness.')
    pending = witness.execute('''SELECT count(*) FROM billing_requests r LEFT JOIN receipts USING(uuid)
        WHERE receipts.cursor IS NULL''').fetchone()[0]
    latest = witness.execute('SELECT year,ordinal FROM receipts ORDER BY cursor DESC LIMIT 1').fetchone()
    return {'cursor': cursor, 'head': last, 'financial': len(rows), 'originals': len(documents),
            'pendingRequests': pending, 'unsynced': len(financial) - len(rows),
            'pendingOriginals': len(rows) - len(archives), 'drafts': billing.execute('SELECT count(*) FROM drafts').fetchone()[0],
            'latest': list(latest) if latest else None, 'billingSchema': billing.execute('PRAGMA user_version').fetchone()[0]}


def inventory(root):
    files = {}
    for path in root.rglob('*'):
        require(not path.is_symlink() and not os.path.isjunction(path), 'The backup contains a redirected path.')
        if path.is_file() and path != root / 'recovery.json':
            files[path.relative_to(root).as_posix()] = file_hash(path)
    return files


def validate(root):
    root = Path(root)
    require(root.is_dir() and root.resolve() == root.absolute(), 'Choose a local verified recovery folder.')
    meta = json.loads((root / 'recovery.json').read_text(encoding='utf-8'))
    require(meta.get('format') == 1 and meta.get('kind') == 'private-pilot-recovery'
            and meta.get('files') == inventory(root), 'The backup inventory does not match its checksums.')
    Store.validate_backup(root / 'billing')
    with readonly(root / 'witness.sqlite3') as witness, readonly(root / 'billing/counter.sqlite3') as billing:
        require(witness.execute('PRAGMA integrity_check').fetchone()[0] == 'ok', 'The witness backup is damaged.')
        require(meta['ledger'] == verified_ledger(witness, billing), 'The backup ledger does not match the recovery report.')
    return meta


def create(store, witness, destination, reason):
    require(reason in ('manual', 'automatic', 'pre-update', 'replacement'), 'Unknown backup purpose.')
    destination = Path(destination).resolve()
    require(store.root.resolve() not in (destination, *destination.parents)
            and witness.root.resolve() not in (destination, *destination.parents), 'Choose a backup outside the live pilot data.')
    destination.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    name = now.strftime('COUNTER-037-%Y%m%d-%H%M%S-') + uuid4().hex[:6]
    with TemporaryDirectory(prefix='.counter-recovery-', dir=destination) as work:
        stage = Path(work) / name
        stage.mkdir()
        saved = store.backup(stage, record=False)
        saved.rename(stage / 'billing')
        with closing(witness.connect()) as live, closing(sqlite3.connect(stage / 'witness.sqlite3')) as snapshot:
            live.backup(snapshot)
            snapshot.execute('PRAGMA journal_mode=DELETE')
        shutil.copyfile(witness.cert, stage / 'witness.crt')
        with readonly(stage / 'witness.sqlite3') as recovery, readonly(stage / 'billing/counter.sqlite3') as billing:
            ledger = verified_ledger(recovery, billing)
        meta = {'format': 1, 'kind': 'private-pilot-recovery', 'created': now.isoformat(), 'reason': reason,
                'version': VERSION, 'ledger': ledger, 'files': inventory(stage)}
        (stage / 'recovery.json').write_text(json.dumps(meta, sort_keys=True), encoding='utf-8')
        validate(stage)
        stage.rename(destination / name)
    return destination / name, meta


def inspect_restore(source, destination):
    """Validate a clean isolated reconstruction. It cannot become a live witness."""
    source, destination = Path(source).resolve(), Path(destination).absolute()
    require(destination.resolve() == destination and not destination.exists() and source not in destination.parents,
            'Choose a new isolated recovery folder.')
    meta = validate(source)
    with TemporaryDirectory(prefix='.counter-restore-', dir=destination.parent) as work:
        rehearsal = Path(work) / 'inspection'
        shutil.copytree(source, rehearsal)
        require(validate(rehearsal) == meta, 'The isolated copy changed during recovery.')
        (rehearsal / 'RECOVERY-REVIEW.txt').write_text(
            'Inspection only. The previous phone may contain later offline invoices. Issuance and enrollment require supervised reconciliation.',
            encoding='utf-8')
        rehearsal.rename(destination)
    return meta['ledger']



class LinkedVault:
    def __init__(self, billing):
        self.billing = billing
        self.store = billing.store
        self.witness = billing.mobile_link.witness
        consolidated = Path("D:/COUNTER-037/Backups")
        self.primary = (consolidated / "Private-Pilot" if consolidated.is_dir() and
                        self.store.root.is_relative_to(Path("D:/COUNTER-037/Data/Mobile-Pilot"))
                        else billing.backups / "Linked recovery")
        self.next_check = 0

    def status(self):
        return self.store.setting("linked_backup_status", {})

    def create(self, reason):
        destination = self.primary / ("automatic" if reason == "automatic" else "pinned")
        path, meta = create(self.store, self.witness, destination, reason)
        secondary = self.billing.vault.secondary()
        copies = 1
        if secondary:
            require(secondary.parent.is_dir(), "The secondary backup drive is unavailable.")
            target = secondary / "Linked recovery"
            target.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(prefix=".counter-copy-", dir=target) as work:
                copy = Path(work) / path.name
                shutil.copytree(path, copy)
                validate(copy)
                copy.rename(target / path.name)
                copies += 1
        self.store.set_setting("linked_backup_status", {"verified": meta["created"], "name": path.name, "copies": copies})
        if reason == "automatic":
            self.billing.vault.retain(destination)
        ledger = meta["ledger"]
        if ledger["unsynced"] == 0 and ledger["pendingOriginals"] == 0:
            with closing(self.witness.connect()) as db, db:
                db.execute("INSERT OR REPLACE INTO update_recovery VALUES(1,?,?,?)",
                           (ledger["cursor"], ledger["head"], meta["created"]))
                db.execute("DELETE FROM update_recovery_request WHERE id=1 AND cursor<=?", (ledger["cursor"],))
        return {"name": path.name, **self.status()}

    def tick(self):
        if monotonic() < self.next_check:
            return
        self.next_check = monotonic() + 60
        try:
            with closing(self.witness.connect()) as db:
                request = db.execute("SELECT cursor FROM update_recovery_request WHERE id=1").fetchone()
                cursor, digest = self.witness.head(db)
            today = self.witness.today()
            previous = self.store.setting("linked_backup_daily", {})
            if request and request[0] == cursor:
                self.create("pre-update")
            elif cursor and previous.get("day") != today and previous.get("head") != digest:
                self.create("automatic")
                self.store.set_setting("linked_backup_daily", {"day": today, "head": digest})
        except (BillingError, OSError, ValueError, sqlite3.Error):
            self.store.set_setting("linked_backup_status", {**self.status(), "error": "The latest backup needs attention."})
