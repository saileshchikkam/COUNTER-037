"""Private synthetic Windows witness, draft queue and local pairing page."""
from contextlib import closing
from datetime import datetime, timezone, timedelta
from hashlib import sha256
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address
import argparse
import base64
import html
from io import BytesIO
import json
from pathlib import Path
from secrets import token_hex
import sqlite3
import ssl
import sys
import time
from threading import Thread
from urllib.parse import urlencode
from uuid import UUID, uuid4

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
import qrcode
import qrcode.image.svg
from zeroconf import ServiceInfo, Zeroconf

from mobile.phase00.fiscal import BUSINESS_ZONE, fiscal_identity
from counter.domain import BillingError

ZERO = '0' * 64
SCHEMA = '''
CREATE TABLE IF NOT EXISTS pilot (id INTEGER PRIMARY KEY CHECK(id=1), seed INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS enrollment (
    id INTEGER PRIMARY KEY CHECK(id=1), epoch TEXT UNIQUE NOT NULL, peer BLOB NOT NULL,
    pairing_digest TEXT UNIQUE NOT NULL
);
CREATE TABLE IF NOT EXISTS receipts (
    cursor INTEGER PRIMARY KEY, digest TEXT UNIQUE NOT NULL, uuid TEXT UNIQUE NOT NULL,
    year INTEGER NOT NULL, ordinal INTEGER NOT NULL, record TEXT NOT NULL, UNIQUE(year, ordinal)
);
CREATE TABLE IF NOT EXISTS requests (id TEXT PRIMARY KEY, day TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS catalog (id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL);
INSERT OR IGNORE INTO catalog VALUES(1,1);
'''


def encode(value):
    return json.dumps(value, ensure_ascii=True, separators=(',', ':'), allow_nan=False).encode('ascii')


def token_digest(value):
    return sha256(bytes.fromhex(value)).hexdigest()


def now():
    return datetime.now(timezone.utc)


def ensure(condition, error):
    if not condition:
        raise ValueError(error)


