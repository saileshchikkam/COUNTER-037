"""Edition-scoped controller for the private synthetic Windows pilot."""
from base64 import b64decode, b64encode
from pathlib import Path
from contextlib import closing
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
import ipaddress
import json
import re
import sqlite3
import sys
from threading import Thread, Condition, Lock
from time import monotonic
from urllib.parse import urlencode
from uuid import UUID, uuid4

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
import ifaddr
import qrcode
import qrcode.image.svg
from zeroconf import IPVersion, ServiceInfo, Zeroconf

from counter import catalog
from counter.dpapi import SEAL_ENTROPY, load_private_key, protect_bytes, unprotect_bytes
from counter.edition import edition_config, edition_id, is_valid_edition_id
from counter.mobile_discovery import DiscoveryOffer
from counter.domain import TEMPLATE, VERSION, BillingError, amount_words, draft_data, final_values, financial_year, party_data, profile_data, require
from counter.numbering import display_format, serial_number, starting_serial, year_for_date
from counter.operating import CANDIDATE, PRODUCTION, PRODUCTION_SERIES, PRODUCTION_TEMPLATE, TEST_SERIES, check_production_issue
from counter.storage import encode as storage_encode, file_hash
from mobile.phase00.fiscal import fiscal_identity
from mobile.phase00.key_link import PROFILE, canonical
from mobile.phase01a.desktop import ZERO, Witness, tls_endpoint

