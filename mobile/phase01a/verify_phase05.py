"""Focused isolated private update and recovery verification."""
from base64 import b64encode
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase, mock
from uuid import uuid4
import ipaddress
import json
import ssl

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from cryptography.x509.oid import NameOID
from counter.domain import BillingError
from counter.private_update import ReleaseClient, verified_release


class UpdateSafety(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory(prefix='counter-private-update-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.key = ed25519.Ed25519PrivateKey.generate()
        self.now = datetime.now(timezone.utc)
        self.artifact = b'isolated synthetic package bytes'
        self.release = dict(schema=1, product='counter-mobile-private', channel='private-pilot',
            version='0.5.0-dev', minimumVersion='0.4.0-dev', protocolMin=2, protocolMax=2,
            build='1'*40, id=str(uuid4()), published=self.now.isoformat(),
            expires=(self.now + timedelta(days=1)).isoformat(), notes='Synthetic verification fixture',
            packages={'windows': dict(file='fixture.exe',bytes=len(self.artifact),sha256=sha256(self.artifact).hexdigest(),
                                      schemaMin=3,schemaMax=3,minimumOs=10240)})
        self.token = uuid4().hex

    def signed(self, release=None):
        data = json.dumps(release or self.release, separators=(',', ':')).encode()
        return json.dumps(dict(manifest=b64encode(data).decode(),signature=b64encode(self.key.sign(data)).decode())).encode()

    def verify(self, raw):
        return verified_release(raw, self.key.public_key(), 'windows', 3, 26100, current='0.4.0-dev')

    def test_candidate_and_stable_version_order(self):
        from counter.private_update import version
        self.assertLess(version('0.6.3-dev'), version('1.0.0-rc5'))
        self.assertLess(version('1.0.0-rc5'), version('1.0.0-rc6'))
        self.assertLess(version('1.0.0-rc8'), version('1.0.0'))
        self.assertLess(version('1.0.0'), version('1.0.1-dev'))
        with self.assertRaises(BillingError):
            version('1.0.0-unknown')

    def test_public_github_asset_discovery_requires_stable_exact_identity(self):
        from counter.public_update import parse_latest, RELEASES
        def asset(name, size=100):
            return dict(name=name, size=size, digest='sha256:'+'a'*64,
                        browser_download_url=RELEASES+'/download/v1.0.0/'+name)
        release=dict(tag_name='v1.0.0', draft=False, prerelease=False, body='Fixture notes',
                     assets=[asset('COUNTER-037-Setup-1.0.0-x64.exe'), asset('COUNTER-037-1.0.0.apk'),
                             asset('COUNTER-037-release.json')])
        self.assertEqual(parse_latest(json.dumps(release).encode(),'windows')['version'],'1.0.0')
        self.assertEqual(parse_latest(json.dumps(release).encode(),'android')['package']['file'],'COUNTER-037-1.0.0.apk')
        for bad in (
            dict(release, prerelease=True),
            dict(release, tag_name='v1.0.0-rc9'),
            dict(release, assets=[dict(release['assets'][0], browser_download_url='https://example.invalid/file')]),
            dict(release, assets=[dict(release['assets'][0], digest=None)]),
            dict(release, assets=[release['assets'][0],release['assets'][0]]),
        ):
            with self.assertRaises(BillingError):
                parse_latest(json.dumps(bad).encode(),'windows')

    def test_signed_scope_and_downgrade(self):
        self.assertEqual(self.verify(self.signed()), self.release)
        for attrs in [{'channel':'production'}, {'product':'counter-037'}, {'version':'0.3.0-dev'},
                      {'protocolMin':99}, {'schema':2}, {'build':'unverified'},
                      {'expires':self.now.isoformat()}, {'minimumVersion':'0.6.0-dev'}]:
            with self.subTest(attrs=attrs), self.assertRaises(BillingError):
                self.verify(self.signed({**self.release,**attrs}))
        envelope = json.loads(self.signed())
        envelope['signature'] = b64encode(b'\0'*64).decode()
        with self.assertRaisesRegex(BillingError, 'signature'):
            self.verify(json.dumps(envelope).encode())
        engine = {**self.release, 'packages': {'windows': {**self.release['packages']['windows'], 'file':'../../file.exe'}}}
        with self.assertRaises(BillingError):
            self.verify(self.signed(engine))

    def start_service(self):
        fixture = self
        class Endpoint(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass
            def do_GET(self):
                if self.headers.get('Authorization') != 'Bearer ' + fixture.token:
                    self.send_error(403)
                    return
                if fixture.mode == 'redirect':
                    self.send_response(302)
                    self.send_header('Location','https://example.invalid/redirect')
                    self.end_headers()
                    return
                if self.path == '/pilot/releases/latest':
                    result = fixture.signed()
                else:
                    result = fixture.artifact
                    if fixture.mode == 'corrupt':
                        result = b'x' + result[1:]
                    if fixture.mode == 'truncated':
                        result = result[:-1]
                self.send_response(200)
                self.send_header('Content-Length',str(len(result)))
                self.end_headers()
                self.wfile.write(result)
        private = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Local isolated update fixture')])
        cert = (x509.CertificateBuilder().issuer_name(name).subject_name(name).public_key(private.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(self.now-timedelta(minutes=5))
                .not_valid_after(self.now+timedelta(hours=2))
                .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address('127.0.0.1'))]),False)
                .sign(private, hashes.SHA256()))
        crt, key = self.root/'fixture.crt', self.root/'fixture.pem'
        crt.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        key.write_bytes(private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                              serialization.NoEncryption()))
        server = ThreadingHTTPServer(('127.0.0.1',0), Endpoint)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(crt,key)
        server.socket = tls.wrap_socket(server.socket, server_side=True)
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.mode = 'normal'
        context = ssl.create_default_context(cafile=crt)
        return ReleaseClient(f'https://127.0.0.1:{server.server_port}', self.key.public_key(), context=context)

    def test_authenticated_https_download_and_retry(self):
        client = self.start_service()
        self.assertEqual(client.check(self.token,'windows',3,26100,current='0.4.0-dev'),self.release)
        with self.assertRaisesRegex(BillingError,'access'):
            client.check(uuid4().hex,'windows',3,26100,current='0.4.0-dev')
        folder=self.root/'stage'
        for mode in ('truncated','corrupt','redirect'):
            self.mode=mode
            with self.subTest(mode=mode), self.assertRaises(BillingError):
                client.download(self.release,'windows',self.token,folder)
            self.assertEqual(list(folder.iterdir()),[])
        self.mode='normal'
        with mock.patch('counter.private_update.shutil.disk_usage', return_value=mock.Mock(free=1)):
            with self.assertRaisesRegex(BillingError,'space'):
                client.download(self.release,'windows',self.token,folder)
        progress=[]
        path=client.download(self.release,'windows',self.token,folder,progress.append)
        self.assertEqual(path.read_bytes(),self.artifact)
        self.assertEqual(progress[-1],len(self.artifact))

    def test_android_manifest_metadata_is_version_and_signer_bound(self):
        from counter.private_update import APK_ID, APK_SIGNER
        apk=dict(file='fixture.apk',bytes=len(self.artifact),sha256=sha256(self.artifact).hexdigest(),
                 applicationId=APK_ID,signerSha256=APK_SIGNER,versionCode=8,schemaMin=3,schemaMax=3,minimumOs=34)
        self.release['packages']['android']=apk
        args=(self.key.public_key(),'android',3,36)
        self.assertEqual(verified_release(self.signed(),*args,current='0.4.0-dev',version_code=7),self.release)
        for field,value in [('applicationId','example.invalid'),('signerSha256','0'*64),('versionCode',7),('minimumOs',99)]:
            with self.subTest(field=field), self.assertRaises(BillingError):
                release={**self.release,'packages':{'android':{**apk,field:value}}}
                verified_release(self.signed(release),*args,current='0.4.0-dev',version_code=7)