class Witness:
    def __init__(self, root, seed, clock=now, *, common_name='COUNTER Private Pilot Witness'):
        self.root = root
        self.clock = clock
        self.secret = token_hex(32)
        self.deadline = time.monotonic() + 120
        with closing(self.connect()) as db, db:
            db.executescript(SCHEMA)
            db.execute('INSERT OR IGNORE INTO pilot VALUES(1,?)', (seed,))
            ensure(db.execute('SELECT seed FROM pilot').fetchone()[0] == seed,
                   'The private ledger already has a different fixture seed.')
        self.cert, self.key, self.pin = identity(root, common_name=common_name)

    def connect(self):
        db = sqlite3.connect(self.root / 'desktop-witness.sqlite3', timeout=5)
        db.execute('PRAGMA synchronous=FULL')
        return db

    def today(self):
        return self.clock().astimezone(BUSINESS_ZONE).date().isoformat()

    def check_access(self, db):
        pass

    def rotate_pairing_code(self):
        self.secret = token_hex(32)
        self.deadline = time.monotonic() + 120

    def enroll(self, payload, signature):
        request = json.loads(payload)
        epoch = request['epoch']
        ensure(str(UUID(epoch)) == epoch, 'Invalid epoch.')
        peer = base64.b64decode(request['peer'], validate=True)
        public = serialization.load_der_public_key(peer)
        ensure(isinstance(public, ec.EllipticCurvePublicKey) and isinstance(public.curve, ec.SECP256R1),
               'Invalid handset key.')
        public.verify(base64.b64decode(signature, validate=True), payload, ec.ECDSA(hashes.SHA256()))
        supplied = token_digest(request['token'])
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            self.check_access(db)
            enrolled = db.execute('SELECT epoch,peer,pairing_digest FROM enrollment').fetchone()
            if enrolled:
                ensure(enrolled[:2] == (epoch, peer) and compare_digest(supplied, enrolled[2]),
                       'The private pilot is already enrolled.')
            else:
                ensure(time.monotonic() < self.deadline and compare_digest(supplied, token_digest(self.secret)),
                       'Pairing code expired or invalid.')
                db.execute('INSERT INTO enrollment VALUES(1,?,?,?)', (epoch, peer, supplied))
            ensure(db.execute('SELECT COUNT(*) FROM receipts').fetchone()[0] == 0 or enrolled is not None,
                   'Existing history needs explicit recovery.')
            return dict(seed=db.execute('SELECT seed FROM pilot').fetchone()[0], utc=self.clock().isoformat())

    def accept(self, payload, signature):
        message = json.loads(payload)
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            self.check_access(db)
            self.authenticate(db, payload, signature, message)
            held_cursor, held_digest = self.head(db)
            phone_cursor = message['cursor']
            acknowledged = message['ack']
            ensure(type(phone_cursor) is int and type(acknowledged) is int and
                   0 <= acknowledged <= held_cursor <= phone_cursor, 'Checkpoint mismatch. Issuance must stay locked.')
            ensure(self.at(db, acknowledged) == message['ackDigest'], 'Desktop checkpoint mismatch.')
            ensure(len(message['events']) <= 128, 'Unexpected event batch size.')
            event_cursor = acknowledged
            for entry in message['events']:
                event_cursor += 1
                ensure(event_cursor <= phone_cursor and json.loads(entry['record'])['cursor'] == event_cursor,
                       'Invalid upload window.')
                self.import_receipt(db, entry)
            cursor, head = self.head(db)
            if cursor == phone_cursor:
                ensure(head == message['head'], 'Authority head mismatch.')
            requests = db.execute('''SELECT requests.id, day FROM requests LEFT JOIN receipts
                ON receipts.uuid=requests.id WHERE receipts.uuid IS NULL AND day=? ORDER BY requests.rowid LIMIT 30''',
                                  (self.today(),)).fetchall()
            revision = db.execute('SELECT revision FROM catalog').fetchone()[0]
            return self.decorate_reply(db, message, dict(cursor=cursor, head=head, utc=self.clock().isoformat(),
                nonce=message['nonce'], requests=[dict(id=ident, date=date) for ident, date in requests],
                catalog=dict(revision=revision, product=f'Example product {revision}',
                             customer=f'Example customer {revision}')))

    def authenticate(self, db, payload, signature, message):
        self.check_access(db)
        enrolled = db.execute('SELECT epoch,peer FROM enrollment').fetchone()
        ensure(enrolled is not None and enrolled[0] == message['epoch'], 'Unknown authority.')
        public = serialization.load_der_public_key(enrolled[1])
        public.verify(base64.b64decode(signature, validate=True), payload, ec.ECDSA(hashes.SHA256()))

    def decorate_reply(self, db, message, reply):
        return reply

    @staticmethod
    def head(db):
        return db.execute('SELECT cursor,digest FROM receipts ORDER BY cursor DESC LIMIT 1').fetchone() or (0, ZERO)

    @staticmethod
    def at(db, cursor):
        if cursor == 0:
            return ZERO
        row = db.execute('SELECT digest FROM receipts WHERE cursor=?', (cursor,)).fetchone()
        return row[0] if row else None

    def import_receipt(self, db, entry):
        body = entry['record']
        digest = sha256(body.encode()).hexdigest()
        ensure(compare_digest(entry['digest'], digest), 'Receipt digest mismatch.')
        receipt = json.loads(body)
        cursor = receipt['cursor']
        ident = receipt['id']
        ensure(type(cursor) is int and cursor > 0 and str(UUID(ident)) == ident, 'Invalid receipt identity.')
        existing = self.at(db, cursor)
        if existing is not None:
            ensure(existing == digest, 'Conflicting replay.')
            return
        prior, head = self.head(db)
        ensure(cursor == prior + 1 and receipt['previous'] == head, 'Receipt chain is incomplete.')
        instant = datetime.fromisoformat(receipt['issuedAt'])
        year, _ = fiscal_identity(receipt['date'], instant)
        ensure(receipt['year'] == year and receipt['source'] in ('desktop', 'phone'), 'Invalid fiscal identity.')
        ordinal = receipt['ordinal']
        last = db.execute('SELECT year,ordinal,record FROM receipts ORDER BY cursor DESC LIMIT 1').fetchone()
        expected = db.execute('SELECT seed FROM pilot').fetchone()[0] if last is None else (
            last[1] + 1 if year == last[0] else 1)
        ensure(type(ordinal) is int and ordinal == expected and receipt['number'] == str(ordinal).zfill(3)
               and (not last or (year >= last[0] and instant >= datetime.fromisoformat(json.loads(last[2])['issuedAt']))),
               'Invalid receipt sequence.')
        self.validate_receipt(db, receipt)
        db.execute('INSERT INTO receipts VALUES(?,?,?,?,?,?)', (cursor, digest, ident, year, ordinal, body))

    def validate_receipt(self, db, receipt):
        ensure(receipt['grossPaise'] == 11800 and receipt['taxPaise'] == 1800 and receipt['synthetic'] is True
               and receipt['product'].startswith('Example product ') and receipt['customer'].startswith('Example customer '),
               'Only the private synthetic fixture is allowed.')
        if receipt['source'] == 'desktop':
            ensure(db.execute('SELECT day FROM requests WHERE id=?', (receipt['id'],)).fetchone() == (receipt['date'],),
                   'No matching desktop request.')

    def queue(self):
        with closing(self.connect()) as db, db:
            db.execute('INSERT INTO requests VALUES(?,?)', (str(uuid4()), self.today()))

    def update_fixture(self):
        with closing(self.connect()) as db, db:
            db.execute('UPDATE catalog SET revision=revision+1 WHERE id=1')


