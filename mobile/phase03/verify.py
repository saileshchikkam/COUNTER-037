"""Synthetic Phase 03 authority boundaries and local discovery verification."""

from base64 import b64decode
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from counter.domain import BillingError
from counter.mobile_discovery import DiscoveryOffer, destinations
from mobile.phase00.key_link import canonical, digest, transaction
from mobile.phase01a.desktop import Witness
from mobile.phase02c.authority import create_fixture, message
from mobile.phase02c.verify import MARCH, APRIL, instant, issue


def seed_history(devices, final_ordinal):
    """Generate a signed historical synthetic ledger before exercising normal issuance."""
    phone, desktop = devices['mobile'], devices['desktop']
    private = serialization.load_der_private_key(phone.fence.read()[1], password=None)
    previous = phone.genesis
    records = []
    for ordinal in range(1, final_ordinal + 1):
        body = dict(kind='invoice', enrollment=phone.enrollment, id=str(uuid4()), cursor=ordinal,
                    previous=previous, revision=0, day=MARCH, year=2026, number=str(ordinal).zfill(3),
                    snapshot=digest({'synthetic': True, 'ordinal': ordinal}), **{'from':'mobile'})
        signature = private.sign(message('event', body), ec.ECDSA(hashes.SHA256())).hex()
        records.append((ordinal, body['id'], canonical(body), signature))
        previous = digest(body)
    for device in devices.values():
        with transaction(device.path) as db:
            db.executemany('INSERT INTO events VALUES(?,?,?,?)', records)
        device.fence.advance(device.genesis, previous)
        assert device.status()['ordinal'] == final_ordinal


class AuthorityBoundary(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory(prefix='counter-phase03-fixture-')
        self.addCleanup(scratch.cleanup)
        self.devices = create_fixture(Path(scratch.name) / 'pair', str(uuid4()))
        self.mobile, self.desktop = self.devices['mobile'], self.devices['desktop']

    def transfer(self, source, target):
        ready = target.ready(str(uuid4()))
        grant = source.transfer(ready)
        target.receive(grant)
        self.assertEqual(source.transfer(ready), grant)
        self.assertEqual(target.receive(grant), grant)
        self.assertEqual(source.status(), target.status())

    def test_236_237_238_and_rollover_each_holder(self):
        seed_history(self.devices, 235)
        self.transfer(self.mobile, self.desktop)
        first = issue(self.desktop)
        self.assertEqual(first[0]['number'], '236')
        with self.assertRaisesRegex(BillingError, 'save a draft'):
            issue(self.mobile)
        self.mobile.receive(first)
        self.transfer(self.desktop, self.mobile)
        second = issue(self.mobile)
        self.assertEqual(second[0]['number'], '237')
        self.desktop.receive(second)
        self.transfer(self.mobile, self.desktop)
        third = issue(self.desktop)
        self.assertEqual(third[0]['number'], '238')
        self.mobile.receive(third)
        self.assertEqual(self.desktop.status(), self.mobile.status())
        april_first = issue(self.desktop, APRIL)
        self.assertEqual(april_first[0]['number'], '001')
        self.mobile.receive(april_first)
        retry = self.desktop.issue(first[0]['id'], MARCH, instant(APRIL),
                                   {'synthetic': True, 'grossPaise':11800})
        self.assertEqual(retry, first)
        self.transfer(self.desktop, self.mobile)
        april_second = issue(self.mobile, APRIL)
        self.assertEqual(april_second[0]['number'], '002')
        self.desktop.receive(april_second)
        self.assertEqual(self.desktop.history(), self.mobile.history())

    def test_mobile_rollover_before_transfer_and_999_to_1000(self):
        seed_history(self.devices, 998)
        last = issue(self.mobile)
        self.assertEqual(last[0]['number'], '999')
        self.desktop.receive(last)
        self.transfer(self.mobile, self.desktop)
        thousand = issue(self.desktop)
        self.assertEqual(thousand[0]['number'], '1000')
        self.mobile.receive(thousand)
        self.transfer(self.desktop, self.mobile)
        april = issue(self.mobile, APRIL)
        self.assertEqual(april[0]['number'], '001')
        self.desktop.receive(april)
        self.transfer(self.mobile, self.desktop)
        self.assertEqual(issue(self.desktop, APRIL)[0]['number'], '002')


class DiscoveryAcceptance(unittest.TestCase):
    def test_only_selected_on_link_private_destinations(self):
        self.assertEqual(destinations('192.168.41.20', 24,
                         ['192.168.41.1', '192.168.42.1', '8.8.8.8', '192.168.41.20']),
                         ['192.168.41.1', '192.168.41.255'])
        self.assertEqual(destinations('10.137.46.178', 24, ['10.137.46.135']),
                         ['10.137.46.135', '10.137.46.255'])
        self.assertEqual(destinations('203.0.113.7', 24, ['203.0.113.1']), [])
        self.assertEqual(destinations('192.168.4.5', 32, ['192.168.4.1']), [])

    def test_actual_udp_payload_and_tls_identity(self):
        with TemporaryDirectory(prefix='counter-discovery-test-') as scratch:
            witness = Witness(Path(scratch), 1)
            offer = DiscoveryOffer('192.168.41.20', 3039, witness.cert, witness.key)
            with closing(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) as receiver, \
                    closing(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) as sender:
                receiver.bind(('127.0.0.1', 0))
                receiver.settimeout(1)
                sender.sendto(offer.packet, receiver.getsockname())
                packet = receiver.recv(1501)
            fields = packet.split(b'\n')
            self.assertEqual(fields[:3], [b'COUNTER-DESKTOP/1', b'192.168.41.20', b'3039'])
            cert = x509.load_der_x509_certificate(b64decode(fields[3]))
            self.assertEqual(sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest(), witness.pin)
            signed = b'\n'.join(fields[:3])
            signature = b64decode(fields[4])
            cert.public_key().verify(signature, signed, ec.ECDSA(hashes.SHA256()))
            with self.assertRaises(InvalidSignature):
                cert.public_key().verify(signature, signed.replace(b'3039', b'3040'), ec.ECDSA(hashes.SHA256()))

    def test_public_interface_or_bad_port_rejected(self):
        with TemporaryDirectory(prefix='counter-discovery-test-') as scratch:
            witness = Witness(Path(scratch), 1)
            for host, port in [('8.8.8.8', 3039), ('192.168.1.4', 0)]:
                with self.assertRaises(ValueError):
                    DiscoveryOffer(host, port, witness.cert, witness.key)


if __name__ == '__main__':
    unittest.main()
