"""Isolated desktop client for the private Android liveness probe."""
from dataclasses import dataclass, replace
from hashlib import sha256
from hmac import compare_digest
from ipaddress import IPv4Address, IPv4Network
import re
from secrets import token_hex
import socket
import ssl
from urllib.parse import parse_qs, urlsplit

LOCAL_NETWORKS = tuple(map(IPv4Network, ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16',
                                         '169.254.0.0/16')))
HEX = re.compile('[0-9a-f]{64}')


@dataclass(frozen=True, repr=False)
class Pairing:
    host: str
    port: int
    fingerprint: str
    nonce: str

    @classmethod
    def from_qr(cls, payload):
        if len(payload) > 256:
            raise ValueError('Invalid COUNTER Link QR payload.')
        uri = urlsplit(payload)
        if (uri.scheme, uri.netloc, uri.path, uri.fragment) != ('counterlink', 'pair', '', ''):
            raise ValueError('Invalid COUNTER Link QR payload.')
        fields = parse_qs(uri.query, strict_parsing=True, max_num_fields=4)
        if set(fields) != {'host', 'port', 'fingerprint', 'nonce'}:
            raise ValueError('Invalid COUNTER Link QR fields.')
        pairing = cls(fields['host'][0], int(fields['port'][0]), fields['fingerprint'][0], fields['nonce'][0])
        pairing.validate()
        return pairing

    def at(self, host, port):
        pairing = replace(self, host=host, port=port)
        pairing.validate()
        return pairing

    def validate(self):
        address = IPv4Address(self.host)
        if (not (address.is_loopback or any(address in network for network in LOCAL_NETWORKS))
                or not 0 < self.port <= 65535
                or not HEX.fullmatch(self.fingerprint) or not HEX.fullmatch(self.nonce)):
            raise ValueError('Invalid COUNTER Link endpoint.')

    def enroll(self, token):
        self._request(f'PAIR {self.nonce}', token)

    def probe(self, token):
        self._request('PROBE', token)

    def _request(self, operation, token):
        self.validate()
        if not HEX.fullmatch(token):
            raise ValueError('Invalid COUNTER Link credential.')
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        tls.minimum_version = ssl.TLSVersion.TLSv1_2
        tls.check_hostname = False
        # This link uses a self-signed certificate authenticated by a physically scanned pin.
        tls.verify_mode = ssl.CERT_NONE
        with socket.create_connection((self.host, self.port), timeout=3) as raw:
            with tls.wrap_socket(raw) as secured:
                actual = sha256(secured.getpeercert(binary_form=True)).hexdigest()
                if not compare_digest(self.fingerprint, actual):
                    raise ssl.SSLCertVerificationError('COUNTER Link certificate does not match the QR pin.')
                secured.sendall(f'COUNTER/1 {operation} {token}\n'.encode('ascii'))
                with secured.makefile('rb') as response:
                    if response.readline(8) != b'OK\n':
                        raise PermissionError('The phone rejected the COUNTER Link credential.')


def new_credential():
    return token_hex(32)
