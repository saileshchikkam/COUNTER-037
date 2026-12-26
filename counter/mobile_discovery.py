"""Private LAN discovery hints authenticated by the existing desktop certificate."""

import ctypes
from ipaddress import IPv4Address, IPv4Network
import socket
import struct
import sys

from base64 import b64encode
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from counter.dpapi import load_private_key

PORT = 47837
MARKER = 'COUNTER-DESKTOP/1'
PRIVATE = tuple(IPv4Network(item) for item in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))


def private_address(address):
    return any(address in network for network in PRIVATE)


def default_gateways(index):
    """Read selected-interface IPv4 defaults using the Windows IP Helper API."""
    if sys.platform != 'win32' or index is None:
        return []
    get_table = ctypes.WinDLL('iphlpapi.dll').GetIpForwardTable
    get_table.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32), ctypes.c_int]
    get_table.restype = ctypes.c_uint32
    needed = ctypes.c_uint32()
    if get_table(None, ctypes.byref(needed), 0) != 122 or not 4 <= needed.value <= 4 * 1024 * 1024:
        return []
    buffer = ctypes.create_string_buffer(needed.value)
    if get_table(buffer, ctypes.byref(needed), 0):
        return []
    count = struct.unpack_from('=I', buffer, 0)[0]
    if count > (needed.value - 4) // 56:
        return []
    gateways = []
    for offset in range(4, 4 + count * 56, 56):
        row = struct.unpack_from('=14I', buffer, offset)
        dest, mask, _, hop, interface, route_type = row[:6]
        if dest == mask == 0 and interface == index and route_type == 4:
            gateways.append(str(IPv4Address(struct.pack('=I', hop))))
    return gateways


def destinations(address, prefix, gateways):
    local = IPv4Address(address)
    if not private_address(local):
        return []
    network = IPv4Network((local, prefix), strict=False)
    # Limit hints to this on-link private subnet. Never send to the internet or another adapter.
    allowed = {IPv4Address(hop) for hop in gateways}
    if network.prefixlen < 31:
        allowed.add(network.broadcast_address)
        allowed.discard(network.network_address)
    allowed.discard(local)
    return sorted(str(hop) for hop in allowed if hop in network and private_address(hop))


class DiscoveryOffer:
    def __init__(self, address, port, certificate_path, key_path, *, discovery_port=PORT, marker=MARKER):
        local = IPv4Address(address)
        if not private_address(local) or not 1 <= port <= 65535 or not 1 <= discovery_port <= 65535:
            raise ValueError('Discovery requires a private local address and TCP port.')
        self.address = str(local)
        self.discovery_port = discovery_port
        cert = x509.load_pem_x509_certificate(certificate_path.read_bytes())
        key = load_private_key(certificate_path, key_path)
        from cryptography.hazmat.primitives.asymmetric import ec
        message = f'{marker}\n{self.address}\n{port}'.encode('ascii')
        signed = key.sign(message, ec.ECDSA(hashes.SHA256()))
        self.packet = b'\n'.join((message, b64encode(cert.public_bytes(serialization.Encoding.DER)), b64encode(signed)))
        if len(self.packet) > 1500:
            raise ValueError('Desktop discovery offer exceeds the local packet limit.')

    def send(self, adapter):
        prefix = next((entry.network_prefix for entry in adapter.ips if entry.ip == self.address), None)
        if prefix is None:
            return
        targets = destinations(self.address, prefix, default_gateways(adapter.index))
        if not targets:
            return
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
            connection.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            connection.setsockopt(socket.IPPROTO_IP, socket.IP_TTL, 1)
            connection.bind((self.address, 0))
            for target in targets:
                try:
                    connection.sendto(self.packet, (target, self.discovery_port))
                except OSError:
                    # The interface may have changed. Next network check will retry.
                    continue
