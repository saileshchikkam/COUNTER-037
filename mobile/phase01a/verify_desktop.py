"""Targeted witness acceptance using an isolated signed test peer and real TLS."""
import base64
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import http.client
import json
from pathlib import Path
import ssl
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from uuid import uuid4

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from mobile.phase01a.desktop import ZERO, Witness, desktop_page, encode, tls_endpoint


class WitnessAcceptance(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory(prefix='counter-pilot-test-')
        self.addCleanup(temporary.cleanup)
        self.clock = datetime(2027, 3, 31, 18, 25, tzinfo=timezone.utc)
        self.witness = Witness(Path(temporary.name), 235, clock=lambda: self.clock)
        self.server = tls_endpoint(self.witness, '127.0.0.1', 0)
        self.page = desktop_page(self.witness, '10.0.2.2', self.server.server_port, 0)
        for server in (self.server, self.page):
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
        self.device = ec.generate_private_key(ec.SECP256R1())
        self.epoch = str(uuid4())
        self.events = []
        self.token = self.witness.secret

    def signed(self, action, obj, key=None, pin=None):
        raw = encode(obj)
        signature = base64.b64encode((key or self.device).sign(raw, ec.ECDSA(hashes.SHA256()))).decode()
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        connection = http.client.HTTPSConnection('127.0.0.1', self.server.server_port, context=context, timeout=3)
        with closing(connection):
            connection.connect()
            fingerprint = sha256(connection.sock.getpeercert(binary_form=True)).hexdigest()
            if fingerprint != (pin or self.witness.pin):
                raise ssl.SSLCertVerificationError('Wrong certificate pin')
            connection.request('POST', '/pilot/' + action, raw, {'X-Counter-Signature': signature})
            response = connection.getresponse()
            return response.status, json.loads(response.read())

    def enroll(self, device=None, epoch=None):
        key = device or self.device
        peer = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        return self.signed('enroll', dict(epoch=epoch or self.epoch, peer=base64.b64encode(peer).decode(),
                                         token=self.token), key=key)

    def exchange(self, ack=0, count=None, key=None):
        entries = self.events[:count]
        obj = dict(epoch=self.epoch, cursor=len(entries), head=entries[-1]['digest'] if entries else ZERO,
                   ack=ack, ackDigest=entries[ack - 1]['digest'] if ack else ZERO,
                   nonce=str(uuid4()), events=entries[ack:])
        status, response = self.signed('exchange', obj, key=key)
        if status == 200:
            self.assertEqual(response['nonce'], obj['nonce'])
        return status, response

    def append(self, number, year, source, date, ident=None):
        cursor = len(self.events) + 1
        data = dict(cursor=cursor, previous=self.events[-1]['digest'] if self.events else ZERO,
                    id=ident or str(uuid4()), date=date, year=year, number=str(number).zfill(3),
                    ordinal=number, source=source, product='Example product 2', customer='Example customer 2',
                    grossPaise=11800, taxPaise=1800, synthetic=True, issuedAt=self.clock.isoformat())
        body = encode(data).decode()
        self.events.append(dict(record=body, digest=sha256(body.encode()).hexdigest()))

    def draft(self):
        self.witness.queue()
        result, exchange = self.exchange(ack=len(self.events))
        self.assertEqual(result, 200)
        return exchange['requests'][0]['id']

    def test_one_enrollment_exact_key_retry_and_reject_bad_tls(self):
        with closing(http.client.HTTPConnection('127.0.0.1', self.page.server_port, timeout=3)) as page:
            page.request('GET', '/')
            response = page.getresponse()
            self.assertIn(b'Pairing QR code', response.read())
            page.request('GET', '/pair.svg')
            self.assertIn(b'<svg', page.getresponse().read())
        with self.assertRaises(ssl.SSLCertVerificationError):
            self.signed('exchange', {}, pin='a' * 64)
        self.assertEqual(self.enroll()[0], 200)
        self.assertEqual(self.enroll()[0], 200)
        self.assertEqual(self.enroll(ec.generate_private_key(ec.SECP256R1()), str(uuid4()))[0], 409)
        self.assertEqual(self.exchange(key=ec.generate_private_key(ec.SECP256R1()))[0], 409)

    def test_signed_continuous_235_to_238_replay_rollover_and_stale_witness(self):
        self.assertEqual(self.enroll()[1]['seed'], 235)
        self.witness.update_fixture()
        self.assertEqual(self.exchange()[1]['catalog']['revision'], 2)
        march = '2027-03-31'
        self.append(235, 2026, 'desktop', march, self.draft())
        self.assertEqual(self.exchange()[1]['cursor'], 1)
        self.append(236, 2026, 'desktop', march, self.draft())
        self.assertEqual(self.exchange(1)[1]['cursor'], 2)
        # No call to the witness while the phone's offline receipt is prepared.
        self.append(237, 2026, 'phone', march)
        self.assertEqual(self.exchange(2)[1]['cursor'], 3)
        self.assertEqual(self.exchange(2)[1]['cursor'], 3)
        self.append(238, 2026, 'desktop', march, self.draft())
        self.assertEqual(self.exchange(3)[1]['cursor'], 4)
        self.clock = datetime(2027, 3, 31, 18, 31, tzinfo=timezone.utc)
        self.append(1, 2027, 'phone', '2027-04-01')
        self.assertEqual(self.exchange(4)[1]['cursor'], 5)
        self.assertEqual(self.exchange(2, count=3)[0], 409)
        with closing(self.witness.connect()) as db:
            self.assertEqual(db.execute('SELECT year,ordinal FROM receipts ORDER BY cursor').fetchall(),
                             [(2026, 235), (2026, 236), (2026, 237), (2026, 238), (2027, 1)])
            self.assertEqual([row[0] for row in db.execute('SELECT record FROM receipts ORDER BY cursor')],
                             [entry['record'] for entry in self.events])
