"""Isolated authority-transfer fixture. The file-backed fence models a hardware contract."""

from collections.abc import Callable
from contextlib import closing
from datetime import date
from hashlib import sha256
import json
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from counter.domain import require
from mobile.phase00.fiscal import fiscal_identity
from mobile.phase00.key_link import canonical, connect, digest, initialize, transaction, uuid


FENCE_SCHEMA = """CREATE TABLE fence(
    id INTEGER PRIMARY KEY CHECK(id=1), checkpoint TEXT NOT NULL, private_key BLOB NOT NULL);"""
JOURNAL_SCHEMA = """
CREATE TABLE events(
    cursor INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL, body TEXT NOT NULL, signature TEXT NOT NULL);
CREATE TABLE prepared(id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL, signature TEXT);
"""
PROTOCOL = "counter-authority-fixture-v1"


def message(purpose, value):
    return canonical([PROTOCOL, purpose, value]).encode()


def verify(public_key, purpose, body, signature):
    try:
        public_key.verify(bytes.fromhex(signature), message(purpose, body), ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, ValueError):
        require(False, "Invalid device signature.")


class FixtureFence:
    """Copyable test substitute. Each device has its own fence and signing identity."""

    def __init__(self, path):
        self.path = path

    @classmethod
    def create(cls, path, checkpoint):
        key = ec.generate_private_key(ec.SECP256R1()).private_bytes(
            serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        initialize(path, FENCE_SCHEMA, [('INSERT INTO fence VALUES(1,?,?)', (checkpoint, key))])
        return cls(path)

    def read(self):
        require(self.path.is_file(), "The protected device state is missing.")
        with closing(connect(self.path)) as db:
            return db.execute('SELECT checkpoint,private_key FROM fence WHERE id=1').fetchone()

    def public_key(self):
        return serialization.load_der_private_key(self.read()[1], password=None).public_key()

    def advance(self, previous, following):
        require(self.path.is_file(), "The protected device state is missing.")
        with transaction(self.path) as db:
            current = db.execute('SELECT checkpoint FROM fence WHERE id=1').fetchone()[0]
            require(current in (previous, following), "The protected checkpoint disagrees with the journal.")
            if current == previous:
                db.execute('UPDATE fence SET checkpoint=? WHERE id=1', (following,))

    def sign(self, checkpoint, purpose, body):
        current, key = self.read()
        require(current == checkpoint, "The protected checkpoint disagrees with the journal.")
        return serialization.load_der_private_key(key, password=None).sign(
            message(purpose, body), ec.ECDSA(hashes.SHA256())).hex()


class Ledger:
    def __init__(self, path: Path, fence: FixtureFence, identity: str, keys: dict, enrollment: str,
                 interrupt: Callable[[str], None] | None = None):
        require(path.is_file(), "Restore the original invoice journal before enabling issuance.")
        require(keys[identity].public_numbers() == fence.public_key().public_numbers(),
                "The protected device key does not match enrollment.")
        self.path, self.fence, self.identity, self.keys = path, fence, identity, keys
        self.enrollment = uuid(enrollment)
        self.genesis = digest([PROTOCOL, self.enrollment, 'mobile'])
        self.interrupt = interrupt or (lambda _: None)

    def _replay(self, db):
        state = dict(holder='mobile', revision=0, cursor=0, head=self.genesis, day='', year=None, ordinal=0)
        for raw, signature in db.execute('SELECT body,signature FROM events ORDER BY cursor'):
            body = json.loads(raw)
            verify(self.keys[state['holder']], 'event', body, signature)
            state = self._validate(state, body)
        return state

    def _validate(self, state, body):
        require((body['enrollment'], body['from'], body['cursor'], body['previous']) ==
                (self.enrollment, state['holder'], state['cursor'] + 1, state['head']),
                "The signed event does not extend the enrolled ledger head.")
        uuid(body['id'])
        following = {**state, 'cursor': body['cursor'], 'head': digest(body)}
        if body['kind'] == 'transfer':
            peer = body['to']
            require(peer in self.keys and peer != state['holder'] and body['revision'] == state['revision'] + 1,
                    "Invalid owner or authority revision.")
            ready = self._offer(state, peer, body['id'])
            verify(self.keys[peer], 'ready', ready, body['ready'])
            return {**following, 'holder': peer, 'revision': body['revision']}
        require(body['kind'] == 'invoice' and body['revision'] == state['revision'],
                "The current authority revision is required.")
        day = date.fromisoformat(body['day'])
        year = day.year - (day.month < 4)
        ordinal = state['ordinal'] + 1 if year == state['year'] else 1
        require(body['day'] >= state['day'] and body['year'] == year and body['number'] == str(ordinal).zfill(3),
                "The invoice would reopen a past date or break the financial-year sequence.")
        return {**following, 'day': body['day'], 'year': year, 'ordinal': ordinal}

    def _stable(self, db):
        state = self._replay(db)
        require(not db.execute('SELECT 1 FROM prepared').fetchone(), "Recover the prepared operation first.")
        require(self.fence.read()[0] == state['head'], "The protected checkpoint disagrees with the journal.")
        return state

    def status(self):
        with transaction(self.path) as db:
            return self._stable(db)

    def _offer(self, state, recipient, key):
        return dict(enrollment=self.enrollment, id=uuid(key), sender=state['holder'], recipient=recipient,
                    cursor=state['cursor'], head=state['head'], revision=state['revision'] + 1)

    def ready(self, transfer_id):
        with transaction(self.path) as db:
            state = self._stable(db)
            require(state['holder'] != self.identity, "The recipient already holds authority.")
            body = self._offer(state, self.identity, transfer_id)
            return body, self.fence.sign(state['head'], 'ready', body)

    def transfer(self, ready):
        offer, signature = ready
        with transaction(self.path) as db:
            state = self._stable(db)
            prior = self._find(db, offer['id'])
            if prior:
                committed = prior[0]
                require(committed['kind'] == 'transfer' and offer == self._offer(
                    dict(holder=committed['from'], cursor=committed['cursor'] - 1,
                         head=committed['previous'], revision=committed['revision'] - 1),
                    committed['to'], committed['id']), "The transfer identifier already belongs to a different operation.")
                verify(self.keys[committed['to']], 'ready', offer, signature)
                return prior
            require(state['holder'] == self.identity, "Only the active device can surrender authority.")
            peer = offer['recipient']
            require(offer == self._offer(state, peer, offer['id']), "Synchronize and confirm the same ledger head.")
            body = dict(kind='transfer', enrollment=self.enrollment, id=offer['id'], cursor=state['cursor'] + 1,
                        previous=state['head'], revision=offer['revision'], to=peer, ready=signature)
            self._prepare(db, state, {**body, 'from': self.identity}, None)
        return self._finish(offer['id'])

    def issue(self, invoice_id, invoice_date, instant, snapshot):
        content = digest(snapshot)
        with transaction(self.path) as db:
            state = self._stable(db)
            prior = self._find(db, invoice_id)
            if prior:
                require(prior[0]['kind'] == 'invoice' and (prior[0]['day'], prior[0]['snapshot']) == (invoice_date, content),
                        "The invoice identifier already holds a different immutable snapshot.")
                return prior
            require(state['holder'] == self.identity, "This device can only save a draft. Switch billing while connected.")
            year, _ = fiscal_identity(invoice_date, instant)
            ordinal = state['ordinal'] + 1 if state['year'] == year else 1
            body = dict(kind='invoice', enrollment=self.enrollment, id=uuid(invoice_id), cursor=state['cursor'] + 1,
                        previous=state['head'], revision=state['revision'], day=invoice_date, year=year,
                        snapshot=content, number=str(ordinal).zfill(3))
            self._prepare(db, state, {**body, 'from': self.identity}, None)
        return self._finish(invoice_id)

    @staticmethod
    def _find(db, key):
        record = db.execute('SELECT body,signature FROM events WHERE id=?', (key,)).fetchone()
        return (json.loads(record[0]), record[1]) if record else None

    def receive(self, packet):
        body, signature = packet
        with transaction(self.path) as db:
            state = self._stable(db)
            prior = self._find(db, body['id'])
            if prior:
                require(prior == packet, "The message identifier conflicts with committed history.")
                return prior
            verify(self.keys[state['holder']], 'event', body, signature)
            self._prepare(db, state, body, signature)
        return self._finish(body['id'])

    def _prepare(self, db, previous, body, signature):
        self._validate(previous, body)
        db.execute('INSERT INTO prepared VALUES(1,?,?)', (canonical(body), signature))
        self.interrupt('before_prepare_commit')

    def _finish(self, expected_id=None):
        self.interrupt('after_prepare_commit')
        with transaction(self.path) as db:
            if expected_id:
                committed = self._find(db, expected_id)
                if committed:
                    return committed
            row = db.execute('SELECT body,signature FROM prepared').fetchone()
            if row is None:
                self._stable(db)
                return None
            previous = self._replay(db)
            body, signature = json.loads(row[0]), row[1]
            require(expected_id is None or body['id'] == expected_id, "A different prepared operation requires recovery.")
            following = self._validate(previous, body)
            if signature is not None:
                verify(self.keys[previous['holder']], 'event', body, signature)
            else:
                require(previous['holder'] == self.identity, "Only the local authority can sign an operation.")
            self.fence.advance(previous['head'], following['head'])
            self.interrupt('after_fence_commit')
            if signature is None:
                signature = self.fence.sign(following['head'], 'event', body)
            db.execute('INSERT INTO events VALUES(?,?,?,?)', (body['cursor'], body['id'], row[0], signature))
            db.execute('DELETE FROM prepared')
        self.interrupt('after_journal_commit')
        return body, signature

    def recover(self):
        return self._finish()

    def history(self):
        with transaction(self.path) as db:
            self._stable(db)
            return [(json.loads(raw), signature) for raw, signature in
                    db.execute('SELECT body,signature FROM events ORDER BY cursor')]


def create_fixture(folder, enrollment):
    """Create both independent test fences, bound to one enrollment and one genesis."""
    folder.mkdir()
    genesis = digest([PROTOCOL, uuid(enrollment), 'mobile'])
    fences = {role: FixtureFence.create(folder / f'{role}-fence.sqlite3', genesis)
              for role in ('mobile', 'desktop')}
    keys = {role: fence.public_key() for role, fence in fences.items()}
    devices = {}
    for role, fence in fences.items():
        journal = folder / f'{role}-journal.sqlite3'
        initialize(journal, JOURNAL_SCHEMA)
        devices[role] = Ledger(journal, fence, role, keys, enrollment)
    return devices
