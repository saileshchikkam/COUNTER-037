"""Controlled wire-level TLS traffic inspection and rejection verification on synthetic fixtures."""
import json
import socket
import ssl
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import hashes, serialization

from counter.domain import new_draft
from mobile.phase01a import verify_phase02


class ControlledTrafficVerification(verify_phase02.FinancialPipeline):
    def test_wire_bytes_contain_no_plaintext_financial_payload_and_reject_rogue_clients(self):
        self.assertEqual(self.enroll()[0], 200)
        self.link.start('127.0.0.1')
        target_host, target_port = self.link.server.server_address

        captured = bytearray()
        capture_lock = threading.Lock()
        stop_event = threading.Event()

        proxy_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        proxy_sock.bind(('127.0.0.1', 0))
        proxy_sock.listen(8)
        proxy_sock.settimeout(0.2)
        proxy_port = proxy_sock.getsockname()[1]

        def pipe(src, dst):
            try:
                while not stop_event.is_set():
                    data = src.recv(16384)
                    if not data:
                        break
                    with capture_lock:
                        captured.extend(data)
                    dst.sendall(data)
            except OSError:
                pass
            finally:
                for s in (src, dst):
                    try:
                        s.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    try:
                        s.close()
                    except OSError:
                        pass

        def accept_loop():
            while not stop_event.is_set():
                try:
                    client, _ = proxy_sock.accept()
                except TimeoutError:
                    continue
                except OSError:
                    break
                upstream = socket.create_connection((target_host, target_port), timeout=5)
                threading.Thread(target=pipe, args=(client, upstream), daemon=True).start()
                threading.Thread(target=pipe, args=(upstream, client), daemon=True).start()

        accept_thread = threading.Thread(target=accept_loop, daemon=True)
        accept_thread.start()

        try:
            # Verify negotiated TLS protocol, cipher, and pinned certificate through the recording proxy.
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            with socket.create_connection(('127.0.0.1', proxy_port), timeout=5) as raw:
                with ctx.wrap_socket(raw, server_hostname='127.0.0.1') as tls:
                    tls_version = tls.version()
                    cipher = tls.cipher()
                    self.assertIn(tls_version, ('TLSv1.2', 'TLSv1.3'))
                    from hashlib import sha256
                    self.assertEqual(sha256(tls.getpeercert(binary_form=True)).hexdigest(), self.witness.pin)
                    body = json.dumps({
                        **self.payload(),
                        'authorityNext': {'day': self.witness.today(), 'ordinal': 1},
                    }, separators=(',', ':')).encode('utf-8')
                    sig = self.device.sign(body, ec.ECDSA(hashes.SHA256()))
                    import base64
                    req = (
                        f'POST /pilot/exchange HTTP/1.1\r\n'
                        f'Host: 127.0.0.1:{proxy_port}\r\n'
                        f'Content-Type: application/json\r\n'
                        f'Content-Length: {len(body)}\r\n'
                        f'X-Counter-Signature: {base64.b64encode(sig).decode("ascii")}\r\n'
                        f'Connection: close\r\n\r\n'
                    ).encode('ascii') + body
                    tls.sendall(req)
                    response = b''
                    while True:
                        chunk = tls.recv(4096)
                        if not chunk:
                            break
                        response += chunk
                    self.assertIn(b'200 OK', response)

            # Confirm a synthetic financial record sent over pinned TLS leaves zero plaintext on the wire.
            date = self.witness.today()
            event = self.invoice('phone', 1, date)
            self.append(event)
            with socket.create_connection(('127.0.0.1', proxy_port), timeout=5) as raw:
                with ctx.wrap_socket(raw, server_hostname='127.0.0.1') as tls:
                    body = json.dumps({
                        **self.payload(0),
                        'events': self.events[:1],
                        'authorityNext': {'day': date, 'ordinal': 2},
                    }, separators=(',', ':')).encode('utf-8')
                    sig = self.device.sign(body, ec.ECDSA(hashes.SHA256()))
                    import base64
                    req = (
                        f'POST /pilot/exchange HTTP/1.1\r\n'
                        f'Host: 127.0.0.1:{proxy_port}\r\n'
                        f'Content-Type: application/json\r\n'
                        f'Content-Length: {len(body)}\r\n'
                        f'X-Counter-Signature: {base64.b64encode(sig).decode("ascii")}\r\n'
                        f'Connection: close\r\n\r\n'
                    ).encode('ascii') + body
                    tls.sendall(req)
                    response = b''
                    while True:
                        chunk = tls.recv(4096)
                        if not chunk:
                            break
                        response += chunk
                    self.assertIn(b'200 OK', response)

            # Plaintext HTTP request to the TLS listener must be rejected (no plaintext fallback).
            with socket.create_connection(('127.0.0.1', proxy_port), timeout=3) as plain:
                plain.sendall(b'GET /pilot/exchange HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n')
                reply = plain.recv(1024)
                self.assertNotIn(b'200 OK', reply)

            # Unauthorized device key must be rejected (409).
            rogue_key = ec.generate_private_key(ec.SECP256R1())
            code, _ = self.signed('exchange', {**self.payload(1), 'authorityNext': {'day': date, 'ordinal': 2}}, key=rogue_key)
            self.assertEqual(code, 409)

            # Inspect captured encrypted wire bytes.
            wire = bytes(captured)
            self.assertGreater(len(wire), 500)
            for forbidden in (b'Example customer', b'Example product', b'authorityNext', b'grossPaise', b'billing_requests', b'X-Counter-Signature'):
                self.assertNotIn(forbidden, wire)
            print(f'PHASE05S WIRE CAPTURE VERIFIED: {len(wire)} bytes, {tls_version}, cipher={cipher[0]}, 0 plaintext leaks')
        finally:
            stop_event.set()
            proxy_sock.close()
