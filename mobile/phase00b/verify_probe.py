"""Cross-runtime TLS tests. Android platform integration needs a handset."""
from contextlib import contextmanager
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import socket
import ssl
from subprocess import PIPE, Popen, TimeoutExpired, run
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch

from mobile.phase00b.desktop_probe import Pairing, new_credential

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'android/src/main/java/com/counter/mobile/link/Probe.java'
FIXTURE = 'com.counter.mobile.link.ProbeFixture'


class JdkProbe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = TemporaryDirectory(prefix='counter-link-dev-')
        cls.addClassCleanup(temporary.cleanup)
        cls.root = Path(temporary.name)
        cls.keys = cls.root / 'fixture.p12'
        run(['javac', '-d', cls.root, SOURCE, ROOT / 'ProbeFixture.java'], check=True, timeout=30)
        run(['keytool', '-genkeypair', '-alias', 'fixture', '-keyalg', 'EC', '-groupname', 'secp256r1',
             '-storetype', 'PKCS12', '-keystore', cls.keys, '-storepass', 'test-fixture',
             '-dname', 'CN=COUNTER Loopback Fixture', '-validity', '1'],
            check=True, capture_output=True, timeout=30)

    @contextmanager
    def endpoint(self, saved):
        with Popen(['java', '-cp', self.root, FIXTURE, self.keys, saved],
                   stdin=PIPE, stdout=PIPE, text=True) as java:
            try:
                port = int(java.stdout.readline())
                yield port, java.stdout.readline().strip()
            finally:
                java.stdin.close()
                try:
                    java.wait(timeout=6)
                except TimeoutExpired:
                    java.kill()
                    raise

    def test_pin_and_single_peer(self):
        saved = self.root / 'peer-first'
        with self.endpoint(saved) as (_, qr):
            pairing = Pairing.from_qr(qr)
            token = new_credential()
            with self.assertRaises(ssl.SSLCertVerificationError):
                replace(pairing, fingerprint='0' * 64).enroll(token)
            self.assertFalse(saved.exists())
            with self.assertRaises(PermissionError):
                pairing.probe(token)
            with self.assertRaises(PermissionError):
                replace(pairing, nonce='0' * 64).enroll(token)
            pairing.enroll(token)
            pairing.enroll(token)
            pairing.probe(token)
            with self.assertRaises(PermissionError):
                pairing.enroll(new_credential())
            with self.assertRaises(PermissionError):
                pairing.probe(new_credential())
            self.assertEqual(saved.read_bytes(), sha256(bytes.fromhex(token)).digest())

    def test_interrupted_enrollment_and_restart(self):
        saved = self.root / 'peer-restart'
        token = new_credential()
        with self.endpoint(saved) as (port, qr):
            pairing = Pairing.from_qr(qr)

            class InterruptedAfterSend(Exception):
                pass

            # Fail while opening the response, after the real client pinned and sent the request.
            real_makefile = ssl.SSLSocket.makefile
            def drop_response(connection, *args, **kwargs):
                if connection.getpeername()[1] == port:
                    raise InterruptedAfterSend
                return real_makefile(connection, *args, **kwargs)

            with patch.object(ssl.SSLSocket, 'makefile', drop_response):
                with self.assertRaises(InterruptedAfterSend):
                    pairing.enroll(token)

            deadline = monotonic() + 3
            while not saved.exists() and monotonic() < deadline:
                sleep(.01)
            self.assertTrue(saved.exists())
            pairing.enroll(token)
            pairing.probe(token)

        with self.assertRaises(OSError):
            with socket.create_connection((pairing.host, pairing.port), timeout=2):
                self.fail('The stopped development listener accepted a connection.')
        with self.endpoint(saved) as (port, qr):
            self.assertEqual(qr, 'null')
            pairing.at('127.0.0.1', port).probe(token)
            with self.assertRaises(PermissionError):
                pairing.at('127.0.0.1', port).probe(new_credential())

    def test_only_local_canonical_enrollment_payloads(self):
        fields = '&fingerprint=' + '0' * 64 + '&nonce=' + '1' * 64
        for bad in (
            'counterlink://pair?host=203.0.113.7&port=2027' + fields,
            'counterlink://pair?host=127.0.0.1&port=0' + fields,
            'counterlink://pair?host=127.0.0.1&port=2027&port=2028' + fields,
            'http://pair?host=127.0.0.1&port=2027' + fields,
        ):
            with self.subTest(payload=bad), self.assertRaises(ValueError):
                Pairing.from_qr(bad)
