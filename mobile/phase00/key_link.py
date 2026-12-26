"""Synthetic, loopback-only COUNTER Key and Link feasibility model."""

from contextlib import closing, contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import sqlite3
from uuid import UUID

from counter.documents import Documents
from counter.domain import TEMPLATE, VERSION, amount_words, final_values, require
from counter.numbering import serial_number
from mobile.phase00.fiscal import advance_year, fiscal_identity, validate_clock

PROTOCOL = 2
ZERO = '0' * 64
PAGE = 128
MAX_REQUEST = 512 * 1024
MAX_PDF = 4 * 1024 * 1024
CHUNK = 16 * 1024
MAX_BATCH_PDF = 2 * MAX_PDF
PROFILE = dict(name='Example Fixture Supplier', gstin='37AAAAA0000A1Z0', state='37', series='TST',
               address='1 Example Street', phone='', bank='', terms='')
FORMAT = dict(pad=True, padding=3)

LEDGER = '''
PRAGMA user_version=2;
CREATE TABLE year_sequences(
    year_start INTEGER PRIMARY KEY CHECK(year_start BETWEEN 1999 AND 2099),
    next_ordinal INTEGER NOT NULL CHECK(next_ordinal >= 2)
);
CREATE TABLE events(seq INTEGER PRIMARY KEY, digest TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE invoices(
    id TEXT PRIMARY KEY NOT NULL, year_start INTEGER NOT NULL REFERENCES year_sequences(year_start),
    number TEXT NOT NULL, request TEXT NOT NULL, snapshot TEXT NOT NULL, UNIQUE(year_start, number)
);
CREATE TABLE pdfs(id TEXT PRIMARY KEY REFERENCES invoices(id), digest TEXT NOT NULL, data BLOB NOT NULL);
CREATE TABLE peer_ack(id INTEGER PRIMARY KEY CHECK(id=1), seq INTEGER NOT NULL, digest TEXT NOT NULL);
'''
AUTHORITY = LEDGER + '''
CREATE TABLE authority_clock(id INTEGER PRIMARY KEY CHECK(id=1),issued_utc TEXT NOT NULL,
                             elapsed_ms INTEGER NOT NULL, boot_id TEXT NOT NULL);
'''
ANCHOR = 'CREATE TABLE anchor(id INTEGER PRIMARY KEY CHECK(id=1), epoch TEXT, seq INTEGER, digest TEXT);'
REPLICA = LEDGER + '''
CREATE TABLE outbox(id TEXT PRIMARY KEY, body TEXT NOT NULL, confirmed INTEGER NOT NULL DEFAULT 0);
'''


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


def digest(value):
    return sha256(canonical(value).encode()).hexdigest()


def uuid(value):
    require(isinstance(value, str) and str(UUID(value)) == value, 'Expected a canonical UUID.')
    return value


def connect(path):
    db = sqlite3.connect(path, timeout=20)
    db.execute('PRAGMA foreign_keys=ON')
    db.execute('PRAGMA synchronous=FULL')
    return db


def initialize(path, schema, parameters=()):
    require(not path.exists(), 'The fixture database already exists.')
    with closing(connect(path)) as db, db:
        db.execute('PRAGMA journal_mode=WAL')
        db.executescript(schema)
        for statement, args in parameters:
            db.execute(statement, args)


