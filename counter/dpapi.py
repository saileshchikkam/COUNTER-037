"""Windows DPAPI key protection and memory-safe key loading helpers."""

import ctypes
from ctypes import POINTER, Structure, byref, c_byte, c_wchar_p, cast, create_string_buffer, memmove
from hashlib import sha256
import os
from pathlib import Path
from secrets import token_bytes
import ssl
import sys
from tempfile import TemporaryDirectory

from cryptography import x509
from cryptography.hazmat.primitives import serialization

from .domain import BillingError, require

CRYPTPROTECT_UI_FORBIDDEN = 0x01
KEY_ENTROPY = b'counter-037-witness-key-v1'
SEAL_ENTROPY = b'counter-037-authority-seal-v1'


class _DataBlob(Structure):
    _fields_ = [('cbData', ctypes.c_uint32), ('pbData', POINTER(c_byte))]


def _blob(data: bytes):
    buffer = create_string_buffer(data, len(data)) if data else create_string_buffer(1)
    return _DataBlob(len(data), cast(buffer, POINTER(c_byte))), buffer


def _dpapi_call(protect: bool, data: bytes, entropy: bytes, description: str = 'COUNTER-037') -> bytes:
    require(sys.platform == 'win32', 'Windows DPAPI protection is available only on Windows.')
    crypt32 = ctypes.WinDLL('crypt32.dll')
    kernel32 = ctypes.WinDLL('kernel32.dll')
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    in_blob, _in_buf = _blob(data)
    ent_blob, _ent_buf = _blob(entropy)
    out_blob = _DataBlob()
    if protect:
        crypt32.CryptProtectData.argtypes = [
            POINTER(_DataBlob), c_wchar_p, POINTER(_DataBlob), ctypes.c_void_p,
            ctypes.c_void_p, ctypes.c_uint32, POINTER(_DataBlob),
        ]
        crypt32.CryptProtectData.restype = ctypes.c_int
        ok = crypt32.CryptProtectData(
            byref(in_blob), description, byref(ent_blob), None, None,
            CRYPTPROTECT_UI_FORBIDDEN, byref(out_blob),
        )
    else:
        crypt32.CryptUnprotectData.argtypes = [
            POINTER(_DataBlob), ctypes.c_void_p, POINTER(_DataBlob), ctypes.c_void_p,
            ctypes.c_void_p, ctypes.c_uint32, POINTER(_DataBlob),
        ]
        crypt32.CryptUnprotectData.restype = ctypes.c_int
        ok = crypt32.CryptUnprotectData(
            byref(in_blob), None, byref(ent_blob), None, None,
            CRYPTPROTECT_UI_FORBIDDEN, byref(out_blob),
        )
    if not ok:
        raise BillingError(
            'Protected Windows security material could not be ' + ('sealed.' if protect else 'decrypted.')
        )
    try:
        result = create_string_buffer(out_blob.cbData)
        if out_blob.cbData:
            memmove(result, out_blob.pbData, out_blob.cbData)
        return bytes(result.raw)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(out_blob.pbData)


def protect_bytes(data: bytes, entropy: bytes = KEY_ENTROPY, *, description: str = 'COUNTER-037') -> bytes:
    require(isinstance(data, (bytes, bytearray)) and len(data) > 0, 'Missing data to protect.')
    return _dpapi_call(True, bytes(data), entropy, description)


def unprotect_bytes(blob: bytes, entropy: bytes = KEY_ENTROPY) -> bytes:
    require(isinstance(blob, (bytes, bytearray)) and len(blob) > 0, 'Protected security blob is missing or empty.')
    return _dpapi_call(False, bytes(blob), entropy)


def _write_atomic(target: Path, payload: bytes):
    temp = target.with_name(f'.{target.name}.{token_bytes(6).hex()}.tmp')
    try:
        with temp.open('wb') as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def _matching_key(cert_path: Path, pem_bytes: bytes):
    cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
    private = serialization.load_pem_private_key(pem_bytes, password=None)
    pub_expected = cert.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    pub_actual = private.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    require(pub_expected == pub_actual, 'The protected identity key does not match its certificate.')
    return private


def ensure_protected_key(cert_path: Path, pem_path: Path, dpapi_path: Path) -> Path:
    """Protect a legacy witness.pem via Windows DPAPI and verify round-trip before removal."""
    require(sys.platform == 'win32', 'DPAPI witness protection requires Windows.')
    if dpapi_path.is_file():
        pem_bytes = unprotect_bytes(dpapi_path.read_bytes())
        _matching_key(cert_path, pem_bytes)
        if pem_path.exists():
            # Clean up leftover unencrypted file only after DPAPI key is verified valid.
            pem_path.unlink(missing_ok=True)
        return dpapi_path
    require(pem_path.is_file() and cert_path.is_file(), 'The desktop witness identity key is missing.')
    pem_bytes = pem_path.read_bytes()
    _matching_key(cert_path, pem_bytes)
    sealed = protect_bytes(pem_bytes, description='COUNTER-037 Witness Identity Key')
    _write_atomic(dpapi_path, sealed)
    verified = unprotect_bytes(dpapi_path.read_bytes())
    require(sha256(verified).digest() == sha256(pem_bytes).digest(), 'DPAPI round-trip verification failed.')
    _matching_key(cert_path, verified)
    pem_path.unlink()
    return dpapi_path


def write_protected_key(cert_path: Path, dpapi_path: Path, pem_bytes: bytes) -> Path:
    _matching_key(cert_path, pem_bytes)
    sealed = protect_bytes(pem_bytes, description='COUNTER-037 Witness Identity Key')
    _write_atomic(dpapi_path, sealed)
    verified = unprotect_bytes(dpapi_path.read_bytes())
    require(verified == pem_bytes, 'DPAPI witness verification failed.')
    return dpapi_path


def read_private_pem(cert_path: Path, key_path: Path) -> bytes:
    dpapi_path = key_path if key_path.suffix == '.dpapi' else key_path.with_suffix('.dpapi')
    if dpapi_path.is_file():
        pem_bytes = unprotect_bytes(dpapi_path.read_bytes())
        _matching_key(cert_path, pem_bytes)
        return pem_bytes
    require(key_path.suffix != '.dpapi', 'The DPAPI-protected desktop key is missing.')
    pem_bytes = key_path.read_bytes()
    _matching_key(cert_path, pem_bytes)
    return pem_bytes


def load_private_key(cert_path: Path, key_path: Path):
    return _matching_key(cert_path, read_private_pem(cert_path, key_path))


def load_tls_chain(tls: ssl.SSLContext, cert_path: Path, key_path: Path):
    """Load certificate chain into SSLContext without leaving an unencrypted key on disk."""
    dpapi_path = key_path if key_path.suffix == '.dpapi' else key_path.with_suffix('.dpapi')
    if not dpapi_path.is_file() and key_path.is_file() and key_path.suffix != '.dpapi':
        tls.load_cert_chain(cert_path, key_path)
        return
    private = load_private_key(cert_path, dpapi_path)
    passphrase = token_bytes(32)
    encrypted = private.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(passphrase),
    )
    with TemporaryDirectory(prefix='.counter-tls-', dir=cert_path.parent) as scratch:
        ephemeral = Path(scratch) / 'key.enc.pem'
        ephemeral.write_bytes(encrypted)
        tls.load_cert_chain(str(cert_path), str(ephemeral), password=passphrase)