PRIVATE_NETWORKS = tuple(map(ipaddress.ip_network, ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')))
ORIGINAL_PROTOCOL = 'android-v1'
DESKTOP_ORIGINAL_PROTOCOL = 'windows-v1'
AUTHORITY_PROTOCOL = 2
DOCUMENT_BLOCK = 128 * 1024
DOCUMENT_LIMIT = 16 * 1024 * 1024
CONTROL_SCHEMA = '''
CREATE TABLE IF NOT EXISTS link_settings (id INTEGER PRIMARY KEY CHECK(id=1), listen TEXT, enabled INTEGER NOT NULL,
    last_sync TEXT, revoked INTEGER NOT NULL DEFAULT 0);
INSERT OR IGNORE INTO link_settings(id,enabled) VALUES(1,0);
CREATE TABLE IF NOT EXISTS link_adapter(id INTEGER PRIMARY KEY CHECK(id=1), name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS link_endpoint(id INTEGER PRIMARY KEY CHECK(id=1), port INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS authority_proposal(id INTEGER PRIMARY KEY CHECK(id=1), day TEXT NOT NULL,
    ordinal INTEGER NOT NULL, cursor INTEGER NOT NULL, digest TEXT NOT NULL, confirmed TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS authority_diagnostic(id INTEGER PRIMARY KEY CHECK(id=1), reason TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS authority_state(
    id INTEGER PRIMARY KEY CHECK(id=1),
    holder TEXT NOT NULL CHECK(holder IN ('desktop','phone')),
    revision INTEGER NOT NULL,
    grant_id TEXT NOT NULL,
    head TEXT NOT NULL,
    cursor INTEGER NOT NULL,
    pending_target TEXT NOT NULL DEFAULT '',
    peer_cursor INTEGER NOT NULL DEFAULT 0,
    updated TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS enrollment_protocol(
    id INTEGER PRIMARY KEY CHECK(id=1),
    protocol_version INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS authority_handover(
    grant_id TEXT PRIMARY KEY,
    direction TEXT NOT NULL,
    revision INTEGER NOT NULL,
    cursor INTEGER NOT NULL,
    head TEXT NOT NULL,
    grant_payload TEXT NOT NULL,
    signature TEXT NOT NULL,
    created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS financial_conflicts(
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    invoice_id TEXT NOT NULL,
    year INTEGER,
    ordinal INTEGER,
    local_record TEXT NOT NULL DEFAULT '',
    remote_record TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL,
    detected_at TEXT NOT NULL,
    resolved INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS billing_requests(uuid TEXT PRIMARY KEY, day TEXT NOT NULL, draft TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS billing_catalog(id INTEGER PRIMARY KEY CHECK(id=1), snapshot TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS mobile_profiles(revision INTEGER PRIMARY KEY, snapshot TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS request_profiles(uuid TEXT PRIMARY KEY REFERENCES billing_requests(uuid), revision INTEGER NOT NULL REFERENCES mobile_profiles(revision));
CREATE TABLE IF NOT EXISTS catalog_mirror(kind TEXT NOT NULL, id TEXT NOT NULL, body TEXT, seq INTEGER NOT NULL UNIQUE, PRIMARY KEY(kind,id));
CREATE TABLE IF NOT EXISTS catalog_clock(id INTEGER PRIMARY KEY CHECK(id=1), seq INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS update_recovery(id INTEGER PRIMARY KEY CHECK(id=1), cursor INTEGER, head TEXT, checked TEXT);
CREATE TABLE IF NOT EXISTS update_recovery_request(id INTEGER PRIMARY KEY CHECK(id=1), cursor INTEGER);
CREATE TABLE IF NOT EXISTS numbering_config(year INTEGER PRIMARY KEY, revision INTEGER NOT NULL,
    snapshot TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '', updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS numbering_pending(year INTEGER PRIMARY KEY, base_revision INTEGER NOT NULL,
    snapshot TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '', updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sync_preferences(id INTEGER PRIMARY KEY CHECK(id=1),
    readable_customer_names INTEGER NOT NULL DEFAULT 1, updated TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS link_edition(id INTEGER PRIMARY KEY CHECK(id=1),
    edition TEXT NOT NULL CHECK(edition IN ('public','private')));
INSERT OR IGNORE INTO sync_preferences VALUES(1,1,'');
INSERT OR IGNORE INTO catalog_clock VALUES(1,0);
CREATE TABLE IF NOT EXISTS catalog_updates(op TEXT PRIMARY KEY, body TEXT NOT NULL, reply TEXT);
CREATE TABLE IF NOT EXISTS archive_receipts(uuid TEXT PRIMARY KEY, path TEXT NOT NULL, digest TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS mobile_documents(uuid TEXT PRIMARY KEY REFERENCES receipts(uuid),
    digest TEXT NOT NULL, size INTEGER NOT NULL, received INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS mobile_document_blocks(uuid TEXT NOT NULL REFERENCES mobile_documents(uuid),
    offset INTEGER NOT NULL, contents BLOB NOT NULL, PRIMARY KEY(uuid,offset));
CREATE TRIGGER IF NOT EXISTS no_revoked_enrollment BEFORE INSERT ON enrollment
WHEN (SELECT revoked FROM link_settings WHERE id=1)=1
BEGIN SELECT RAISE(ABORT, 'Authority requires explicit recovery'); END;
'''


def local_addresses():
    return sorted({entry.ip for adapter in ifaddr.get_adapters() for entry in adapter.ips
                   if isinstance(entry.ip, str) and any(ipaddress.ip_address(entry.ip) in net for net in PRIVATE_NETWORKS)})


def catalog_revision(row):
    semantic = {k: v for k, v in row.items() if k not in ('last_price', 'last_used', 'usage', 'revision')}
    return sha256(storage_encode(semantic).encode('utf-8')).hexdigest()


def default_numbering_config(year):
    return {'year': year, 'initial': 1, 'padding': 3, 'pad': True,
            'use_prefix': False, 'prefix': '', 'use_year': False, 'separator': '-', 'head': ''}


def fy_label(year):
    return f'{year % 100:02d}-{(year + 1) % 100:02d}'


def format_linked_number(ordinal, config):
    if ordinal is None:
        return None
    head = config.get('head', '')
    return serial_number(head, config, int(ordinal))


def validate_numbering_request(year, raw, active, current_revision, last_issued_ordinal):
    require(type(year) is int and 1999 <= year <= 2099, 'Choose a valid financial year.')
    require(raw.get('revision', current_revision) == current_revision,
            'The numbering configuration changed. Refresh Invoice Settings and try again.')
    head, options = display_format(fy_label(year), {
        'padding': raw.get('padding', active['padding']),
        'pad': raw.get('pad', active['pad']),
        'use_prefix': raw.get('use_prefix', active['use_prefix']),
        'prefix': raw.get('prefix', active['prefix']),
        'use_year': raw.get('use_year', active['use_year']),
        'separator': raw.get('separator', active['separator']),
    })
    initial = starting_serial(raw.get('initial', active['initial']))
    require(initial <= 9999999999999999, 'Enter a valid starting number.')
    reason = str(raw.get('reason', '')).strip()
    require(len(reason) <= 500, 'Reconciliation reason must be 500 characters or fewer.')
    floor = max(1, (last_issued_ordinal or 0) + 1)
    if last_issued_ordinal and last_issued_ordinal > 0:
        same_format = (head == active['head'] and
                       options['pad'] == active['pad'] and
                       options['padding'] == active['padding'] and
                       options['use_prefix'] == active['use_prefix'] and
                       options['prefix'] == active['prefix'] and
                       options['use_year'] == active['use_year'] and
                       options['separator'] == active['separator'])
        require(same_format, 'An active financial year keeps its existing format. Format changes require a new empty financial year.')
        require(initial >= floor, f'Cannot move the sequence backward below {serial_number(head, options, floor)}.')
        if initial > floor:
            require(len(reason) >= 5, 'Provide a reconciliation reason (at least 5 characters) to skip invoice numbers forward.')
    config = {'year': year, 'initial': initial, 'head': head, **options}
    preview = [serial_number(head, config, max(initial, floor) + offset) for offset in range(5)]
    return config, reason, preview


def _sign_witness_payload(witness, payload_dict):
    private = load_private_key(witness.cert, witness.key)
    raw = canonical(payload_dict).encode('utf-8')
    sig = private.sign(raw, ec.ECDSA(hashes.SHA256()))
    return b64encode(sig).decode('ascii')


def _verify_witness_sig(public_key, payload_dict, sig_b64):
    raw = canonical(payload_dict).encode('utf-8')
    public_key.verify(b64decode(sig_b64, validate=True), raw, ec.ECDSA(hashes.SHA256()))


class _ConflictDetected(Exception):
    def __init__(self, kind, invoice_id, year, ordinal, local_record, remote_record, detail):
        super().__init__(detail)
        self.args_data = (kind, invoice_id, year, ordinal, local_record, remote_record, detail)


EMPTY_PROFILE = {'name': '', 'gstin': '', 'state': '', 'series': 'TST', 'address': '', 'phone': '', 'bank': '', 'terms': ''}


def _edition_network(edition):
    cfg = edition_config()
    if cfg['editionId'] == edition:
        win = cfg['windows']
        return {
            'discoveryPort': win['discoveryPort'],
            'discoveryMarker': win['discoveryMarker'],
            'nsdService': win['nsdService'],
            'nsdPrefix': 'COUNTER Mobile' if edition == 'private' else 'COUNTER-037',
            'qrScheme': win['qrScheme'],
        }
    if edition == 'public':
        return {
            'discoveryPort': 47838,
            'discoveryMarker': 'COUNTER-PUBLIC/1',
            'nsdService': '_counterpublic._tcp.local.',
            'nsdPrefix': 'COUNTER-037',
            'qrScheme': 'counterpublic',
        }
    return {
        'discoveryPort': 47837,
        'discoveryMarker': 'COUNTER-DESKTOP/1',
        'nsdService': '_counterpilot._tcp.local.',
        'nsdPrefix': 'COUNTER Mobile',
        'qrScheme': 'counterpilot',
    }


class IntegratedWitness(Witness):
    def __init__(self, root, seed=1, *, edition=None, store_mode=None):
        self.edition = edition or edition_id()
        self.store_mode = store_mode or CANDIDATE
        require(is_valid_edition_id(self.edition), 'Unsupported Desktop Link edition.')
        # Validate the persisted edition before initializing or migrating any identity.
        existing = root / 'desktop-witness.sqlite3'
        if existing.is_file():
            with closing(sqlite3.connect(existing.as_uri() + '?mode=ro', uri=True)) as db:
                marked = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='link_edition'").fetchone()
                saved = db.execute('SELECT edition FROM link_edition WHERE id=1').fetchone() if marked else None
                require(saved == (self.edition,) or (saved is None and self.edition == 'private'),
                        'This Desktop Link database belongs to a different edition.')
        cname = 'COUNTER-037 Public Desktop' if self.edition == 'public' else 'COUNTER Private Pilot Witness'
        super().__init__(root, seed, common_name=cname)
        self.deadline = 0
        self.wake_condition = Condition()
        self.authority_condition = Condition()
        self.seal_lock = Lock()
        self._needs_seal_after_commit = False
        self.wake_revision = str(uuid4())
        self.wait_slot = Lock()
        self.local_issue_lock = Lock()
        self.seal_path = self.root / 'authority.dpapi'
        with closing(self.connect()) as db, db:
            db.executescript(CONTROL_SCHEMA)
            saved_ed = db.execute('SELECT edition FROM link_edition WHERE id=1').fetchone()
            if saved_ed is None:
                db.execute('INSERT INTO link_edition VALUES(1,?)', (self.edition,))
            else:
                require(saved_ed[0] == self.edition, 'This Desktop Link database belongs to a different edition.')
            if self.edition == 'private' or seed != 1:
                db.execute("INSERT OR IGNORE INTO mobile_profiles VALUES(1,?)", (storage_encode(PROFILE),))
            self._init_authority_state(db)

    def _protocol_version(self, db):
        row = db.execute('SELECT protocol_version FROM enrollment_protocol WHERE id=1').fetchone()
        return row[0] if row else 1

    def _init_authority_state(self, db):
        now_iso = datetime.now(timezone.utc).isoformat()
        enrolled = db.execute('SELECT 1 FROM enrollment').fetchone()
        proto = self._protocol_version(db)
        cursor, head = self.head(db)
        row = db.execute('SELECT holder,revision,grant_id,head,cursor FROM authority_state WHERE id=1').fetchone()
        if row is None:
            if enrolled is None:
                holder, revision, grant_id = 'desktop', 1, 'desktop-primary'
            elif proto < AUTHORITY_PROTOCOL:
                holder, revision, grant_id = 'phone', 0, 'legacy-v1'
            else:
                holder, revision, grant_id = 'desktop', 1, 'desktop-primary'
            db.execute(
                'INSERT INTO authority_state(id,holder,revision,grant_id,head,cursor,pending_target,peer_cursor,updated) '
                'VALUES(1,?,?,?,?,?,?,?,?)',
                (holder, revision, grant_id, head, cursor, '', cursor if enrolled else 0, now_iso),
            )
            if revision >= 1 and (cursor > 0 or (enrolled is not None and proto >= AUTHORITY_PROTOCOL)):
                self._seal_authority(db)
        elif row[3] != head or row[4] != cursor:
            # Reconcile stored cursor/head only if receipts advanced cleanly; verify seal guards against partial DB rollback.
            self._verify_seal(db)

    def _seal_authority(self, db):
        if sys.platform != 'win32':
            return
        row = db.execute('SELECT holder,revision,head,cursor FROM authority_state WHERE id=1').fetchone()
        if not row or row[1] < 1:
            return
        payload = storage_encode({
            'pin': self.pin, 'holder': row[0], 'revision': row[1], 'head': row[2], 'cursor': row[3],
        }).encode('utf-8')
        from counter.dpapi import _write_atomic
        with self.seal_lock:
            _write_atomic(self.seal_path, protect_bytes(payload, SEAL_ENTROPY, description='COUNTER-037 Authority Seal'))

    def _verify_seal(self, db):
        if sys.platform != 'win32' or not self.seal_path.is_file():
            return ''
        try:
            with self.seal_lock:
                data = json.loads(unprotect_bytes(self.seal_path.read_bytes(), SEAL_ENTROPY).decode('utf-8'))
            row = db.execute('SELECT holder,revision,head,cursor FROM authority_state WHERE id=1').fetchone()
            if data.get('pin') != self.pin:
                return 'Authority seal belongs to a different desktop identity. Explicit recovery is required.'
            if row is None:
                return 'Authority state is missing.'
            db_holder, db_rev, db_head, db_cursor = row
            if db_rev < data['revision'] or db_cursor < data['cursor']:
                return 'Database state is older than the sealed authority checkpoint. Explicit recovery is required.'
            if (db_rev, db_cursor) == (data['revision'], data['cursor']) and (db_holder != data['holder'] or db_head != data['head']):
                return 'Authority checkpoint does not match committed ledger history. Explicit recovery is required.'
            return ''
        except (BillingError, ValueError, KeyError, OSError):
            return 'Protected authority checkpoint could not be verified. Explicit recovery is required.'

    def record_conflict(self, kind, invoice_id, year, ordinal, local_record, remote_record, detail):
        ident = sha256(f'{kind}|{invoice_id}|{year}|{ordinal}|{remote_record}'.encode('utf-8')).hexdigest()[:24]
        with closing(self.connect()) as cdb, cdb:
            cdb.execute(
                'INSERT OR IGNORE INTO financial_conflicts(id,kind,invoice_id,year,ordinal,local_record,remote_record,detail,detected_at,resolved) '
                'VALUES(?,?,?,?,?,?,?,?,?,0)',
                (ident, kind, invoice_id, year, ordinal,
                 local_record if isinstance(local_record, str) else storage_encode(local_record),
                 remote_record if isinstance(remote_record, str) else storage_encode(remote_record),
                 detail, datetime.now(timezone.utc).isoformat()),
            )
            cdb.execute('INSERT OR REPLACE INTO authority_diagnostic VALUES(1,?)', (detail,))
        with self.authority_condition:
            self.authority_condition.notify_all()

    def unresolved_conflicts(self, db):
        rows = db.execute(
            'SELECT id,kind,invoice_id,year,ordinal,detail,detected_at FROM financial_conflicts WHERE resolved=0 ORDER BY detected_at DESC'
        ).fetchall()
        return [
            {'id': r[0], 'kind': r[1], 'invoiceId': r[2], 'year': r[3], 'ordinal': r[4], 'detail': r[5], 'detectedAt': r[6]}
            for r in rows
        ]

    def authority_summary(self, db):
        row = db.execute(
            'SELECT holder,revision,grant_id,head,cursor,pending_target,peer_cursor,updated FROM authority_state WHERE id=1'
        ).fetchone()
        enrolled = db.execute('SELECT 1 FROM enrollment').fetchone()
        proto = self._protocol_version(db)
        revoked = db.execute('SELECT revoked FROM link_settings WHERE id=1').fetchone()[0]
        conflicts = self.unresolved_conflicts(db)
        seal_error = self._verify_seal(db)
        holder, revision, grant_id, head, cursor, pending_target, peer_cursor, updated = row
        return {
            'holder': holder,
            'revision': revision,
            'grantId': grant_id,
            'head': head,
            'cursor': cursor,
            'pendingTarget': pending_target,
            'peerCursor': peer_cursor,
            'updated': updated,
            'paired': enrolled is not None,
            'protocolVersion': proto if enrolled else AUTHORITY_PROTOCOL,
            'legacyMode': bool(enrolled is not None and proto < AUTHORITY_PROTOCOL and revision == 0),
            'revoked': bool(revoked),
            'conflicts': conflicts,
            'conflictCount': len(conflicts),
            'sealError': seal_error,
        }

    def notify_phone(self):
        # A process-local opaque revision is only a wake hint, never authority.
        with self.wake_condition:
            self.wake_revision = str(uuid4())
            self.wake_condition.notify_all()

    def wait_for_change(self, payload, signature):
        message = json.loads(payload)
        require(set(message) - {'edition'} == {'epoch', 'nonce', 'after'} and
                str(UUID(message['nonce'])) == message['nonce'] and
                str(UUID(message['after'])) == message['after'], 'Invalid wake request.')
        with closing(self.connect()) as db:
            self.authenticate(db, payload, signature, message)
        if not self.wait_slot.acquire(blocking=False):
            return {'nonce': message['nonce'], 'revision': self.wake_revision}
        try:
            with self.wake_condition:
                self.wake_condition.wait_for(lambda: self.wake_revision != message['after'], timeout=25)
                revision = self.wake_revision
            # Revocation can occur while this request is waiting.
            with closing(self.connect()) as db:
                self.authenticate(db, payload, signature, message)
            return {'nonce': message['nonce'], 'revision': revision}
        finally:
            self.wait_slot.release()

    def publish_profile(self, db, profile):
        if not profile.get('name') and not profile.get('gstin'):
            return 0
        profile = profile_data(profile, complete=True)
        expected_series = PRODUCTION_SERIES if self.store_mode == PRODUCTION else TEST_SERIES
        require(profile['series'] == expected_series, 'This linked profile does not match the active invoice series.')
        row = db.execute('SELECT revision,snapshot FROM mobile_profiles ORDER BY revision DESC LIMIT 1').fetchone()
        revision, previous = row if row else (0, '')
        snapshot = storage_encode(profile)
        if snapshot != previous:
            revision += 1
            db.execute('INSERT INTO mobile_profiles VALUES(?,?)', (revision, snapshot))
        return revision

    def profile_at(self, db, revision):
        require(type(revision) is int and revision >= 1, 'Invalid business profile revision.')
        row = db.execute('SELECT snapshot FROM mobile_profiles WHERE revision=?', (revision,)).fetchone()
        require(row is not None, 'The business profile revision is not approved by this desktop.')
        return json.loads(row[0])

    def active_numbering(self, db, year):
        row = db.execute('SELECT revision,snapshot,reason,updated FROM numbering_config WHERE year=?', (year,)).fetchone()
        if row is None:
            return 1, default_numbering_config(year), '', ''
        return row[0], json.loads(row[1]), row[2], row[3]

    def sync_numbering(self, db, message):
        today = self.today()
        year = int(today[:4]) - (int(today[5:7]) < 4)
        incoming = message.get('numberingConfig')
        if isinstance(incoming, dict):
            inc_year = incoming.get('year')
            inc_rev = incoming.get('revision')
            if type(inc_year) is int and 1999 <= inc_year <= 2099 and type(inc_rev) is int and inc_rev >= 1:
                cur_rev, cur_cfg, _, _ = self.active_numbering(db, inc_year)
                last_row = db.execute('SELECT max(ordinal) FROM receipts WHERE year=?', (inc_year,)).fetchone()
                last_ord = last_row[0] or 0
                if inc_rev > cur_rev:
                    cfg, reason, _ = validate_numbering_request(inc_year, {**incoming, 'revision': cur_rev}, cur_cfg, cur_rev, last_ord)
                    db.execute('INSERT OR REPLACE INTO numbering_config VALUES(?,?,?,?,?)',
                               (inc_year, inc_rev, storage_encode(cfg), reason, datetime.now(timezone.utc).isoformat()))
                    db.execute('DELETE FROM numbering_pending WHERE year=? AND base_revision<=?', (inc_year, cur_rev))
                elif inc_rev == cur_rev:
                    db.execute('DELETE FROM numbering_pending WHERE year=? AND base_revision<?', (inc_year, inc_rev))
        cur_rev, cur_cfg, cur_reason, _ = self.active_numbering(db, year)
        pending = db.execute('SELECT base_revision,snapshot,reason,updated FROM numbering_pending WHERE year=?', (year,)).fetchone()
        result = {'numberingConfig': {'revision': cur_rev, 'reason': cur_reason, **cur_cfg}}
        if pending and pending[0] == cur_rev:
            result['numberingRequest'] = {'baseRevision': pending[0], **json.loads(pending[1]), 'reason': pending[2], 'updated': pending[3]}
        return result

    def connect(self):
        db = super().connect()
        db.execute('PRAGMA foreign_keys=ON')
        return db

    def check_access(self, db):
        require(not db.execute('SELECT revoked FROM link_settings WHERE id=1').fetchone()[0],
                'This peer was revoked. Preserve records for explicit recovery.')

    def _check_peer_edition(self, message, *, enrolling=False, require_edition=False):
        peer_ed = message.get('edition')
        if peer_ed is not None:
            require(peer_ed == self.edition, 'Cross-edition pairing or synchronization is not allowed.')
        elif self.edition == 'public':
            require(False, 'Public Desktop Link requires a matching public edition companion.')
        peer_mode = message.get('mode')
        if peer_mode is not None:
            require(peer_mode in (CANDIDATE, PRODUCTION) and peer_mode == self.store_mode,
                    'Cross-environment pairing or synchronization is not allowed.')
        elif self.store_mode == PRODUCTION:
            require(False, 'Production Desktop Link requires a matching production companion.')

    def authenticate(self, db, payload, signature, message, *, require_edition=False):
        super().authenticate(db, payload, signature, message)
        self._check_peer_edition(message, enrolling=False, require_edition=require_edition)

    def enroll(self, payload, signature):
        request = json.loads(payload)
        self._check_peer_edition(request, enrolling=True)
        epoch = request['epoch']
        require(str(UUID(epoch)) == epoch, 'Invalid epoch.')
        peer = b64decode(request['peer'], validate=True)
        public = serialization.load_der_public_key(peer)
        require(isinstance(public, ec.EllipticCurvePublicKey) and isinstance(public.curve, ec.SECP256R1),
                'Invalid handset key.')
        public.verify(b64decode(signature, validate=True), payload, ec.ECDSA(hashes.SHA256()))
        from mobile.phase01a.desktop import token_digest
        from hmac import compare_digest
        supplied = token_digest(request['token'])
        proto = request.get('authorityProtocol', 1)
        require(type(proto) is int and proto in (1, 2), 'Unsupported companion protocol.')
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            self.check_access(db)
            enrolled = db.execute('SELECT epoch,peer,pairing_digest FROM enrollment').fetchone()
            prev_proto = self._protocol_version(db)
            receipt_count = db.execute('SELECT COUNT(*) FROM receipts').fetchone()[0]
            if enrolled:
                require(enrolled[:2] == (epoch, peer) and compare_digest(supplied, enrolled[2]),
                        'This companion device is already enrolled.')
                if proto >= AUTHORITY_PROTOCOL and prev_proto < proto:
                    db.execute('INSERT OR REPLACE INTO enrollment_protocol VALUES(1,?)', (proto,))
            else:
                require(monotonic() < self.deadline and compare_digest(supplied, token_digest(self.secret)),
                        'Pairing code expired or invalid.')
                # Legacy v1 phones expect an empty store; v2 companions join Windows' existing history in standby.
                require(receipt_count == 0 or proto >= AUTHORITY_PROTOCOL,
                        'Existing history needs explicit recovery.')
                db.execute('INSERT INTO enrollment VALUES(1,?,?,?)', (epoch, peer, supplied))
                db.execute('INSERT OR REPLACE INTO enrollment_protocol VALUES(1,?)', (proto,))
                cursor, head = self.head(db)
                if proto == 1 and receipt_count == 0:
                    db.execute(
                        "UPDATE authority_state SET holder='phone',revision=0,grant_id='legacy-v1',head=?,cursor=?,peer_cursor=0 WHERE id=1",
                        (head, cursor),
                    )
                    if sys.platform == 'win32':
                        self.seal_path.unlink(missing_ok=True)
                else:
                    db.execute("UPDATE authority_state SET peer_cursor=0,head=?,cursor=? WHERE id=1", (head, cursor))
                    self._seal_authority(db)
            cursor, head = self.head(db)
            auth = self.authority_summary(db)
            return {
                'seed': db.execute('SELECT seed FROM pilot').fetchone()[0],
                'utc': self.clock().isoformat(),
                'edition': self.edition,
                'mode': self.store_mode,
                'protocol': proto,
                'cursor': cursor,
                'head': head,
                'authority': {'holder': auth['holder'], 'revision': auth['revision'], 'grantId': auth['grantId'], 'cursor': cursor, 'head': head},
            }

    def accept(self, payload, signature):
        self.require_access()
        message = json.loads(payload)
        is_v2 = message.get('authorityProtocol', 1) >= AUTHORITY_PROTOCOL
        try:
            reply = self._accept_tx(payload, signature, message, is_v2)
            with self.authority_condition:
                self.authority_condition.notify_all()
            return reply
        except _ConflictDetected as err:
            self.record_conflict(*err.args_data)
            raise BillingError(err.args_data[-1]) from None

    def _accept_tx(self, payload, signature, message, is_v2):
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            self.check_access(db)
            self.authenticate(db, payload, signature, message, require_edition=True)
            enrolled_row = db.execute('SELECT epoch,peer FROM enrollment').fetchone()
            epoch_val, peer_bytes = enrolled_row
            prev_proto = self._protocol_version(db)
            peer_key = serialization.load_der_public_key(peer_bytes)
            if is_v2 and prev_proto < AUTHORITY_PROTOCOL:
                db.execute('INSERT OR REPLACE INTO enrollment_protocol VALUES(1,?)', (AUTHORITY_PROTOCOL,))
            seal_err = self._verify_seal(db)
            if seal_err:
                raise BillingError(seal_err)
            auth = self.authority_summary(db)
            if auth['conflictCount'] > 0 and not message.get('diagnosticOnly'):
                raise BillingError('Conflicting financial history requires review before continuing sync.')

            held_cursor, held_digest = self.head(db)
            phone_cursor = message['cursor']
            acknowledged = message['ack']
            if not is_v2:
                # Legacy v1 phone assumes phone_cursor >= held_cursor unless desktop issued offline; preserve v1 invariant.
                require(type(phone_cursor) is int and type(acknowledged) is int and
                        0 <= acknowledged <= held_cursor <= phone_cursor,
                        'Checkpoint mismatch. Issuance must stay locked.')
            else:
                require(type(phone_cursor) is int and type(acknowledged) is int and
                        0 <= acknowledged <= min(held_cursor, phone_cursor),
                        'Checkpoint mismatch. Issuance must stay locked.')
                if auth['peerCursor'] > 0 and phone_cursor < auth['peerCursor']:
                    raise _ConflictDetected(
                        'peer-rollback', str(uuid4()), None, phone_cursor,
                        auth, {'cursor': phone_cursor, 'head': message['head']},
                        f'Companion ledger cursor rolled back from {auth["peerCursor"]} to {phone_cursor}. Explicit recovery is required.',
                    )
                # Check for stale restored phone claiming authority while behind Windows.
                inc_auth = message.get('authority')
                if isinstance(inc_auth, dict):
                    inc_rev = inc_auth.get('revision', 0)
                    inc_holder = inc_auth.get('holder', '')
                    if inc_holder == 'phone' and inc_rev < auth['revision']:
                        raise _ConflictDetected(
                            'stale-authority', str(uuid4()), None, None,
                            auth, inc_auth,
                            f'Phone presented stale authority revision {inc_rev} while ledger revision is {auth["revision"]}.',
                        )

            ack_at = self.at(db, acknowledged)
            if ack_at != message['ackDigest']:
                raise _ConflictDetected(
                    'chain-fork', str(uuid4()), None, acknowledged,
                    {'cursor': acknowledged, 'digest': ack_at},
                    {'cursor': acknowledged, 'digest': message['ackDigest']},
                    f'Checkpoint fork at cursor {acknowledged}.',
                )
            require(isinstance(message['events'], list) and len(message['events']) <= 128, 'Unexpected event batch size.')
            event_cursor = acknowledged
            for entry in message['events']:
                event_cursor += 1
                parsed = json.loads(entry['record'])
                require(event_cursor <= phone_cursor and parsed['cursor'] == event_cursor, 'Invalid upload window.')
                self._import_v2_receipt(db, entry, parsed, auth, is_v2)

            cursor, head = self.head(db)
            if cursor >= phone_cursor and phone_cursor > 0:
                at_phone = self.at(db, phone_cursor)
                if at_phone != message['head']:
                    raise _ConflictDetected(
                        'chain-fork', str(uuid4()), None, phone_cursor,
                        {'cursor': phone_cursor, 'digest': at_phone},
                        {'cursor': phone_cursor, 'digest': message['head']},
                        f'History diverges at cursor {phone_cursor}.',
                    )
            elif cursor == 0 and phone_cursor == 0 and message['head'] != ZERO:
                raise BillingError('Authority head mismatch.')

            if is_v2:
                db.execute('UPDATE authority_state SET peer_cursor=?,head=?,cursor=? WHERE id=1', (phone_cursor, head, cursor))
            requests = db.execute('''SELECT requests.id, day FROM requests LEFT JOIN receipts
                ON receipts.uuid=requests.id WHERE receipts.uuid IS NULL AND day=? ORDER BY requests.rowid LIMIT 30''',
                                  (self.today(),)).fetchall()
            revision = db.execute('SELECT revision FROM catalog').fetchone()[0]
            base_reply = dict(
                cursor=cursor, head=head, utc=self.clock().isoformat(),
                nonce=message['nonce'], requests=[dict(id=ident, date=day) for ident, day in requests],
                catalog=dict(revision=revision, product=f'Example product {revision}',
                             customer=f'Example customer {revision}'),
            )
            reply = self.decorate_reply(db, message, base_reply, peer_key=peer_key, epoch=epoch_val)
            db.execute('UPDATE link_settings SET last_sync=? WHERE id=1 AND revoked=0',
                       (datetime.now(timezone.utc).isoformat(),))
            db.commit()
            if (is_v2 and cursor > held_cursor) or reply.get('handoverGrant') or getattr(self, '_needs_seal_after_commit', False):
                self._needs_seal_after_commit = False
                self._seal_authority(db)
            return reply

    def _import_v2_receipt(self, db, entry, receipt, auth, is_v2):
        body = entry['record']
        digest = sha256(body.encode()).hexdigest()
        require(entry['digest'] == digest, 'Receipt digest mismatch.')
        cursor = receipt['cursor']
        ident = receipt['id']
        require(type(cursor) is int and cursor > 0 and str(UUID(ident)) == ident, 'Invalid receipt identity.')
        existing_uuid = db.execute('SELECT cursor,digest,record FROM receipts WHERE uuid=?', (ident,)).fetchone()
        if existing_uuid is not None:
            if existing_uuid[1] == digest and existing_uuid[0] == cursor:
                return
            raise _ConflictDetected(
                'uuid-content-mismatch', ident, receipt.get('year'), receipt.get('ordinal'),
                existing_uuid[2], body,
                f'Invoice UUID {ident} arrived with conflicting snapshot.',
            )
        existing_cursor = self.at(db, cursor)
        if existing_cursor is not None:
            if existing_cursor == digest:
                return
            existing_row = db.execute('SELECT uuid,record FROM receipts WHERE cursor=?', (cursor,)).fetchone()
            raise _ConflictDetected(
                'chain-fork', ident, receipt.get('year'), receipt.get('ordinal'),
                existing_row[1] if existing_row else '', body,
                f'Fork at sequence cursor {cursor}: both records preserved.',
            )
        if receipt.get('billing') == 2:
            dup = db.execute(
                "SELECT uuid,record FROM receipts WHERE year=? AND ordinal=? AND json_extract(record,'$.billing')=2",
                (receipt.get('year'), receipt.get('ordinal')),
            ).fetchone()
            if dup:
                raise _ConflictDetected(
                    'duplicate-invoice-number', ident, receipt.get('year'), receipt.get('ordinal'),
                    dup[1], body,
                    f'Duplicate invoice number {receipt.get("number")} in FY {fy_label(receipt["year"])}.',
                )
        if is_v2 and receipt.get('source') == 'phone' and auth['holder'] != 'phone':
            raise _ConflictDetected(
                'unauthorized-offline-issuance', ident, receipt.get('year'), receipt.get('ordinal'),
                {'expectedHolder': auth['holder'], 'revision': auth['revision']}, body,
                f'Phone issued {receipt.get("number")} offline while Windows held authority.',
            )

        prior, head = self.head(db)
        require(cursor == prior + 1 and receipt['previous'] == head, 'Receipt chain is incomplete.')
        instant = datetime.fromisoformat(receipt['issuedAt'])
        year, _ = fiscal_identity(receipt['date'], instant)
        require(receipt['year'] == year and receipt['source'] in ('desktop', 'phone'), 'Invalid fiscal identity.')
        ordinal = receipt['ordinal']
        last = db.execute('SELECT year,ordinal,record FROM receipts ORDER BY cursor DESC LIMIT 1').fetchone()
        expected = db.execute('SELECT seed FROM pilot').fetchone()[0] if last is None else (
            last[1] + 1 if year == last[0] else 1)
        _, active_cfg, _, _ = self.active_numbering(db, year)
        min_ord = max(expected, active_cfg.get('initial', 1)) if not last or last[0] < year else expected
        valid_num = receipt['number'] == format_linked_number(ordinal, active_cfg) or receipt['number'] == str(ordinal).zfill(3)
        require(type(ordinal) is int and ordinal >= expected and valid_num
                and (not last or (year >= last[0] and instant >= datetime.fromisoformat(json.loads(last[2])['issuedAt']))),
                'Invalid receipt sequence.')
        self.validate_receipt(db, receipt)
        db.execute('INSERT INTO receipts VALUES(?,?,?,?,?,?)', (cursor, digest, ident, year, ordinal, body))
        db.execute('UPDATE authority_state SET head=?,cursor=? WHERE id=1', (digest, cursor))

    def _apply_handover_messages(self, db, message, reply, peer_key, epoch, wanted, has_more_events):
        cursor, head = reply['cursor'], reply['head']
        phone_cursor = message['cursor']
        auth = self.authority_summary(db)
        # Process completed phone->desktop handover grant first if present.
        grant_msg = message.get('handoverGrant')
        if isinstance(grant_msg, dict) and peer_key is not None:
            self._accept_handover_grant_to_desktop(db, epoch, peer_key, grant_msg, cursor, head)
            auth = self.authority_summary(db)
        ack_msg = message.get('handoverAck')
        if isinstance(ack_msg, dict) and peer_key is not None:
            self._confirm_promotion_ack(db, epoch, peer_key, ack_msg, cursor, head)
            auth = self.authority_summary(db)

        caught_up = (cursor == phone_cursor and not has_more_events and not wanted and auth['conflictCount'] == 0)
        pending_today = bool(db.execute(
            "SELECT 1 FROM billing_requests LEFT JOIN receipts USING(uuid) WHERE receipts.uuid IS NULL AND day=? LIMIT 1",
            (self.today(),),
        ).fetchone())

        # Case 1: Legacy v1->v2 one-time safe promotion to Windows Primary once phone synced on v2.
        if auth['revision'] == 0 and auth['holder'] == 'phone' and caught_up and not pending_today:
            promo_id = f'promote-desktop-{epoch}'
            existing = db.execute('SELECT grant_payload,signature FROM authority_handover WHERE grant_id=?', (promo_id,)).fetchone()
            if existing:
                promo = {**json.loads(existing[0]), 'signature': existing[1]}
            else:
                payload = {
                    'kind': 'promote', 'epoch': epoch, 'grantId': promo_id,
                    'from': 'phone', 'to': 'desktop', 'fromRevision': 0, 'revision': 1,
                    'cursor': cursor, 'head': head,
                }
                sig = _sign_witness_payload(self, payload)
                db.execute(
                    'INSERT OR REPLACE INTO authority_handover VALUES(?,?,?,?,?,?,?,?)',
                    (promo_id, 'phone->desktop', 1, cursor, head, canonical(payload), sig, datetime.now(timezone.utc).isoformat()),
                )
                promo = {**payload, 'signature': sig}
            reply['authorityPromotion'] = promo

        # Case 2: Phone requests to become active (either user tapped on Phone or Windows initiated pending_target='phone').
        ready_msg = message.get('handoverReady')
        want_phone = auth['pendingTarget'] == 'phone' or bool(ready_msg)
        if isinstance(ready_msg, dict) and peer_key is not None and caught_up and not pending_today:
            reply['handoverGrant'] = self._grant_to_phone(db, epoch, peer_key, ready_msg, cursor, head)
            auth = self.authority_summary(db)
        elif want_phone and auth['holder'] == 'desktop' and caught_up and not pending_today:
            reply['handoverRequest'] = {'target': 'phone', 'revision': auth['revision'] + 1, 'cursor': cursor, 'head': head}

        # Case 3: Return billing to Windows when auth.holder == 'phone' and pending_target == 'desktop' (or user requested on phone).
        if (auth['pendingTarget'] == 'desktop' or message.get('requestSwitchToWindows')) and auth['holder'] == 'phone' and caught_up and not pending_today:
            grant_id = f'to-desktop-{auth["revision"] + 1}-{cursor}'
            existing = db.execute('SELECT grant_payload,signature FROM authority_handover WHERE grant_id=?', (grant_id,)).fetchone()
            if existing:
                reply['handoverReady'] = {**json.loads(existing[0]), 'signature': existing[1]}
            else:
                offer = {
                    'kind': 'ready', 'epoch': epoch, 'grantId': grant_id,
                    'sender': 'phone', 'recipient': 'desktop',
                    'fromRevision': auth['revision'], 'revision': auth['revision'] + 1,
                    'cursor': cursor, 'head': head,
                }
                sig = _sign_witness_payload(self, offer)
                db.execute(
                    'INSERT OR REPLACE INTO authority_handover VALUES(?,?,?,?,?,?,?,?)',
                    (grant_id, 'ready:phone->desktop', auth['revision'] + 1, cursor, head, canonical(offer), sig, datetime.now(timezone.utc).isoformat()),
                )
                reply['handoverReady'] = {**offer, 'signature': sig}
        auth = self.authority_summary(db)
        reply['authority'] = {
            'holder': auth['holder'], 'revision': auth['revision'],
            'grantId': auth['grantId'], 'cursor': cursor, 'head': head,
            'pendingTarget': auth['pendingTarget'],
        }

    def _confirm_promotion_ack(self, db, epoch, peer_key, ack, cursor, head):
        auth = self.authority_summary(db)
        payload = {
            'kind': 'promote-ack', 'epoch': epoch, 'grantId': ack['grantId'],
            'from': 'phone', 'to': 'desktop', 'revision': 1,
            'cursor': ack['cursor'], 'head': ack['head'],
        }
        _verify_witness_sig(peer_key, payload, ack['signature'])
        require(ack['cursor'] == cursor and ack['head'] == head, 'Synchronize records before activating Windows.')
        if auth['revision'] == 0:
            db.execute(
                "UPDATE authority_state SET holder='desktop',revision=1,grant_id=?,head=?,cursor=?,pending_target='',updated=? WHERE id=1",
                (ack['grantId'], head, cursor, datetime.now(timezone.utc).isoformat()),
            )
            self._needs_seal_after_commit = True

    def _grant_to_phone(self, db, epoch, peer_key, ready, cursor, head):
        auth = self.authority_summary(db)
        grant_id = ready['grantId']
        require(str(UUID(grant_id)) == grant_id, 'Invalid handover identifier.')
        saved = db.execute('SELECT grant_payload,signature FROM authority_handover WHERE grant_id=?', (grant_id,)).fetchone()
        if saved:
            return {**json.loads(saved[0]), 'signature': saved[1]}
        require(auth['holder'] == 'desktop', 'Windows does not hold active authority to surrender.')
        next_rev = auth['revision'] + 1
        expected_ready = {
            'kind': 'ready', 'epoch': epoch, 'grantId': grant_id,
            'sender': 'desktop', 'recipient': 'phone',
            'fromRevision': auth['revision'], 'revision': next_rev,
            'cursor': cursor, 'head': head,
        }
        require(
            all(ready.get(k) == v for k, v in expected_ready.items()),
            'Synchronize and confirm matching ledger state before handing billing to phone.',
        )
        _verify_witness_sig(peer_key, expected_ready, ready['signature'])
        grant = {
            'kind': 'grant', 'epoch': epoch, 'grantId': grant_id,
            'from': 'desktop', 'to': 'phone',
            'fromRevision': auth['revision'], 'revision': next_rev,
            'cursor': cursor, 'head': head,
        }
        sig = _sign_witness_payload(self, grant)
        now_iso = datetime.now(timezone.utc).isoformat()
        db.execute(
            "UPDATE authority_state SET holder='phone',revision=?,grant_id=?,head=?,cursor=?,pending_target='',updated=? WHERE id=1",
            (next_rev, grant_id, head, cursor, now_iso),
        )
        db.execute(
            'INSERT INTO authority_handover VALUES(?,?,?,?,?,?,?,?)',
            (grant_id, 'desktop->phone', next_rev, cursor, head, canonical(grant), sig, now_iso),
        )
        self._needs_seal_after_commit = True
        return {**grant, 'signature': sig}

    def _accept_handover_grant_to_desktop(self, db, epoch, peer_key, grant, cursor, head):
        auth = self.authority_summary(db)
        grant_id = grant['grantId']
        if auth['holder'] == 'desktop' and auth['grantId'] == grant_id and auth['revision'] == grant.get('revision'):
            return
        require(auth['holder'] == 'phone', 'Windows already holds active billing authority.')
        next_rev = auth['revision'] + 1
        expected = {
            'kind': 'grant', 'epoch': epoch, 'grantId': grant_id,
            'from': 'phone', 'to': 'desktop',
            'fromRevision': auth['revision'], 'revision': next_rev,
            'cursor': cursor, 'head': head,
        }
        require(all(grant.get(k) == v for k, v in expected.items()), 'Stale or mismatched authority handover rejected.')
        _verify_witness_sig(peer_key, expected, grant['signature'])
        now_iso = datetime.now(timezone.utc).isoformat()
        db.execute(
            "UPDATE authority_state SET holder='desktop',revision=?,grant_id=?,head=?,cursor=?,pending_target='',updated=? WHERE id=1",
            (next_rev, grant_id, head, cursor, now_iso),
        )
        db.execute(
            'INSERT OR IGNORE INTO authority_handover VALUES(?,?,?,?,?,?,?,?)',
            (grant_id, 'phone->desktop', next_rev, cursor, head, canonical(expected), grant['signature'], now_iso),
        )
        self._needs_seal_after_commit = True

    def decorate_reply(self, db, message, reply, *, peer_key=None, epoch=None):
        self.record_proposal(db, message, reply)
        reply['wakeRevision'] = self.wake_revision
        if message.get('billing') != 2:
            return reply
        is_v2 = message.get('authorityProtocol', 1) >= AUTHORITY_PROTOCOL
        changes = message.get('catalogChanges', [])
        require(isinstance(changes, list) and len(changes) <= 12, 'Invalid catalog update batch.')
        acknowledgements = {}
        for change in changes:
            op = change['op']
            require(str(UUID(op)) == op and change['kind'] in ('products', 'customers') and
                    isinstance(change.get('value'), dict) and type(change.get('archive')) in (bool, type(None)),
                    'Invalid catalog update.')
            key = change.get('id')
            require((key is None and change.get('revision') is None and change.get('archive') is None) or
                    (isinstance(key, str) and str(UUID(key)) == key and
                     isinstance(change.get('revision'), str) and len(change['revision']) == 64),
                    'Invalid catalog revision.')
            body = storage_encode(change)
            require(len(body) <= 4096, 'Catalog update exceeds the size limit.')
            db.execute('INSERT OR IGNORE INTO catalog_updates VALUES(?,?,NULL)', (op, body))
            saved, result = db.execute('SELECT body,reply FROM catalog_updates WHERE op=?', (op,)).fetchone()
            require(body == saved, 'A catalog operation was replayed with different content.')
            if result:
                acknowledgements[op] = json.loads(result)
        cursor = reply['cursor']
        prof_row = db.execute('SELECT revision,snapshot FROM mobile_profiles ORDER BY revision DESC LIMIT 1').fetchone()
        active_revision, profile = (prof_row[0], json.loads(prof_row[1])) if prof_row else (0, EMPTY_PROFILE)
        profile_capable = message.get('profileProtocol') == 1
        if profile_capable and active_revision >= 1:
            profile_cursor = message.get('profileRevision', 1)
            min_prof = 0 if self.edition == 'public' else 1
            require(type(profile_cursor) is int and min_prof <= profile_cursor <= active_revision,
                    'Business profile recovery requires review.')
        if self.edition == 'public' and active_revision == 0 and isinstance(message.get('profile'), dict):
            try:
                imported = profile_data(message['profile'], complete=True)
                expected_series = PRODUCTION_SERIES if self.store_mode == PRODUCTION else TEST_SERIES
                if imported.get('series') == expected_series:
                    offered_revision = message.get('profileRevision', 1)
                    require(type(offered_revision) is int and 1 <= offered_revision <= 2**31 - 1,
                            'Invalid business profile revision.')
                    active_revision = offered_revision
                    profile = imported
                    db.execute('INSERT OR IGNORE INTO mobile_profiles VALUES(?,?)', (active_revision, storage_encode(imported)))
            except BillingError:
                pass
        requests = db.execute("""SELECT b.uuid,b.day,b.draft,coalesce(p.revision,1) FROM billing_requests b
            LEFT JOIN receipts r USING(uuid) LEFT JOIN request_profiles p USING(uuid)
            WHERE r.cursor IS NULL AND b.day=? ORDER BY b.rowid LIMIT 1""", (self.today(),)).fetchall()
        if not profile_capable:
            requests = [row for row in requests if row[3] == 1]
        if message.get('libraryProtocol') == 1:
            offset = message.get('libraryCursor', 0)
            ceiling = db.execute('SELECT seq FROM catalog_clock WHERE id=1').fetchone()[0]
            require(type(offset) is int and 0 <= offset <= ceiling, 'Library cursor requires recovery review.')
            records = db.execute('SELECT kind,id,body,seq FROM catalog_mirror WHERE seq>? ORDER BY seq LIMIT 60',
                                 (offset,)).fetchall()
            catalog_data = {'libraryPage': {'cursor': records[-1][3] if records else ceiling,
                            'head': ceiling, 'rows': [[kind, key, json.loads(body) if body else None, seq]
                                                      for kind, key, body, seq in records]}}
            archive_offset = message.get('archiveCursor', 0)
            require(type(archive_offset) is int and archive_offset >= 0, 'Invalid archive cursor.')
            archive_rows = db.execute('SELECT rowid,uuid FROM archive_receipts WHERE rowid>? ORDER BY rowid LIMIT 200',
                                      (archive_offset,)).fetchall()
            catalog_data['archivePage'] = {'cursor': archive_rows[-1][0] if archive_rows else archive_offset,
                                            'ids': [row[1] for row in archive_rows]}
        else:
            directory = {kind: [json.loads(row[0]) for row in db.execute(
                'SELECT body FROM catalog_mirror WHERE kind=? AND body IS NOT NULL ORDER BY id LIMIT 400', (kind,))]
                for kind in ('products', 'customers')}
            revision = sha256(storage_encode(directory).encode('utf-8')).hexdigest()
            catalog_data = ({'catalogRevision': revision} if message.get('catalogRevision') == revision else
                            {'catalogRevision': revision, **directory})
            catalog_data['archived'] = [row[0] for row in db.execute('SELECT uuid FROM archive_receipts')]
        wanted = [row[0] for row in db.execute("""SELECT r.uuid FROM receipts r
            LEFT JOIN archive_receipts a USING(uuid) LEFT JOIN mobile_documents m USING(uuid)
            WHERE a.uuid IS NULL AND json_extract(r.record,'$.originalSource')=?
            AND (m.uuid IS NULL OR m.received<m.size) ORDER BY r.cursor LIMIT 2""", (ORIGINAL_PROTOCOL,)).fetchall()]
        proof = {}
        if message.get('updateRecovery') is True and cursor == message['cursor']:
            backup = db.execute('SELECT cursor,head,checked FROM update_recovery WHERE id=1').fetchone()
            age = (self.clock() - datetime.fromisoformat(backup[2])).total_seconds() if backup else None
            if backup and backup[:2] == (cursor, reply['head']) and 0 <= age <= 120:
                proof = {'updateRecovery': {'cursor': cursor, 'head': reply['head'], 'checked': backup[2]}}
            else:
                db.execute('INSERT OR REPLACE INTO update_recovery_request VALUES(1,?)', (cursor,))
        numbering_sync = self.sync_numbering(db, message)
        pref_row = db.execute('SELECT readable_customer_names FROM sync_preferences WHERE id=1').fetchone()
        readable_names = bool(pref_row[0]) if pref_row else True

        desktop_events = []
        has_more_events = False
        desktop_originals_wanted = []
        if is_v2:
            phone_cursor = message['cursor']
            if cursor > phone_cursor:
                budget_bytes = 220 * 1024
                used_bytes = 0
                rows = db.execute('SELECT record,digest FROM receipts WHERE cursor>? ORDER BY cursor LIMIT 24',
                                  (phone_cursor,)).fetchall()
                for idx, (rec_raw, rec_dig) in enumerate(rows):
                    cost = len(rec_raw.encode('utf-8')) + len(rec_dig) + 32
                    if desktop_events and used_bytes + cost > budget_bytes:
                        has_more_events = True
                        break
                    desktop_events.append({'record': rec_raw, 'digest': rec_dig})
                    used_bytes += cost
                else:
                    if len(rows) == 24 and db.execute('SELECT 1 FROM receipts WHERE cursor>? LIMIT 1 OFFSET 24', (phone_cursor,)).fetchone():
                        has_more_events = True
            cached = set(message.get('cachedDesktopOriginals', []))
            orig_rows = db.execute(
                "SELECT r.uuid, a.digest FROM receipts r JOIN archive_receipts a USING(uuid) "
                "WHERE json_extract(r.record,'$.originalSource')=? ORDER BY r.cursor",
                (DESKTOP_ORIGINAL_PROTOCOL,),
            ).fetchall()
            desktop_originals_wanted = [{'id': key, 'sha256': dig} for key, dig in orig_rows if key not in cached][:12]
            self._apply_handover_messages(db, message, reply, peer_key, epoch, wanted, has_more_events)

        return {**reply, **proof, **numbering_sync, 'edition': self.edition, 'mode': self.store_mode, 'billing': 2, 'profile': profile if profile_capable else PROFILE,
                'preferences': {'readableCustomerNames': readable_names},
                **({'profileRevision': active_revision} if profile_capable else {}), **catalog_data,
                'catalogReplies': acknowledgements, 'originalsWanted': wanted,
                **({'desktopEvents': desktop_events, 'hasMoreEvents': has_more_events,
                    'desktopOriginalsAvailable': desktop_originals_wanted} if is_v2 else {}),
                'requests': [dict(id=ident, date=day, draft=json.loads(draft),
                                  **({'profile': self.profile_at(db, rev), 'profileRevision': rev} if profile_capable else {}))
                             for ident, day, draft, rev in requests] if (not is_v2 or self.authority_summary(db)['holder'] == 'phone') and cursor == message['cursor'] else []}

    def record_proposal(self, db, message, reply):
        db.execute('DELETE FROM authority_proposal')
        reason = self.proposal_problem(db, message, reply)
        db.execute('INSERT OR REPLACE INTO authority_diagnostic VALUES(1,?)', (reason,))

    def proposal_problem(self, db, message, reply):
        if message.get('billing') != 2:
            return 'The paired phone has not reported a billing sequence.'
        if reply['cursor'] != message['cursor']:
            return 'Waiting for records to finish synchronizing.'
        proposal = message.get('authorityNext')
        day = self.today()
        if not isinstance(proposal, dict):
            return 'Open Billing Studio on the paired phone to confirm its next number.'
        if proposal.get('day') != day:
            return 'The phone and Windows must agree on the current invoice date.'
        if type(proposal.get('ordinal')) is not int:
            return 'The phone did not report a valid next number.'
        calendar_day = datetime.fromisoformat(day)
        year = calendar_day.year - (calendar_day.month < 4)
        last = db.execute('SELECT year,ordinal FROM receipts ORDER BY cursor DESC LIMIT 1').fetchone()
        if last and last[0] > year:
            return 'The current financial year is already closed.'
        expected = (last[1] + 1 if last[0] == year else 1) if last else db.execute(
            'SELECT seed FROM pilot').fetchone()[0]
        if proposal['ordinal'] == expected:
            db.execute('INSERT INTO authority_proposal VALUES(1,?,?,?,?,?)',
                       (day, expected, reply['cursor'], reply['head'], datetime.now(timezone.utc).isoformat()))
            return ''
        return 'The phone’s next number does not match the verified receipt history.'

    def validate_receipt(self, db, receipt):
        if receipt.get('billing') != 2:
            return super().validate_receipt(db, receipt)
        origin = receipt.get('originalSource')
        require(
            origin is None
            or (origin == ORIGINAL_PROTOCOL and receipt['source'] == 'phone')
            or (origin == DESKTOP_ORIGINAL_PROTOCOL and receipt['source'] == 'desktop'),
            'Invalid original PDF authority.',
        )
        revision = receipt.get('profileRevision', 1)
        expected_series = PRODUCTION_SERIES if self.store_mode == PRODUCTION else TEST_SERIES
        if self.edition == 'public' and receipt['source'] == 'phone' and db.execute('SELECT COUNT(*) FROM mobile_profiles').fetchone()[0] == 0:
            approved_profile = profile_data(receipt['profile'], complete=True)
            require(approved_profile['series'] == expected_series, 'This linked profile does not match the active invoice series.')
            db.execute('INSERT INTO mobile_profiles VALUES(?,?)', (revision, storage_encode(approved_profile)))
        else:
            approved_profile = self.profile_at(db, revision)
        draft, profile, result = final_values(receipt['draft'], approved_profile)
        from .web import wire_result
        expected_synthetic = self.store_mode != PRODUCTION
        expected_template = PRODUCTION_TEMPLATE if self.store_mode == PRODUCTION else TEMPLATE
        require(receipt['profile'] == profile and draft['id'] == receipt['id'] and draft['date'] == receipt['date'] and
                receipt['synthetic'] is expected_synthetic and receipt['calculationVersion'] == VERSION and
                receipt['templateVersion'] == expected_template and receipt['result'] == wire_result(result) and
                receipt['grossPaise'] == str(result['totals']['gross']) and receipt['taxPaise'] == str(result['totals']['tax']) and
                receipt['words'] == amount_words(result['totals']['gross']) and not draft.get('correction_of'),
                'The invoice does not match the approved financial rules.')
        if receipt['source'] == 'desktop' and origin != DESKTOP_ORIGINAL_PROTOCOL:
            queued = db.execute('SELECT draft FROM billing_requests WHERE uuid=?', (receipt['id'],)).fetchone()
            bound = db.execute('SELECT revision FROM request_profiles WHERE uuid=?', (receipt['id'],)).fetchone()
            require(queued and json.loads(queued[0]) == draft and revision == (bound[0] if bound else 1),
                    'The committed invoice does not match the desktop request.')

    def mobile_original(self, payload, signature):
        message = json.loads(payload)
        common = {'epoch', 'nonce'}
        fields = common | {'id', 'template', 'sha256', 'size'}
        require(set(message) - {'edition'} in (common, fields, fields | {'offset', 'bytes'}), 'Invalid document upload.')
        nonce = message['nonce']
        require(str(UUID(nonce)) == nonce, 'Invalid document request nonce.')
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            self.authenticate(db, payload, signature, message)
            if set(message) - {'edition'} == common:
                return {'nonce': nonce, 'protocol': 1}
            key, digest, size = message['id'], message['sha256'], message['size']
            require(re.fullmatch(r'[0-9a-f]{64}', digest) and type(size) is int and 100 < size <= DOCUMENT_LIMIT,
                    'Invalid original PDF metadata.')
            row = db.execute('SELECT record FROM receipts WHERE uuid=?', (key,)).fetchone()
            require(row is not None, 'The signed invoice must arrive before its original.')
            receipt = json.loads(row[0])
            require(receipt.get('originalSource') == ORIGINAL_PROTOCOL and receipt['templateVersion'] == message['template'],
                    'The document does not match its signed invoice.')
            db.execute('INSERT OR IGNORE INTO mobile_documents(uuid,digest,size) VALUES(?,?,?)', (key, digest, size))
            held, length, received = db.execute(
                'SELECT digest,size,received FROM mobile_documents WHERE uuid=?', (key,)).fetchone()
            require((held, length) == (digest, size), 'A different original is already bound to this invoice.')
            if 'offset' in message:
                offset = message['offset']
                require(type(offset) is int and 0 <= offset <= received and offset < size and offset % DOCUMENT_BLOCK == 0,
                        'Invalid original upload offset.')
                block = b64decode(message['bytes'], validate=True)
                require(len(block) == min(DOCUMENT_BLOCK, size - offset), 'Invalid original upload block length.')
                if offset < received:
                    prior = db.execute('SELECT contents FROM mobile_document_blocks WHERE uuid=? AND offset=?',
                                       (key, offset)).fetchone()
                    require(prior == (block,), 'A retransmitted document block differs.')
                else:
                    require(offset or block.startswith(b'%PDF-'), 'The original is not a PDF.')
                    db.execute('INSERT INTO mobile_document_blocks VALUES(?,?,?)', (key, offset, block))
                    received += len(block)
                    if received == size:
                        self.checked_upload(db, key, digest, size)
                    db.execute('UPDATE mobile_documents SET received=? WHERE uuid=?', (received, key))
            return {'nonce': nonce, 'offset': received}

    @staticmethod
    def checked_upload(db, key, digest, size):
        blocks = db.execute('SELECT contents FROM mobile_document_blocks WHERE uuid=? ORDER BY offset', (key,))
        data = b''.join(row[0] for row in blocks)
        require(len(data) == size and sha256(data).hexdigest() == digest, 'The uploaded original failed SHA-256 verification.')
        return data

    def received_original(self, key):
        with closing(self.connect()) as db, db:
            db.execute('BEGIN')
            held = db.execute('SELECT digest,size FROM mobile_documents WHERE uuid=? AND size=received', (key,)).fetchone()
            return None if held is None else (self.checked_upload(db, key, *held), held[0])

    def original(self, payload, signature):
        message = json.loads(payload)
        require(set(message) - {'edition'} == {'id', 'epoch', 'nonce', 'offset'}, 'Invalid document request.')
        with closing(self.connect()) as db:
            self.authenticate(db, payload, signature, message)
            row = db.execute('SELECT path,digest FROM archive_receipts WHERE uuid=?', (message['id'],)).fetchone()
        if row is None:
            return {'nonce': message['nonce'], 'pending': True}
        path = Path(row[0])
        base = self.root.parent
        root = next((cand for cand in (base / 'store' / 'invoices', base / 'Store' / 'invoices') if cand.is_dir()), base / 'store' / 'invoices')
        require(path.resolve() == path and root in path.parents and path.is_file(), 'Original PDF is unavailable.')
        size = path.stat().st_size
        offset = message['offset']
        require(100 < size <= 16 * 1024 * 1024 and type(offset) is int and 0 <= offset < size,
                'Invalid original PDF range.')
        require(file_hash(path) == row[1], 'The archived PDF failed its checksum.')
        with path.open('rb') as original:
            original.seek(offset)
            data = original.read(128 * 1024)
        return {'nonce': message['nonce'], 'id': message['id'], 'offset': offset, 'size': size,
                'sha256': row[1], 'bytes': b64encode(data).decode('ascii')}

    def require_access(self):
        with closing(self.connect()) as db:
            self.check_access(db)


class MobileLink:
    def __init__(self, folder, *, lab=False, seed=1, edition=None, store_mode=None):
        require(seed == 1 or (lab and seed == 6), "The acceptance sequence belongs to an isolated test witness.")
        self.edition = edition or ('private' if lab else edition_id())
        require(is_valid_edition_id(self.edition), 'Unsupported Desktop Link edition.')
        self.net = _edition_network(self.edition)
        self.folder = folder
        self.lab = lab
        self.server = self.worker = self.discovery = self.offer = None
        self.error = ''
        self.import_error = ''
        self.retry_after = {}
        self.next_network_check = 0
        self.session_started = None
        folder.mkdir(parents=True, exist_ok=True)
        require(folder.resolve() == folder, 'The pilot witness folder must be local and unredirected.')
        self.witness = IntegratedWitness(folder, seed, edition=self.edition, store_mode=store_mode)
        with closing(self.witness.connect()) as db:
            listen, enabled, revoked = db.execute('SELECT listen,enabled,revoked FROM link_settings').fetchone()
        if enabled and not revoked:
            try:
                self.refresh_network()
            except (OSError, ValueError) as error:
                self.error = str(error)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def addresses(self):
        return ['127.0.0.1'] if self.lab else local_addresses()

    def refresh_network(self):
        if self.lab:
            with closing(self.witness.connect()) as db:
                address, enabled = db.execute('SELECT listen,enabled FROM link_settings').fetchone()
            if enabled and self.server is None:
                self.start(address)
            return
        if monotonic() < self.next_network_check:
            return
        self.next_network_check = monotonic() + 4
        with closing(self.witness.connect()) as db:
            address, enabled, revoked, last_sync = db.execute('SELECT listen,enabled,revoked,last_sync FROM link_settings').fetchone()
            paired = db.execute('SELECT 1 FROM enrollment').fetchone() is not None
            adapter = db.execute('SELECT name FROM link_adapter WHERE id=1').fetchone()
        if not enabled or revoked:
            return
        available = set(self.addresses())
        adapters = ifaddr.get_adapters()
        if adapter:
            available &= {ip.ip for card in adapters if card.name == adapter[0]
                          for ip in card.ips if isinstance(ip.ip, str)}
        target = address if address in available else next(iter(available)) if adapter and len(available) == 1 else None
        if target is None:
            self.close()
            self.error = 'The selected local network is unavailable. Select the network in Desktop Link when it returns.'
        elif self.server is None or self.server.server_address[0] != target:
            try:
                self.start(target)
                with closing(self.witness.connect()) as db, db:
                    db.execute('UPDATE link_settings SET listen=? WHERE id=1', (target,))
            except (OSError, ValueError) as error:
                self.error = str(error)
        recent = self.fresh_exchange(last_sync, 16)
        if paired and not recent and self.offer and self.server and target:
            matches = [card for card in adapters if any(entry.ip == target for entry in card.ips)]
            if len(matches) == 1:
                try:
                    self.offer.send(matches[0])
                except (OSError, ValueError):
                    pass  # mDNS and manual TLS connection remain available.

    def start(self, address):
        self.witness.require_access()
        require(address in self.addresses(), 'Select an active private Wi-Fi address.')
        self.close()
        with closing(self.witness.connect()) as db:
            previous = db.execute('SELECT port FROM link_endpoint WHERE id=1').fetchone()
        try:
            server = tls_endpoint(self.witness, address, previous[0] if previous else 0)
        except OSError:
            if not previous:
                raise
            server = tls_endpoint(self.witness, address, 0)
        try:
            if not self.lab:
                discovery = None
                try:
                    discovery = Zeroconf(interfaces=[address], ip_version=IPVersion.V4Only)
                    service = self.net['nsdService']
                    host_tag = self.witness.pin[:12]
                    host_slug = 'counter-037' if self.edition == 'public' else 'counter-mobile'
                    discovery.register_service(ServiceInfo(service, f"{self.net['nsdPrefix']} {host_tag}.{service}",
                        addresses=[ipaddress.IPv4Address(address).packed], port=server.server_port,
                        server=f'{host_slug}-{host_tag}.local.'))
                except (OSError, ValueError):
                    if discovery:
                        discovery.close()
                    self.error = 'Local discovery is limited. Use the address shown in Desktop Link if needed.'
                else:
                    self.discovery = discovery
                    self.error = ''
                try:
                    self.offer = DiscoveryOffer(
                        address, server.server_port, self.witness.cert, self.witness.key,
                        discovery_port=self.net['discoveryPort'], marker=self.net['discoveryMarker'],
                    )
                except (OSError, ValueError):
                    self.offer = None
            self.server = server
            with closing(self.witness.connect()) as db, db:
                db.execute('INSERT INTO link_endpoint VALUES(1,?) ON CONFLICT(id) DO UPDATE SET port=excluded.port',
                           (server.server_port,))
            self.session_started = datetime.now(timezone.utc)
            self.worker = Thread(target=server.serve_forever, name='counter-private-link', daemon=True)
            self.worker.start()
        except BaseException:
            if self.discovery:
                self.discovery.close()
                self.discovery = None
            server.server_close()
            self.server = self.worker = None
            raise

    def close(self):
        self.offer = None
        self.session_started = None
        self.witness.notify_phone()
        if self.discovery:
            self.discovery.close()
            self.discovery = None
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.worker.join()
            self.server = self.worker = None
        self.witness.deadline = 0

    def fresh_exchange(self, timestamp, seconds):
        if not timestamp or self.session_started is None:
            return False
        confirmed = datetime.fromisoformat(timestamp)
        age = datetime.now(timezone.utc) - confirmed
        return confirmed >= self.session_started and timedelta(0) <= age < timedelta(seconds=seconds)

    def status(self):
        with closing(self.witness.connect()) as db:
            listen, _, last_sync, revoked = db.execute('SELECT listen,enabled,last_sync,revoked FROM link_settings').fetchone()
            peer = db.execute('SELECT peer FROM enrollment').fetchone()
            count = db.execute('SELECT count(*) FROM receipts').fetchone()[0]
            today = self.witness.today()
            pending_total = db.execute('SELECT count(*) FROM billing_requests LEFT JOIN receipts USING(uuid) WHERE receipts.cursor IS NULL').fetchone()[0]
            pending_today = db.execute('SELECT count(*) FROM billing_requests LEFT JOIN receipts USING(uuid) WHERE receipts.cursor IS NULL AND day=?', (today,)).fetchone()[0]
            auth = self.witness.authority_summary(db)
        recent = self.fresh_exchange(last_sync, 50)
        port = self.server.server_port if self.server else None
        outbound = max(0, auth['cursor'] - auth['peerCursor']) if auth['paired'] else 0
        return {'addresses': self.addresses(), 'address': listen, 'port': port,
                'status': 'revoked' if revoked else 'connected' if recent and port else
                          'waiting' if peer and port else 'pairing' if port else 'stopped',
                'device': sha256(peer[0]).hexdigest()[:12] if peer else None,
                'lastSync': last_sync, 'witnessed': count, 'pending': pending_total,
                'pendingToday': pending_today, 'expiredRequests': max(0, pending_total - pending_today),
                'authority': 'Windows' if auth['holder'] == 'desktop' else 'Phone',
                'authorityHolder': auth['holder'], 'authorityRevision': auth['revision'],
                'pendingTarget': auth['pendingTarget'], 'outboundPending': outbound,
                'legacyMode': auth['legacyMode'], 'protocolVersion': auth['protocolVersion'],
                'conflicts': auth['conflicts'], 'conflictCount': auth['conflictCount'],
                'sealError': auth['sealError'],
                'dpapiProtected': (self.witness.root / 'witness.dpapi').is_file(),
                'edition': self.edition,
                'canSwitchToPhone': bool(recent and port and not revoked and auth['paired'] and not auth['legacyMode'] and auth['holder'] == 'desktop' and auth['conflictCount'] == 0 and outbound == 0 and pending_today == 0),
                'canSwitchToWindows': bool(recent and port and not revoked and auth['paired'] and not auth['legacyMode'] and auth['holder'] == 'phone' and auth['conflictCount'] == 0 and pending_today == 0),
                'error': self.error or self.import_error or auth['sealError'] or (auth['conflicts'][0]['detail'] if auth['conflicts'] else '')}

    def authority_status(self):
        with closing(self.witness.connect()) as db:
            return self.witness.authority_summary(db)

    def number_status(self, day):
        today = self.witness.today()
        with closing(self.witness.connect()) as db, db:
            db.execute('BEGIN')
            proposal = db.execute('SELECT day,ordinal,cursor,digest,confirmed FROM authority_proposal').fetchone()
            revoked = db.execute('SELECT revoked FROM link_settings WHERE id=1').fetchone()[0]
            pending = db.execute("""SELECT 1 FROM billing_requests LEFT JOIN receipts USING(uuid)
                WHERE receipts.uuid IS NULL AND day=? LIMIT 1""", (today,)).fetchone()
            last = db.execute('SELECT year,ordinal FROM receipts ORDER BY cursor DESC LIMIT 1').fetchone()
            fiscal_start = int(today[:4]) - (int(today[5:7]) < 4)
            target_year = int(day[:4]) - (int(day[5:7]) < 4) if isinstance(day, str) and len(day) >= 10 and day[:4].isdigit() and day[5:7].isdigit() else fiscal_start
            cfg_rev, cfg, cfg_reason, cfg_updated = self.witness.active_numbering(db, target_year)
            pending_cfg = db.execute('SELECT base_revision,snapshot,reason,updated FROM numbering_pending WHERE year=?', (target_year,)).fetchone()
            year_last_row = db.execute('SELECT max(ordinal) FROM receipts WHERE year=?', (target_year,)).fetchone()
            year_last = year_last_row[0] if year_last_row and year_last_row[0] else 0
            today_cfg_rev, today_cfg, _, _ = self.witness.active_numbering(db, fiscal_start)
            today_last_row = db.execute('SELECT max(ordinal) FROM receipts WHERE year=?', (fiscal_start,)).fetchone()
            today_last = today_last_row[0] if today_last_row and today_last_row[0] else 0
            head = self.witness.head(db)
            auth = self.witness.authority_summary(db)
        floor = max(cfg.get('initial', 1), year_last + 1)
        preview = [format_linked_number(floor + offset, cfg) for offset in range(5)]
        closed_year = bool(last and target_year < last[0])
        if auth['holder'] == 'desktop':
            usable = not revoked and auth['conflictCount'] == 0 and not auth['sealError'] and not closed_year
            next_val = format_linked_number(floor, cfg) if usable else None
            today_floor = max(today_cfg.get('initial', 1), today_last + 1)
            today_next = format_linked_number(today_floor, today_cfg) if (not revoked and auth['conflictCount'] == 0 and not auth['sealError']) else None
            summary = {
                'next': [next_val] if next_val else [], 'currentNext': today_next,
                'businessDate': today, 'dateMismatch': day != today, 'year': fiscal_start,
                'lastKnown': next_val,
                'lastIssued': format_linked_number(last[1], today_cfg) if last and last[0] == fiscal_start else None,
                'lastIssuedOrdinal': today_last,
                'cursor': head[0], 'authority': 'Windows', 'authorityHolder': 'desktop',
                'authorityRevision': auth['revision'],
                'minimumWidth': cfg['padding'] if cfg['pad'] else 1,
                'revision': today_cfg_rev, 'config': today_cfg, 'locked': today_last > 0,
                'preview': preview, 'localAuthorized': usable,
                'pendingChange': None,
            }
            if revoked:
                summary['reason'] = 'Desktop Link access is revoked.'
            elif auth['sealError']:
                summary['reason'] = auth['sealError']
            elif auth['conflictCount'] > 0:
                summary['reason'] = auth['conflicts'][0]['detail']
            elif closed_year:
                summary['reason'] = 'This financial year is already closed.'
            return summary

        matches = proposal and proposal[0] == today and head == proposal[2:4]
        verified = bool(self.server and not revoked and not pending and matches and
                        self.fresh_exchange(proposal[4], 50))
        number = format_linked_number(proposal[1], today_cfg) if verified else None
        with closing(self.witness.connect()) as db:
            diagnostic = db.execute('SELECT reason FROM authority_diagnostic').fetchone()
        today_floor = max(today_cfg.get('initial', 1), today_last + 1)
        today_preview = [format_linked_number(today_floor + offset, today_cfg) for offset in range(5)]
        last_known = format_linked_number(proposal[1], today_cfg) if matches and not revoked else (
            format_linked_number(today_floor, today_cfg) if auth['paired'] and not auth['legacyMode'] else None
        )
        summary = {'next': [number] if number and day == today else [], 'currentNext': number,
                   'businessDate': today, 'dateMismatch': day != today, 'year': fiscal_start,
                   'lastKnown': last_known,
                   'lastIssued': format_linked_number(last[1], today_cfg) if last and last[0] == fiscal_start else None,
                   'lastIssuedOrdinal': today_last,
                   'cursor': head[0], 'authority': 'Android', 'authorityHolder': 'phone',
                   'authorityRevision': auth['revision'],
                   'minimumWidth': today_cfg['padding'] if today_cfg['pad'] else 1,
                   'revision': today_cfg_rev, 'config': today_cfg, 'locked': today_last > 0,
                   'preview': today_preview, 'localAuthorized': False,
                   'pendingChange': ({'baseRevision': pending_cfg[0], **json.loads(pending_cfg[1]),
                                      'reason': pending_cfg[2], 'updated': pending_cfg[3]} if pending_cfg else None)}
        if not auth['legacyMode']:
            summary['lastKnown'] = format_linked_number(today_floor, today_cfg)
        if day != today:
            summary['reason'] = 'Update this draft to the current Asia/Kolkata business date before finalizing.'
        elif revoked:
            summary['reason'] = 'Desktop Link access is revoked.'
        elif auth['sealError']:
            summary['reason'] = auth['sealError']
        elif auth['conflictCount'] > 0:
            summary['reason'] = auth['conflicts'][0]['detail']
        elif pending:
            summary['reason'] = 'Waiting for the phone to finalize a queued draft.'
        elif not auth['legacyMode']:
            summary['reason'] = 'Phone holds active billing authority. Save draft locally, or connect Phone and return billing to Windows.'
        elif not self.server:
            summary['reason'] = 'Desktop Link is paused. Drafts can still be saved.'
        elif not verified:
            summary['reason'] = (diagnostic and diagnostic[0]) or 'Waiting for a fresh number from the paired phone.'
        return summary

    def preview_numbering(self, data):
        year = data.get('year')
        if type(year) is not int:
            today = self.witness.today()
            year = int(today[:4]) - (int(today[5:7]) < 4)
        with closing(self.witness.connect()) as db:
            cur_rev, cur_cfg, _, _ = self.witness.active_numbering(db, year)
            last_row = db.execute('SELECT max(ordinal) FROM receipts WHERE year=?', (year,)).fetchone()
            last_ord = last_row[0] or 0
        config, reason, preview = validate_numbering_request(year, data, cur_cfg, cur_rev, last_ord)
        return {'year': fy_label(year), 'fiscalYear': year, 'revision': cur_rev,
                'config': config, 'reason': reason, 'next': preview, 'locked': last_ord > 0,
                'lastIssued': format_linked_number(last_ord, cur_cfg) if last_ord > 0 else None,
                'series': 'TST'}

    def save_numbering(self, data):
        require(data.get('confirmed') is True, 'Confirm the invoice numbering review before saving.')
        year = data.get('year')
        if type(year) is not int:
            today = self.witness.today()
            year = int(today[:4]) - (int(today[5:7]) < 4)
        with closing(self.witness.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            auth = self.witness.authority_summary(db)
            require(not auth['revoked'] and auth['conflictCount'] == 0 and not auth['sealError'],
                    auth['sealError'] or 'Resolve Desktop Link alerts before updating numbering.')
            cur_rev, cur_cfg, _, _ = self.witness.active_numbering(db, year)
            last_row = db.execute('SELECT max(ordinal) FROM receipts WHERE year=?', (year,)).fetchone()
            last_ord = last_row[0] or 0
            config, reason, preview = validate_numbering_request(year, data, cur_cfg, cur_rev, last_ord)
            now_iso = datetime.now(timezone.utc).isoformat()
            if auth['holder'] == 'desktop' and not auth['legacyMode']:
                db.execute('INSERT OR REPLACE INTO numbering_config VALUES(?,?,?,?,?)',
                           (year, cur_rev + 1, storage_encode(config), reason, now_iso))
                db.execute('DELETE FROM numbering_pending WHERE year=?', (year,))
                self.witness.notify_phone()
                return {**self.number_status(self.witness.today()), 'saved': True, 'queued': False, 'proposed': preview}
            if not auth['legacyMode']:
                recent = self.fresh_exchange(db.execute('SELECT last_sync FROM link_settings WHERE id=1').fetchone()[0], 50)
                require(bool(self.server and recent), 'Phone holds billing authority. Connect Desktop Link or return billing to Windows before editing numbering.')
            db.execute('INSERT OR REPLACE INTO numbering_pending VALUES(?,?,?,?,?)',
                       (year, cur_rev, storage_encode(config), reason, now_iso))
        self.witness.notify_phone()
        return {**self.number_status(self.witness.today()), 'queued': True, 'proposed': preview}

    def financial_status(self, store):
        with closing(self.witness.connect()) as db:
            rows = db.execute("""SELECT r.uuid,a.uuid IS NOT NULL FROM receipts r
                LEFT JOIN archive_receipts a USING(uuid) WHERE json_extract(r.record,'$.billing')=2""").fetchall()
        imported_ids = {row[0] for row in store.db.execute('SELECT id FROM invoices')}
        imported = sum(key in imported_ids for key, _ in rows)
        archived = sum(ready and key in imported_ids for key, ready in rows)
        return {'financialReceived': len(rows), 'financialImported': imported, 'originalsArchived': archived,
                'pendingImports': len(rows) - imported, 'pendingDocuments': imported - archived}

    def submitted_draft(self, key):
        with closing(self.witness.connect()) as db:
            row = db.execute('SELECT draft FROM billing_requests WHERE uuid=?', (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def finalize_bill(self, billing, raw):
        from .web import ADDRESS_WARNING, party_address_fits
        auth = self.authority_status()
        if auth['sealError']:
            raise BillingError(auth['sealError'])
        if auth['conflictCount'] > 0:
            raise BillingError('Conflicting financial history requires review in Desktop Link before finalizing.')
        if auth['revoked']:
            raise BillingError('Desktop Link access is revoked. Complete explicit recovery before issuing.')
        if auth['holder'] == 'desktop':
            return self.issue_local(billing, raw)
        if auth['legacyMode']:
            return self.queue_bill(billing, raw)
        if auth['revision'] == 0:
            raise BillingError('Connect Desktop Link once with your phone so Windows can activate local billing.')

        draft, profile, _ = final_values(raw, billing.store.profile())
        require(profile['series'] == billing.series and not draft.get('correction_of'),
                'Configure the business for this store before issuing.')
        require(party_address_fits(party_data(draft['party'])['address']), ADDRESS_WARNING)
        key = draft['id']
        existing_invoice = billing.store.invoice(key)
        if existing_invoice:
            return self._finish_local_archive(billing, existing_invoice['id'])
        previous = billing.store.get_draft(key)
        if previous is not None:
            require(previous == draft and raw.get('saved_revision') == draft['revision'],
                    'Save the current draft before finalizing.')

        if self.server is None:
            self.next_network_check = 0
            try:
                self.refresh_network()
            except (OSError, ValueError):
                pass
        if self.server is None:
            raise BillingError('Phone currently holds billing authority and Desktop Link is unavailable. Connect Desktop Link with Phone open, or finalize on Phone.')

        started_auto_handover = False
        with closing(self.witness.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            auth = self.witness.authority_summary(db)
            if auth['holder'] == 'phone':
                today_pending = db.execute(
                    "SELECT 1 FROM billing_requests LEFT JOIN receipts USING(uuid) WHERE receipts.uuid IS NULL AND day=? LIMIT 1",
                    (self.witness.today(),),
                ).fetchone()
                require(not today_pending, 'Complete or clear today’s queued phone request before finalizing on Windows.')
                last_sync = db.execute('SELECT last_sync FROM link_settings WHERE id=1').fetchone()[0]
                if not auth['pendingTarget']:
                    db.execute("UPDATE authority_state SET pending_target='desktop' WHERE id=1")
                    started_auto_handover = True
            else:
                last_sync = None

        if auth['holder'] == 'phone':
            self.witness.notify_phone()
            wait_seconds = 8.0 if (self.fresh_exchange(last_sync, 55) or self.witness.wait_slot.locked()) else 4.5
            deadline = monotonic() + wait_seconds
            last_nudge = monotonic()
            while monotonic() < deadline:
                current = self.authority_status()
                if (current['holder'] == 'desktop' or current['conflictCount'] > 0
                        or current['revoked'] or current['sealError']):
                    break
                if monotonic() - last_nudge >= 1.0:
                    self.witness.notify_phone()
                    last_nudge = monotonic()
                with self.witness.authority_condition:
                    remaining = deadline - monotonic()
                    if remaining > 0:
                        self.witness.authority_condition.wait(timeout=min(0.25, remaining))

        current = self.authority_status()
        if current['sealError']:
            raise BillingError(current['sealError'])
        if current['conflictCount'] > 0:
            raise BillingError('Conflicting financial history requires review in Desktop Link before finalizing.')
        if current['revoked']:
            raise BillingError('Desktop Link access is revoked. Complete explicit recovery before issuing.')
        if current['holder'] == 'desktop':
            self.drain(billing)
            return self.issue_local(billing, raw)

        if started_auto_handover:
            with closing(self.witness.connect()) as db, db:
                db.execute('BEGIN IMMEDIATE')
                row = db.execute('SELECT holder, pending_target FROM authority_state WHERE id=1').fetchone()
                if row and row[0] == 'phone' and row[1] == 'desktop':
                    db.execute("UPDATE authority_state SET pending_target='' WHERE id=1")
        raise BillingError('Phone currently holds billing authority and is currently unreachable. Bring COUNTER Mobile to foreground on Desktop Link, or finalize directly on Phone.')

    def ensure_desktop_archive(self, billing, invoice):
        if invoice is None or invoice['document']['status'] != 'ready':
            return
        original = billing.store.archived_document(invoice)
        if original is None:
            return
        checksum = invoice['document']['checksum']
        with closing(self.witness.connect()) as db, db:
            db.execute('INSERT OR IGNORE INTO archive_receipts VALUES(?,?,?)', (invoice['id'], str(original), checksum))

    def issue_local(self, billing, raw):
        from .web import ADDRESS_WARNING, party_address_fits, wire_record, wire_result
        store = billing.store
        draft, profile, result = final_values(raw, store.profile())
        if not billing.testing:
            check_production_issue(store, draft, profile)
        template_ver = PRODUCTION_TEMPLATE if not billing.testing else TEMPLATE
        require(profile['series'] == billing.series and not draft.get('correction_of'),
                'Configure the business for this store before issuing.')
        require(party_address_fits(party_data(draft['party'])['address']), ADDRESS_WARNING)
        key = draft['id']
        with self.witness.local_issue_lock:
            existing_invoice = store.invoice(key)
            if existing_invoice:
                return self._finish_local_archive(billing, existing_invoice['id'])
            previous = store.get_draft(key)
            if previous is not None:
                require(previous == draft and raw.get('saved_revision') == draft['revision'],
                        'Save the current draft before finalizing.')
            with closing(self.witness.connect()) as db, db:
                db.execute('BEGIN IMMEDIATE')
                auth = self.witness.authority_summary(db)
                require(not auth['sealError'], auth['sealError'] or 'Authority seal invalid.')
                require(auth['conflictCount'] == 0, 'Resolve Desktop Link financial conflicts before finalizing.')
                require(not auth['revoked'], 'Desktop Link access is revoked.')
                require(auth['holder'] == 'desktop', 'Windows does not currently hold billing authority.')
                committed = db.execute('SELECT record FROM receipts WHERE uuid=?', (key,)).fetchone()
                if committed:
                    receipt = json.loads(committed[0])
                    c_draft, c_profile, c_result = final_values(receipt['draft'], receipt['profile'])
                    require(c_draft == draft and c_profile == profile and c_result == result,
                            'This invoice ID already holds a different financial record.')
                else:
                    now_dt = self.witness.clock()
                    d_str = draft['date']
                    year = int(d_str[:4]) - (int(d_str[5:7]) < 4)
                    last = db.execute('SELECT year,ordinal,record FROM receipts ORDER BY cursor DESC LIMIT 1').fetchone()
                    require(last is None or year >= last[0], 'This financial year is already closed.')
                    cfg_rev, cfg, _, _ = self.witness.active_numbering(db, year)
                    year_last = db.execute('SELECT max(ordinal) FROM receipts WHERE year=?', (year,)).fetchone()[0] or 0
                    floor = max(cfg.get('initial', 1), year_last + 1)
                    ordinal = floor
                    display_number = format_linked_number(ordinal, cfg)
                    fy_text = fy_label(year)
                    full_number = f'{billing.series}/{fy_text}/{display_number}'
                    require(
                        not db.execute(
                            "SELECT 1 FROM receipts WHERE year=? AND ordinal=? AND json_extract(record,'$.billing')=2",
                            (year, ordinal),
                        ).fetchone(),
                        f'Invoice number {display_number} already exists in FY {fy_text}.',
                    )
                    require(
                        not store.db.execute(
                            'SELECT 1 FROM invoices WHERE year=? AND (display_number=? OR number=?)',
                            (fy_text, display_number, full_number),
                        ).fetchone(),
                        f'Invoice number {display_number} is already in the archive for FY {fy_text}.',
                    )
                    cursor, prev_digest = self.witness.head(db)
                    if last:
                        last_dt = datetime.fromisoformat(json.loads(last[2])['issuedAt'])
                        if now_dt <= last_dt:
                            now_dt = last_dt + timedelta(microseconds=1)
                    issued_at = now_dt.isoformat()
                    profile_rev = self.witness.publish_profile(db, profile)
                    receipt = {
                        'cursor': cursor + 1,
                        'id': key,
                        'previous': prev_digest,
                        'year': year,
                        'ordinal': ordinal,
                        'number': display_number,
                        'date': draft['date'],
                        'issuedAt': issued_at,
                        'source': 'desktop',
                        'billing': 2,
                        'originalSource': DESKTOP_ORIGINAL_PROTOCOL,
                        'authorityRevision': auth['revision'],
                        'numberingRevision': cfg_rev,
                        'draft': draft,
                        'profile': profile,
                        'profileRevision': profile_rev,
                        'calculationVersion': VERSION,
                        'templateVersion': template_ver,
                        'result': wire_result(result),
                        'words': amount_words(result['totals']['gross']),
                        'grossPaise': str(result['totals']['gross']),
                        'taxPaise': str(result['totals']['tax']),
                        'synthetic': billing.testing,
                        'customer': draft['party'].get('name', '') or 'Walk-in customer',
                        'product': draft['items'][0]['description'],
                    }
                    raw_json = storage_encode(receipt)
                    digest = sha256(raw_json.encode('utf-8')).hexdigest()
                    db.execute('INSERT INTO receipts VALUES(?,?,?,?,?,?)',
                               (cursor + 1, digest, key, year, ordinal, raw_json))
                    db.execute(
                        'UPDATE authority_state SET head=?,cursor=?,updated=? WHERE id=1',
                        (digest, cursor + 1, issued_at),
                    )
                    db.commit()
                    self.witness._seal_authority(db)
            if not store.invoice(key):
                r_draft, r_profile, r_result = final_values(receipt['draft'], receipt['profile'])
                with store.transaction():
                    store.write_issued(
                        r_draft, r_profile, r_result, fy_label(receipt['year']),
                        f"{billing.series}/{fy_label(receipt['year'])}/{receipt['number']}",
                        receipt['number'], receipt['issuedAt'], template_ver,
                    )
                    store.set_setting(f'mobile.original.{key}', DESKTOP_ORIGINAL_PROTOCOL)
        return self._finish_local_archive(billing, key)

    def _finish_local_archive(self, billing, key):
        from .web import wire_record
        store = billing.store
        try:
            original = billing.archive(store.invoice(key))
            checksum = store.invoice(key)['document']['checksum']
            require(checksum and checksum == file_hash(original), 'The original PDF could not be verified.')
            with closing(self.witness.connect()) as db, db:
                db.execute('INSERT OR IGNORE INTO archive_receipts VALUES(?,?,?)', (key, str(original), checksum))
            self.witness.notify_phone()
            return {'record': wire_record(store.invoice(key)), 'local': True}
        except (OSError, BillingError, RuntimeError, sqlite3.Error) as error:
            prefix = 'Test invoice finalized.' if billing.testing else 'Invoice finalized.'
            invoice = store.invoice(key)
            warning = (prefix + ' The original PDF is saved, but its readable copy needs attention.'
                       if invoice['document']['status'] == 'ready'
                       else prefix + ' Its PDF archive is pending.')
            billing.archive_errors[key] = str(error) if isinstance(error, BillingError) else warning
            self.witness.notify_phone()
            return {'record': wire_record(invoice), 'local': True,
                    'warning': warning + ' Use Retry invoice archives in Data Vault.'}

    def queue_bill(self, billing, raw):
        store = billing.store
        draft, profile, _ = final_values(raw, store.profile())
        expected_series = PRODUCTION_SERIES if billing.mode == PRODUCTION else TEST_SERIES
        require(profile['series'] == expected_series and not draft.get('correction_of'), 'This connection permits configured invoices only.')
        require(draft['date'] == self.witness.today(), 'Use the current Asia/Kolkata invoice date.')
        self.witness.require_access()
        key = draft['id']
        previous = store.get_draft(key)
        require(previous == draft and raw.get('saved_revision') == draft['revision'], 'Save the current draft before submitting.')
        with closing(self.witness.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            self.witness.check_access(db)
            existing = db.execute('SELECT draft FROM billing_requests WHERE uuid=?', (key,)).fetchone()
            require(not existing or json.loads(existing[0]) == draft,
                    'This draft was already sent. Its original request is preserved.')
            if not existing:
                revision = self.witness.publish_profile(db, profile)
                db.execute('INSERT INTO billing_requests VALUES(?,?,?)', (key, draft['date'], storage_encode(draft)))
                db.execute('INSERT INTO request_profiles VALUES(?,?)', (key, revision))
        self.witness.notify_phone()
        return {'pending': True, 'request': key}

    def drain(self, billing):
        store = billing.store
        with closing(self.witness.connect()) as db:
            rows = db.execute("""SELECT r.uuid,r.record,m.size=m.received FROM receipts r
                LEFT JOIN archive_receipts a USING(uuid) LEFT JOIN mobile_documents m USING(uuid)
                WHERE a.uuid IS NULL AND json_extract(r.record,'$.billing')=2 ORDER BY r.cursor""").fetchall()
        if self.edition == 'public' and not store.profile()['name']:
            with closing(self.witness.connect()) as db:
                current_profile = db.execute('SELECT snapshot FROM mobile_profiles ORDER BY revision DESC LIMIT 1').fetchone()
            if current_profile:
                store.save_profile(profile_data(json.loads(current_profile[0]), complete=True))
        imported = {row[0] for row in store.db.execute('SELECT id FROM invoices')}
        # An awaiting PDF or failed import must not hold up later committed invoices.
        now = monotonic()
        budget = 4
        for key, raw, upload_ready in rows:
            if budget == 0:
                break
            if self.retry_after.get(key, 0) > now:
                continue
            receipt = json.loads(raw)
            from_phone = receipt.get('originalSource') == ORIGINAL_PROTOCOL
            if key in imported and from_phone and not upload_ready:
                continue
            budget -= 1
            try:
                draft, profile, result = final_values(receipt['draft'], receipt['profile'])
                if not billing.testing:
                    require(not receipt.get('synthetic') and receipt.get('templateVersion') == PRODUCTION_TEMPLATE,
                            'Only verified production invoices may synchronize into a production store.')
                    check_production_issue(store, draft, profile)
                target_template = PRODUCTION_TEMPLATE if not billing.testing else TEMPLATE
                invoice = store.invoice(key)
                if invoice is None:
                    with store.transaction():
                        store.write_issued(draft, profile, result, financial_year(draft['date']),
                            f"{billing.series}/{year_for_date(draft['date'])}/{receipt['number']}", receipt['number'],
                            receipt['issuedAt'], target_template)
                        if not store.profile()['name'] and profile.get('name'):
                            store.save_profile(profile)
                        if receipt.get('originalSource') == ORIGINAL_PROTOCOL:
                            store.set_setting(f'mobile.original.{key}', ORIGINAL_PROTOCOL)
                else:
                    require(invoice['number'] == receipt['number'] and invoice['date'] == draft['date']
                            and invoice['profile'] == profile and invoice['party'] == draft['party']
                            and invoice['items'] == draft['items'] and invoice['result'] == result,
                            'An existing invoice with this identity differs. Both copies were preserved.')
                incoming = None
                if receipt.get('originalSource') == ORIGINAL_PROTOCOL:
                    require(store.setting(f'mobile.original.{key}') == ORIGINAL_PROTOCOL,
                            'The invoice already exists with a different original document authority.')
                    incoming = self.witness.received_original(key)
                    if incoming is None:
                        self.retry_after.pop(key, None)
                        continue
                recover_local = receipt.get('originalSource') == DESKTOP_ORIGINAL_PROTOCOL
                original = billing.archive(store.invoice(key), recover=recover_local, incoming=incoming)
                checksum = store.invoice(key)['document']['checksum']
                require(checksum == file_hash(original), 'The original PDF could not be verified.')
                with closing(self.witness.connect()) as db, db:
                    db.execute('INSERT OR IGNORE INTO archive_receipts VALUES(?,?,?)', (key, str(original), checksum))
                self.retry_after.pop(key, None)
            except (BillingError, OSError, RuntimeError, sqlite3.Error):
                self.retry_after[key] = now + 5
        self.import_error = ('A financial invoice or original PDF could not be verified. See Data Vault and preserve both copies.'
                             if self.retry_after else '')
        self.apply_catalog(store)

    def apply_catalog(self, store):
        with closing(self.witness.connect()) as db:
            pending = db.execute('SELECT op,body FROM catalog_updates WHERE reply IS NULL ORDER BY rowid LIMIT 12').fetchall()
        results = []
        for op, raw in pending:
            change = json.loads(raw)
            setting = f'mobile.catalog.{op}'
            try:
                with store.transaction():
                    result = store.setting(setting)
                    if result is None:
                        key, kind = change.get('id'), change['kind']
                        current = next((row for row in catalog.entries(store, kind) if row['id'] == key), None)
                        require(key is None or current and catalog_revision(current) == change['revision'],
                                'The desktop record changed. The phone draft was retained for review.')
                        if change.get('archive') is not None:
                            catalog.archive(store, kind, key, change['archive'])
                        else:
                            key = catalog.save(store, kind, change['value'], key)
                        result = {'id': key, 'saved': True}
                        store.set_setting(setting, result)
            except BillingError as error:
                result = {'saved': False, 'error': str(error)}
            results.append((storage_encode(result), op))
        self.publish_catalog(store, results)

    def publish_catalog(self, store, results=()):
        # Create tracking only in the private linked store. Replaying a source row
        # after a crash is safe because unchanged witness rows consume no revision.
        with store.transaction():
            store.db.execute("""CREATE TABLE IF NOT EXISTS mobile_catalog_pending(
                kind TEXT NOT NULL,id TEXT NOT NULL,snapshot TEXT,PRIMARY KEY(kind,id))""")
            for kind in ('products', 'customers'):
                exists = store.db.execute('SELECT 1 FROM sqlite_master WHERE name=?',
                                          (f'mobile_{kind}_insert',)).fetchone()
                if not exists:
                    store.db.execute(f'INSERT OR IGNORE INTO mobile_catalog_pending SELECT ?,id,snapshot FROM {kind}', (kind,))
                    for action, ref, value in (('insert','NEW','NEW.snapshot'), ('update','NEW','NEW.snapshot'),
                                               ('delete','OLD','NULL')):
                        store.db.execute(f"""CREATE TRIGGER mobile_{kind}_{action} AFTER {action} ON {kind}
                            BEGIN INSERT INTO mobile_catalog_pending VALUES('{kind}',{ref}.id,{value})
                            ON CONFLICT(kind,id) DO UPDATE SET snapshot=excluded.snapshot; END""")
            pending = store.db.execute("""SELECT kind,id,snapshot FROM mobile_catalog_pending
                ORDER BY kind,id LIMIT 600""").fetchall()
            with closing(self.witness.connect()) as db, db:
                db.execute('BEGIN IMMEDIATE')
                self.witness.publish_profile(db, store.profile())
                readable = 1 if store.setting('readable_customer_names', True) else 0
                cur_pref = db.execute('SELECT readable_customer_names FROM sync_preferences WHERE id=1').fetchone()
                if not cur_pref or cur_pref[0] != readable:
                    db.execute('INSERT OR REPLACE INTO sync_preferences VALUES(1,?,?)',
                               (readable, datetime.now(timezone.utc).isoformat()))
                for kind, key, raw in pending:
                    row = ({**json.loads(raw), 'id': key} if raw else None)
                    body = storage_encode({**row, 'revision': catalog_revision(row)}) if row else None
                    old = db.execute('SELECT body FROM catalog_mirror WHERE kind=? AND id=?', (kind,key)).fetchone()
                    if old is not None and old[0] == body:
                        continue
                    seq = db.execute('UPDATE catalog_clock SET seq=seq+1 WHERE id=1 RETURNING seq').fetchone()[0]
                    db.execute("""INSERT INTO catalog_mirror VALUES(?,?,?,?) ON CONFLICT(kind,id)
                        DO UPDATE SET body=excluded.body,seq=excluded.seq""", (kind,key,body,seq))
                # A successful reply includes the durable row identity. A new
                # client retains queued edits until the relevant revision arrives.
                for raw, op in results:
                    result = json.loads(raw)
                    if result.get('saved'):
                        change = json.loads(db.execute('SELECT body FROM catalog_updates WHERE op=?', (op,)).fetchone()[0])
                        row = db.execute('SELECT seq,body FROM catalog_mirror WHERE kind=? AND id=?',
                                         (change['kind'], result['id'])).fetchone()
                        if row is None or store.db.execute('SELECT 1 FROM mobile_catalog_pending WHERE kind=? AND id=?',
                                    (change['kind'], result['id'])).fetchone() and not any(
                                    entry[0] == change['kind'] and entry[1] == result['id'] for entry in pending):
                            continue
                        result['seq'] = row[0]
                    db.execute('UPDATE catalog_updates SET reply=? WHERE op=? AND reply IS NULL',
                               (storage_encode(result), op))
            store.db.executemany('DELETE FROM mobile_catalog_pending WHERE kind=? AND id=?',
                                 [(kind,key) for kind,key,_ in pending])

    def action(self, action, data):
        if action == 'link-connect':
            self.start(data['address'])
            with closing(self.witness.connect()) as db, db:
                db.execute('UPDATE link_settings SET listen=?,enabled=1 WHERE id=1', (data['address'],))
                if not self.lab:
                    matches = [card.name for card in ifaddr.get_adapters() if any(ip.ip == data['address'] for ip in card.ips)]
                    db.execute('DELETE FROM link_adapter')
                    if len(matches) == 1:
                        db.execute('INSERT INTO link_adapter VALUES(1,?)', (matches[0],))
        elif action == 'link-disconnect':
            self.close()
            with closing(self.witness.connect()) as db, db:
                db.execute('UPDATE link_settings SET enabled=0 WHERE id=1')
        elif action == 'link-revoke':
            require(data.get('confirmed') is True, 'Confirm revocation with the records preserved.')
            with closing(self.witness.connect()) as db, db:
                db.execute('UPDATE link_settings SET revoked=1,enabled=0 WHERE id=1')
            self.close()
        elif action == 'link-code':
            status = self.status()
            require(self.server, 'Start Desktop Link before displaying a code.')
            host = '10.0.2.2' if self.lab else status['address']
            fields = {'host': host, 'port': status['port'], 'pin': self.witness.pin}
            route = 'reconnect'
            if status['device'] is None:
                self.witness.rotate_pairing_code()
                route = 'pair'
                fields['token'] = self.witness.secret
            payload = f"{self.net['qrScheme']}://{route}?" + urlencode(fields)
            image = qrcode.make(payload, image_factory=qrcode.image.svg.SvgPathImage)
            rendered = BytesIO()
            image.save(rendered)
            return {**status, 'code': payload, 'qr': 'data:image/svg+xml;base64,' + b64encode(rendered.getvalue()).decode('ascii'),
                    'expiresIn': max(0, int(self.witness.deadline - monotonic())) if route == 'pair' else None}
        elif action == 'link-refresh':
            # A refresh is only a wake hint. It never alters authority or enrollment.
            self.next_network_check = 0
            self.refresh_network()
            if self.server is not None:
                self.witness.notify_phone()
        elif action == 'link-sync':
            require(self.server is not None, 'Open Desktop Link and bring the paired phone app to the foreground.')
            self.witness.notify_phone()
        elif action in ('link-handover-to-phone', 'link-handover-to-windows', 'link-handover-cancel'):
            with closing(self.witness.connect()) as db, db:
                db.execute('BEGIN IMMEDIATE')
                auth = self.witness.authority_summary(db)
                if action == 'link-handover-cancel':
                    db.execute("UPDATE authority_state SET pending_target='' WHERE id=1")
                else:
                    target = 'phone' if action == 'link-handover-to-phone' else 'desktop'
                    require(self.server is not None, 'Connect Desktop Link before switching the active billing device.')
                    last_sync = db.execute('SELECT last_sync FROM link_settings WHERE id=1').fetchone()[0]
                    require(self.fresh_exchange(last_sync, 50), 'Synchronize with the paired phone first before switching billing.')
                    require(not auth['legacyMode'] and not auth['revoked'] and auth['conflictCount'] == 0 and not auth['sealError'],
                            auth['sealError'] or 'Synchronize both updated apps before switching billing.')
                    require(auth['holder'] != target, 'That device already holds active billing authority.')
                    today_pending = db.execute(
                        "SELECT 1 FROM billing_requests LEFT JOIN receipts USING(uuid) WHERE receipts.uuid IS NULL AND day=? LIMIT 1",
                        (self.witness.today(),),
                    ).fetchone()
                    require(not today_pending, 'Complete or clear today’s queued phone request before switching billing.')
                    db.execute('UPDATE authority_state SET pending_target=? WHERE id=1', (target,))
            self.witness.notify_phone()
        else:
            require(action == 'link-status', 'Unknown Desktop Link operation.')
        return self.status()