@contextmanager
def transaction(path):
    with closing(connect(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        yield db


def tip(db):
    return db.execute('SELECT seq,digest FROM events ORDER BY seq DESC LIMIT 1').fetchone() or (0, ZERO)


def event_at(db, seq):
    return db.execute('SELECT digest FROM events WHERE seq=?', (seq,)).fetchone() or (None,)


def make_snapshot(record, ordinal, instant):
    draft, profile, result = final_values(record, PROFILE)
    require(not draft.get('correction_of'), 'Corrections are outside this synthetic protocol.')
    year_start, year = fiscal_identity(draft['date'], instant)
    def wire_amounts(values):
        return {key: (str(value) if value is not None and key != 'rate' else value)
                for key, value in values.items()}

    result_wire = dict(lines=list(map(str, result['lines'])),
                       groups=[wire_amounts(group) for group in result['groups']],
                       totals=wire_amounts(result['totals']))
    return dict(id=draft['id'], number=serial_number('', FORMAT, ordinal), ordinal=str(ordinal),
                date=draft['date'], year=year, year_start=year_start, issued_at=instant.isoformat(), profile=profile, party=draft['party'], supply=draft['supply'],
                reverse=draft['reverse'], tax_type='intrastate' if draft['supply'] == profile['state'] else 'interstate',
                items=draft['items'], result=result_wire, words=amount_words(result['totals']['gross']),
                calculation_version=VERSION, template_version=TEMPLATE, testing=True)


def append(db, event):
    db.execute('INSERT INTO events VALUES(?,?,?)', (event['seq'], event['digest'], canonical(event)))


class Phone:
    """The only database that implements issuance. A separate fixture anchor fences old copies."""
    def __init__(self, ledger, anchor, epoch, clock):
        self.ledger, self.anchor, self.epoch, self.clock = ledger, anchor, uuid(epoch), clock

    @classmethod
    def create(cls, root, epoch, clock):
        root.mkdir()
        phone = cls(root / 'phone.sqlite3', root / 'anchor.sqlite3', epoch, clock)
        initialize(phone.ledger, AUTHORITY)
        initialize(phone.anchor, ANCHOR, [('INSERT INTO anchor VALUES(1,?,?,?)', (epoch, 0, ZERO))])
        return phone

    @contextmanager
    def commit(self, hook):
        require(self.ledger.is_file() and self.anchor.is_file(), 'Restore is read-only without a verified authority anchor.')
        with transaction(self.ledger) as db, transaction(self.anchor) as guard:
            require(db.execute('PRAGMA user_version').fetchone() == (PROTOCOL,),
                    'Unsupported synthetic ledger version.')
            seq, previous = tip(db)
            require(guard.execute('SELECT epoch,seq,digest FROM anchor').fetchone()
                    == (self.epoch, seq, previous), 'Authority checkpoint mismatch. Issuance is locked.')
            yield db
            new_seq, new_head = tip(db)
            if new_seq != seq:
                hook('before-anchor')
                guard.execute('UPDATE anchor SET seq=?,digest=? WHERE id=1', (new_seq, new_head))
                # Advance the fence first. An ambiguous failure quarantines writes instead of accepting old state.
                guard.commit()
                hook('after-anchor')
        hook('after-commit')

    def add_event(self, db, kind, origin, payload):
        seq, previous = tip(db)
        body = dict(protocol=PROTOCOL, epoch=self.epoch, origin=origin, seq=seq + 1,
                    previous=previous, kind=kind, payload=payload)
        event = {**body, 'digest': digest(body)}
        append(db, event)
        return event

    def issue(self, request, origin, hook=lambda _: None):
        require(origin in ('phone', 'desktop'), 'Device is not paired.')
        ident = uuid(request['id'])
        fingerprint = digest({'origin': origin, 'request': request})
        with self.commit(hook) as db:
            entry = db.execute('SELECT request,snapshot FROM invoices WHERE id=?', (ident,)).fetchone()
            if entry:
                require(entry[0] == fingerprint, 'Request ID already used for different data.')
                return json.loads(entry[1])
            sample = self.clock()
            instant = validate_clock(db, sample)
            year_start, _ = fiscal_identity(request['date'], instant)
            snapshot = make_snapshot(request, advance_year(db, year_start), instant)
            db.execute('INSERT INTO invoices VALUES(?,?,?,?,?)',
                       (ident, year_start, snapshot['number'], fingerprint, canonical(snapshot)))
            db.execute('''INSERT INTO authority_clock VALUES(1,?,?,?) ON CONFLICT(id) DO UPDATE SET
                        issued_utc=excluded.issued_utc, elapsed_ms=excluded.elapsed_ms, boot_id=excluded.boot_id''',
                       (instant.isoformat(), sample.elapsed_ms, sample.boot_id))
            self.add_event(db, 'issued', origin, dict(request=request, snapshot=snapshot))
        return snapshot

    def attach(self, ident, data):
        uuid(ident)
        require(0 < len(data) <= MAX_PDF and data.startswith(b'%PDF-'), 'Invalid prototype PDF.')
        checksum = sha256(data).hexdigest()
        with self.commit(lambda _: None) as db:
            old = db.execute('SELECT digest FROM pdfs WHERE id=?', (ident,)).fetchone()
            if old:
                require(old[0] == checksum, 'The original PDF already exists with different bytes.')
                return checksum
            db.execute('INSERT INTO pdfs VALUES(?,?,?)', (ident, checksum, data))
            self.add_event(db, 'pdf', 'phone', dict(id=ident, checksum=checksum, size=len(data)))
        return checksum

    def events(self, after):
        require(type(after) is int and after >= 0, 'Invalid event cursor.')
        with closing(connect(self.ledger)) as db:
            records = []
            pdf_bytes = 0
            for (body,) in db.execute('SELECT body FROM events WHERE seq>? ORDER BY seq LIMIT ?', (after, PAGE)):
                event = json.loads(body)
                if event['kind'] == 'pdf':
                    pdf_bytes += event['payload']['size']
                    if pdf_bytes > MAX_BATCH_PDF:
                        break
                records.append(event)
            return records

    def pdf_chunk(self, ident, offset):
        require(type(offset) is int and offset >= 0, 'Invalid PDF offset.')
        with closing(connect(self.ledger)) as db:
            row = db.execute('SELECT substr(data,?,?) FROM pdfs WHERE id=?',
                             (offset + 1, CHUNK, uuid(ident))).fetchone()
        require(row is not None, 'Original PDF is not available.')
        return row[0]

    def acknowledge(self, seq, checksum):
        require(type(seq) is int and seq > 0, 'Invalid acknowledgement.')
        with transaction(self.ledger) as db:
            require(event_at(db, seq)[0] == checksum, 'Acknowledgement does not match the event.')
            db.execute('''INSERT INTO peer_ack VALUES(1,?,?) ON CONFLICT(id) DO UPDATE
                        SET seq=excluded.seq,digest=excluded.digest WHERE excluded.seq>peer_ack.seq''', (seq, checksum))


class Desktop:
    """A mirror and durable request queue. It has no method that allocates an invoice number."""
    def __init__(self, path, epoch):
        self.path, self.epoch = path, uuid(epoch)

    @classmethod
    def create(cls, path, epoch):
        initialize(path, REPLICA)
        return cls(path, epoch)

    def enqueue(self, draft):
        ident, body = uuid(draft['id']), canonical(draft)
        with transaction(self.path) as db:
            db.execute('INSERT OR IGNORE INTO outbox(id,body) VALUES(?,?)', (ident, body))
            require(db.execute('SELECT body FROM outbox WHERE id=?', (ident,)).fetchone()[0] == body,
                    'A pending issuance request is immutable.')

    def pending(self):
        with closing(connect(self.path)) as db:
            return [json.loads(body) for (body,) in db.execute('SELECT body FROM outbox WHERE NOT confirmed ORDER BY rowid')]

    def checkpoint(self):
        with closing(connect(self.path)) as db:
            return tip(db)

    def receive(self, events, fetch_pdf):
        validated = []
        pdf_bytes = 0
        require(len(events) <= PAGE, 'The sync page exceeds the protocol limit.')
        current_seq, _ = self.checkpoint()
        for event in events:
            body = {key: value for key, value in event.items() if key != 'digest'}
            require(event['digest'] == digest(body) and event['epoch'] == self.epoch
                    and event['protocol'] == PROTOCOL, 'Event identity or integrity mismatch.')
            content = None
            if event['seq'] > current_seq and event['kind'] == 'pdf':
                info = event['payload']
                require(type(info['size']) is int and 0 < info['size'] <= MAX_PDF, 'Invalid PDF size.')
                pdf_bytes += info['size']
                require(pdf_bytes <= MAX_BATCH_PDF, 'PDF transfer exceeds the protocol page limit.')
                content = fetch_pdf(uuid(info['id']), info['size'])
                require(len(content) == info['size'] and sha256(content).hexdigest() == info['checksum'],
                        'Original PDF checksum does not match.')
            validated.append((event, content))
        with transaction(self.path) as db:
            for event, content in validated:
                seq, previous = tip(db)
                if event['seq'] <= seq:
                    require(event_at(db, event['seq'])[0] == event['digest'], 'Conflicting event at an existing sequence.')
                    continue
                require(event['seq'] == seq + 1 and event['previous'] == previous, 'Event gap or changed history.')
                info = event['payload']
                if event['kind'] == 'issued':
                    require(event['origin'] in ('phone', 'desktop'), 'Invalid event origin.')
                    request, snapshot = info['request'], info['snapshot']
                    ident = uuid(request['id'])
                    instant = datetime.fromisoformat(snapshot['issued_at'])
                    require(instant.utcoffset() == timezone.utc.utcoffset(None), 'Expected the authoritative UTC timestamp.')
                    year_start, _ = fiscal_identity(request['date'], instant)
                    last = db.execute('SELECT snapshot FROM invoices ORDER BY rowid DESC LIMIT 1').fetchone()
                    require(last is None or instant >= datetime.fromisoformat(json.loads(last[0])['issued_at']),
                            'The issued event would move authority time backward.')
                    ordinal = advance_year(db, year_start)
                    require(snapshot == make_snapshot(request, ordinal, instant), 'Conflicting financial snapshot.')
                    request_hash = digest({'origin': event['origin'], 'request': request})
                    local = db.execute('SELECT body FROM outbox WHERE id=?', (ident,)).fetchone()
                    if local:
                        require(event['origin'] == 'desktop' and local[0] == canonical(request), 'Conflicting queued request.')
                        db.execute('UPDATE outbox SET confirmed=1 WHERE id=?', (ident,))
                    db.execute('INSERT INTO invoices VALUES(?,?,?,?,?)',
                               (ident, year_start, snapshot['number'], request_hash, canonical(snapshot)))
                else:
                    require(event['kind'] == 'pdf' and event['origin'] == 'phone' and content is not None,
                            'Unknown event or missing PDF.')
                    db.execute('INSERT INTO pdfs VALUES(?,?,?)', (info['id'], info['checksum'], content))
                append(db, event)
            return tip(db)

    def publish(self, root, ident):
        with closing(connect(self.path)) as db:
            data, checksum, snapshot = db.execute('SELECT p.data,p.digest,i.snapshot FROM pdfs p JOIN invoices i '
                                                   'ON p.id=i.id WHERE p.id=?', (uuid(ident),)).fetchone()
        documents = Documents(root)
        target = documents.pdf_path(json.loads(snapshot), create=True)
        documents.copy(target, checksum, lambda output: output.write(data))
        return target


def link_server(phone, context, token):
    """Deliberately exposes the feasibility protocol on loopback only."""
    require(isinstance(token, str) and len(token) == 64, 'Expected a one-pair capability.')

    class Link(BaseHTTPRequestHandler):
        timeout = 8

        def log_message(self, *_):
            pass

        def send(self, status, payload, kind='application/json'):
            self.send_response(status)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_POST(self):
            supplied = self.headers.get_all('Authorization') or []
            if len(supplied) != 1 or not compare_digest(supplied[0].encode(), f'Bearer {token}'.encode()):
                self.send(403, b'{}')
                return
            try:
                lengths = self.headers.get_all('Content-Length') or []
                require(len(lengths) == 1 and lengths[0].isascii() and lengths[0].isdigit()
                        and len(lengths[0]) <= 6 and int(lengths[0]) <= MAX_REQUEST
                        and 'Transfer-Encoding' not in self.headers, 'Invalid body framing.')
                length = int(lengths[0])
                raw = self.rfile.read(length)
                require(len(raw) == length, 'Incomplete request.')
                data = json.loads(raw)
                require(type(data) is dict, 'Expected an object.')
                if self.path == '/issue':
                    response = phone.issue(data, 'desktop')
                elif self.path == '/events':
                    response = phone.events(data['after'])
                elif self.path == '/ack':
                    phone.acknowledge(data['seq'], data['digest'])
                    response = {}
                elif self.path == '/pdf':
                    self.send(200, phone.pdf_chunk(data['id'], data['offset']), 'application/pdf')
                    return
                else:
                    self.send(404, b'{}')
                    return
                self.send(200, canonical(response).encode())
            except (ValueError, TypeError, KeyError, AttributeError, sqlite3.IntegrityError):
                self.send(409, b'{}')

    class Server(ThreadingHTTPServer):
        def get_request(self):
            connection, address = self.socket.accept()
            connection.settimeout(8)
            try:
                return context.wrap_socket(connection, server_side=True), address
            except OSError:
                connection.close()
                raise

    return Server(('127.0.0.1', 0), Link)