def identity(root, *, common_name='COUNTER Private Pilot Witness'):
    cert, key_pem, key_dpapi = root / 'witness.crt', root / 'witness.pem', root / 'witness.dpapi'
    if not cert.exists() and not key_pem.exists() and not key_dpapi.exists():
        with closing(sqlite3.connect(root / 'desktop-witness.sqlite3')) as db:
            ensure(not db.execute('SELECT 1 FROM enrollment').fetchone(), 'The paired desktop TLS identity is missing.')
        private = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])
        today = now()
        public = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                  .public_key(private.public_key()).serial_number(x509.random_serial_number())
                  .not_valid_before(today - timedelta(days=1)).not_valid_after(today + timedelta(days=365))
                  .sign(private, hashes.SHA256()))
        pem_bytes = private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption())
        with cert.open('xb') as file:
            file.write(public.public_bytes(serialization.Encoding.PEM))
        if sys.platform == 'win32':
            from counter.dpapi import write_protected_key
            key = write_protected_key(cert, key_dpapi, pem_bytes)
        else:
            with key_pem.open('xb') as file:
                file.write(pem_bytes)
            key = key_pem
    elif sys.platform == 'win32':
        from counter.dpapi import ensure_protected_key
        key = ensure_protected_key(cert, key_pem, key_dpapi)
    else:
        key = key_pem
    ensure(cert.is_file() and key.is_file(), 'The private desktop TLS identity is incomplete.')
    return cert, key, x509.load_pem_x509_certificate(cert.read_bytes()).fingerprint(hashes.SHA256()).hex()


class QuietHandler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(4)

    def send_body(self, code, data, content_type='application/json'):
        self.send_response(code)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Security-Policy', "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)


