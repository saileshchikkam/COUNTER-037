"""Prepare a signed public stable release manifest locally. Never publishes."""
from argparse import ArgumentParser
from base64 import b64decode, b64encode
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, load_der_private_key

from counter.dpapi import unprotect_bytes
from counter.private_update import PROTOCOL, VERSION, verified_release, windows_publisher
from counter.storage import SCHEMA, file_hash
from counter.edition import edition_config

ENTROPY = b'counter-037-public-manifest-signing-v1'
SIGNER = 'cf956f05ff12b5749b62b43f0fb6159cb15c0dd3872bb360b2264e626c47efd0'
APP_ID = 'com.counter.mobile'
ROOT = Path(__file__).resolve().parents[1]

def main():
    parser = ArgumentParser(description=__doc__)
    for flag in ('windows','android','build-tools','notes','output','protected-key'):
        parser.add_argument('--'+flag, type=Path, required=True)
    parser.add_argument('--publisher-sha256', required=True)
    args = parser.parse_args()

    if not re.fullmatch(r'\d+\.\d+\.\d+', VERSION) or edition_config()['editionId'] != 'public':
        parser.error('Only an actually qualified stable public build may be prepared.')
    if args.windows.name != f'COUNTER-037-Setup-{VERSION}-x64.exe' or args.android.name != f'COUNTER-037-{VERSION}.apk':
        parser.error('Supply the exact public stable artifact names.')
    if args.output.exists() or args.output.resolve().is_relative_to(ROOT) or args.protected_key.resolve().is_relative_to(ROOT):
        parser.error('Use a new staging folder and the protected signing identity outside Git.')
    if subprocess.check_output(['git','status','--porcelain'], cwd=ROOT, text=True).strip():
        parser.error('Commit and audit the public source before preparing a release.')
    if not re.fullmatch(r'[a-f0-9]{64}', args.publisher_sha256):
        parser.error('Supply the actual independently approved Windows publisher certificate hash.')
    windows_publisher(args.windows, args.publisher_sha256)

    signed = subprocess.check_output([str(args.build_tools/'apksigner.bat'),'verify','--print-certs',str(args.android)],text=True)
    if re.findall(r'certificate SHA-256 digest: ([a-f0-9]{64})',signed) != [SIGNER]:
        parser.error('The APK does not retain the public application signing certificate.')
    badging = subprocess.check_output([str(args.build_tools/'aapt2.exe'),'dump','badging',str(args.android)],text=True)
    apk = re.search(r"package: name='([^']+)' versionCode='(\d+)' versionName='([^']+)'",badging)
    if not apk or apk[1] != APP_ID or apk[3] != VERSION or int(apk[2]) <= 10:
        parser.error('The public APK identity, stable version or upgrade version code is invalid.')

    key = load_der_private_key(unprotect_bytes(args.protected_key.read_bytes(), ENTROPY), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        parser.error('The public release-metadata signing identity is invalid.')
    config = json.loads((ROOT/'mobile/phase01a/app/android/app/src/public/assets/public-update.json').read_text())
    public_key = key.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    if b64decode(config['publicKey'],validate=True) != public_key:
        parser.error('The protected key does not match the public app verification identity.')

    def meta(path, schema, minimum_os):
        return dict(file=path.name,bytes=path.stat().st_size,sha256=file_hash(path),schemaMin=schema,schemaMax=schema,minimumOs=minimum_os)
    windows = dict(**meta(args.windows,SCHEMA,19045),publisherSha256=args.publisher_sha256)
    android = dict(**meta(args.android,4,34),applicationId=APP_ID,signerSha256=SIGNER,versionCode=int(apk[2]))
    now=datetime.now(timezone.utc)
    manifest=dict(schema=1,id=str(uuid4()),product='counter-mobile-public',channel='public',
        version=VERSION,minimumVersion='1.0.0-rc9',build=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        published=now.isoformat(),expires=(now+timedelta(days=14)).isoformat(),protocolMin=PROTOCOL,protocolMax=PROTOCOL,
        notes=args.notes.read_text(encoding='utf-8-sig').strip(),packages=dict(windows=windows,android=android))
    body=json.dumps(manifest,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()
    envelope=json.dumps(dict(manifest=b64encode(body).decode(),signature=b64encode(key.sign(body)).decode())).encode()
    for platform,schema,os_version in [('windows',SCHEMA,26100),('android',4,36)]:
        verified_release(envelope,key.public_key(),platform,schema,os_version,current='1.0.0-rc9',
            version_code=10,product='counter-mobile-public',channel='public',apk_id=APP_ID,apk_signer=SIGNER)
    args.output.mkdir(parents=True)
    (args.output/'COUNTER-037-release.json').write_bytes(envelope)
    (args.output/'SHA256SUMS.txt').write_text(
        '\n'.join(f'{item["sha256"]}  {item["file"]}' for item in (windows,android))+'\n',encoding='ascii')
    print('Verified local stable release metadata. No publication performed.')

if __name__ == '__main__':
    main()
