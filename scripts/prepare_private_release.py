"""Prepare a signed private pilot manifest locally. No publication or credential upload."""
from argparse import ArgumentParser
from base64 import b64encode
from datetime import datetime, timedelta, timezone
from getpass import getpass
import json
from pathlib import Path
import re
import subprocess
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, load_pem_private_key

from counter.private_update import APK_ID, APK_SIGNER, CHANNEL, PRODUCT, PROTOCOL, VERSION, verified_release
from counter.storage import file_hash


def metadata(path, minimum_os, schema=3):
    return {'file': path.name, 'bytes': path.stat().st_size, 'sha256': file_hash(path),
            'schemaMin': schema, 'schemaMax': schema, 'minimumOs': minimum_os}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--windows', type=Path, required=True)
    parser.add_argument('--android', type=Path, required=True)
    parser.add_argument('--build-tools', type=Path, required=True)
    parser.add_argument('--notes', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--publisher-sha256')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--encrypted-signing-key', type=Path)
    mode.add_argument('--isolated-fixture', action='store_true')
    args = parser.parse_args()
    workspace = Path(__file__).resolve().parents[1]
    output = args.output.resolve()
    if output.is_relative_to(workspace) or output.exists():
        parser.error('Choose a new private staging directory outside the checkout.')
    status = subprocess.check_output(['git','status','--porcelain'],cwd=workspace,text=True)
    if status.strip() and not args.isolated_fixture:
        parser.error('Commit and verify the source checkpoint before preparing a release.')
    build = subprocess.check_output(['git','rev-parse','HEAD'],cwd=workspace,text=True).strip()
    signed_apk = subprocess.check_output([str(args.build_tools/'apksigner.bat'),'verify','--print-certs',str(args.android)],
                                        text=True)
    certs = re.findall(r'certificate SHA-256 digest: ([a-f0-9]{64})',signed_apk)
    if certs != [APK_SIGNER]:
        parser.error('The APK signer differs from the existing private pilot certificate.')
    badging = subprocess.check_output([str(args.build_tools/'aapt2.exe'),'dump','badging',str(args.android)],text=True)
    apk = re.search(r"package: name='([^']+)' versionCode='(\d+)' versionName='([^']+)'", badging)
    if not apk or apk[1] != APK_ID or apk[3] != VERSION:
        parser.error('The APK identity or version differs from the intended private release.')
    if args.encrypted_signing_key:
        pem = args.encrypted_signing_key.resolve()
        if pem.is_relative_to(workspace):
            parser.error('Keep the encrypted signing key outside Git.')
        key = load_pem_private_key(pem.read_bytes(), password=getpass('Release signing passphrase: ').encode())
        if not isinstance(key, Ed25519PrivateKey):
            parser.error('The release key must be an Ed25519 key.')
    else:
        key = Ed25519PrivateKey.generate()
    now = datetime.now(timezone.utc)
    win = {**metadata(args.windows,10240),'publisherSha256':args.publisher_sha256}
    android = {**metadata(args.android,34,4),'applicationId':APK_ID,'signerSha256':APK_SIGNER,'versionCode':int(apk[2])}
    manifest = dict(schema=1,id=str(uuid4()),product=PRODUCT,channel=CHANNEL,version=VERSION,
        minimumVersion='0.4.0-dev',build=build,published=now.isoformat(),expires=(now+timedelta(days=14)).isoformat(),
        protocolMin=PROTOCOL,protocolMax=PROTOCOL,notes=args.notes.read_text(encoding='utf-8-sig').strip(),
        packages={'windows':win,'android':android})
    data=json.dumps(manifest,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode('utf-8')
    envelope=json.dumps({'manifest':b64encode(data).decode(),'signature':b64encode(key.sign(data)).decode()}).encode()
    for platform, schema, os_version in [('windows',3,26100),('android',4,36)]:
        verified_release(envelope,key.public_key(),platform,schema,os_version,current='0.4.0-dev',version_code=7)
    output.mkdir(parents=True)
    (output/'signed-release.json').write_bytes(envelope)
    (output/'release-public-key.b64').write_text(b64encode(key.public_key().public_bytes(
        Encoding.DER,PublicFormat.SubjectPublicKeyInfo)).decode(),encoding='ascii')
    (output/'release-notes.txt').write_text(manifest['notes'],encoding='utf-8')
    print(f"Verified local release manifest for {VERSION} ({manifest['id']})")


if __name__ == '__main__':
    main()