def tls_endpoint(witness, bind, port):
    class Wire(QuietHandler):
        def do_POST(self):
            try:
                ensure(not self.headers.get_all('Transfer-Encoding') and len(self.headers.get_all('content-length', [])) == 1,
                       'Invalid pilot request framing.')
                count = int(self.headers.get('content-length', '0'))
                ensure(0 < count <= 512 * 1024, 'Invalid message size.')
                payload = self.rfile.read(count)
                ensure(len(payload) == count, 'Incomplete pilot request.')
                if self.path == '/pilot/enroll':
                    result = witness.enroll(payload, self.headers.get('x-counter-signature', ''))
                elif self.path == '/pilot/original' and hasattr(witness, 'original'):
                    result = witness.original(payload, self.headers.get('x-counter-signature', ''))
                elif self.path == '/pilot/mobile-original' and hasattr(witness, 'mobile_original'):
                    result = witness.mobile_original(payload, self.headers.get('x-counter-signature', ''))
                elif self.path == '/pilot/wake' and hasattr(witness, 'wait_for_change'):
                    result = witness.wait_for_change(payload, self.headers.get('x-counter-signature', ''))
                elif self.path == '/pilot/exchange':
                    result = witness.accept(payload, self.headers.get('x-counter-signature', ''))
                else:
                    self.send_body(404, b'{}')
                    return
                self.send_body(200, encode(result))
            except (ValueError, TypeError, KeyError, OverflowError, InvalidSignature, BillingError, sqlite3.IntegrityError, OSError):
                self.send_body(409, b'{"error":"Pilot message or checkpoint rejected."}')
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    from counter.dpapi import load_tls_chain
    load_tls_chain(tls, witness.cert, witness.key)

    class EncryptedServer(ThreadingHTTPServer):
        def handle_error(self, request, address):
            import sys
            if not isinstance(sys.exc_info()[1], (ConnectionError, ssl.SSLError)):
                super().handle_error(request, address)

        def get_request(self):
            peer, address = super().get_request()
            try:
                return tls.wrap_socket(peer, server_side=True, do_handshake_on_connect=False), address
            except BaseException:
                peer.close()
                raise

    return EncryptedServer((bind, port), Wire)


def desktop_page(witness, connect_ip, tls_port, port):
    csrf = token_hex(32)

    def pairing_payload():
        params = urlencode(dict(host=connect_ip, port=tls_port, pin=witness.pin, token=witness.secret))
        return 'counterpilot://pair?' + params

    class Page(QuietHandler):
        def allowed_host(self):
            return self.headers.get('host') == f'127.0.0.1:{self.server.server_port}'

        def do_GET(self):
            if not self.allowed_host():
                self.send_body(403, b'{}')
                return
            with closing(witness.connect()) as db:
                enrolled = db.execute('SELECT 1 FROM enrollment').fetchone() is not None
                history = db.execute('SELECT record FROM receipts ORDER BY cursor DESC LIMIT 12').fetchall()
                waiting = db.execute('SELECT COUNT(*) FROM requests LEFT JOIN receipts ON uuid=id WHERE uuid IS NULL').fetchone()[0]
            if self.path == '/pair.svg' and not enrolled and time.monotonic() < witness.deadline:
                code = qrcode.make(pairing_payload(), image_factory=qrcode.image.svg.SvgPathImage)
                rendered = BytesIO()
                code.save(rendered)
                self.send_body(200, rendered.getvalue(), 'image/svg+xml')
                return
            if self.path != '/':
                self.send_body(404, b'{}')
                return
            pairing = '<p>Phone enrolled</p>' if enrolled else (
                f'<img src="/pair.svg" width="250" height="250" alt="Pairing QR code"><p>Scan in COUNTER Mobile.</p><details><summary>Show manual pairing code</summary><code>{html.escape(pairing_payload())}</code></details>'
                if time.monotonic() < witness.deadline else '<p>Pairing code expired.</p>')
            row = []
            for (raw,) in history:
                receipt = json.loads(raw)
                label = html.escape(f'{receipt["date"]}  ·  {receipt["number"]}  ·  {receipt["source"]}')
                row.append(f'<li>{label}</li>')
            body = f'''<!doctype html><html lang="en"><meta charset="utf-8"><title>COUNTER Mobile · Desktop Link</title>
<style>body{{margin:48px auto;padding:0 24px;max-width:560px;background:#f3f5fa;color:#18263d;font:17px system-ui}}
section{{padding:24px;border-radius:24px;background:white;margin:20px 0}}button{{padding:12px 18px;margin:6px;border:0;border-radius:16px;background:#21395c;color:white;font:inherit}}h1{{margin:0}}li{{margin:10px 0}}code{{overflow-wrap:anywhere;display:block;margin:12px 0}}</style>
<h1>COUNTER Mobile</h1><p>Private synthetic pilot</p><section><p>Desktop address {connect_ip}:{tls_port}</p>{pairing}
<form method="post"><input type="hidden" name="csrf" value="{csrf}"><button name="action" value="code">New pairing code</button>
<button name="action" value="queue">Queue synthetic invoice</button><button name="action" value="catalog">Update fixture catalog</button></form>
<p>{waiting} drafts awaiting the phone</p></section><section><h2>Committed invoices</h2><ul>{''.join(row)}</ul></section></html>'''
            self.send_body(200, body.encode(), 'text/html; charset=utf-8')

        def do_POST(self):
            from urllib.parse import parse_qs
            if not self.allowed_host():
                self.send_body(403, b'{}')
                return
            count = int(self.headers.get('content-length', '0'))
            if not 0 < count <= 512:
                self.send_body(400, b'{}')
                return
            data = parse_qs(self.rfile.read(count).decode('ascii'))
            if not compare_digest(data.get('csrf', [''])[0], csrf):
                self.send_body(403, b'{}')
                return
            action = data.get('action', [''])[0]
            if action == 'code':
                witness.rotate_pairing_code()
            elif action == 'queue':
                witness.queue()
            elif action == 'catalog':
                witness.update_fixture()
            else:
                self.send_body(400, b'{}')
                return
            self.send_response(303)
            self.send_header('Location', '/')
            self.end_headers()

    return ThreadingHTTPServer(('127.0.0.1', port), Page)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--private-root', required=True, type=Path)
    parser.add_argument('--bind', required=True)
    parser.add_argument('--emulator', action='store_true')
    parser.add_argument('--acceptance-start-235', action='store_true')
    args = parser.parse_args()
    address = IPv4Address(args.bind)
    ensure(address.is_private and not address.is_unspecified and not address.is_link_local
           and (not address.is_loopback or args.emulator), 'Select the private LAN address or explicit emulator mode.')
    ensure(not args.emulator or args.bind == '127.0.0.1', 'The emulator bridge requires loopback.')
    root = args.private_root.resolve()
    ensure(root.name.startswith('counter-pilot-') and 'counter-037' not in {p.lower() for p in root.parts},
           'Choose a dedicated isolated synthetic pilot directory.')
    root.mkdir(parents=True, exist_ok=True)
    witness = Witness(root, 235 if args.acceptance_start_235 else 1)
    with tls_endpoint(witness, args.bind, 0) as tls:
        port = tls.server_port
        connect_ip = '10.0.2.2' if args.emulator else args.bind
        with desktop_page(witness, connect_ip, port, 0) as page:
            discovery = None
            if not args.emulator:
                discovery = Zeroconf(interfaces=[args.bind])
                info = ServiceInfo('_counterpilot._tcp.local.', 'COUNTER Private Pilot._counterpilot._tcp.local.',
                                   addresses=[address.packed], port=port, server='counter-pilot.local.')
                discovery.register_service(info)
            worker = Thread(target=tls.serve_forever, daemon=True)
            worker.start()
            print(f'Desktop pairing page http://127.0.0.1:{page.server_port}/', flush=True)
            try:
                page.serve_forever()
            finally:
                tls.shutdown()
                worker.join()
                if discovery:
                    discovery.close()


if __name__ == '__main__':
    main()
