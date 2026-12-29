"""Private pilot release verification and bounded, authenticated transport."""
from base64 import b64decode
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from threading import Lock, Thread
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPSHandler, HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import UUID
import json
import os
import re
import shutil
import ssl
import tempfile

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.serialization import load_der_public_key
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .domain import BillingError, require
from .edition import app_version, edition_config

VERSION = app_version()
PRODUCT = 'counter-mobile-private'
CHANNEL = 'private-pilot'
PROTOCOL = 2
MAX_MANIFEST = 64 * 1024
MAX_PACKAGE = 512 * 1024 * 1024
MIN_SPACE = 128 * 1024 * 1024
APK_ID = 'com.counter.mobile.pilot'
APK_SIGNER = '228a3e7e2d6c391024d2b770472fa94b3d6385f7d9a60ccaef0406e5ffc2187a'


def version(value):
    match = re.fullmatch(r'(0|[1-9]\d{0,4})\.(0|[1-9]\d{0,4})\.(0|[1-9]\d{0,4})(?:-(dev|rc([1-9]\d{0,4})))?', value or '')
    require(match is not None, 'The release version is unsupported.')
    major, minor, patch, suffix, candidate = match.groups()
    return int(major), int(minor), int(patch), 100_000 if suffix is None else int(candidate or 0)


def read_json(raw):
    def fields(pairs):
        result = dict(pairs)
        require(len(result) == len(pairs), 'The update contains duplicate metadata.')
        return result
    return json.loads(raw, object_pairs_hook=fields)


def verified_release(raw, key, platform, schema, os_version, *, current=VERSION, version_code=8, clock=None,
                     product=PRODUCT, channel=CHANNEL, apk_id=APK_ID, apk_signer=APK_SIGNER):
    try:
        require(len(raw) <= MAX_MANIFEST, 'The release information is too large.')
        envelope = read_json(raw)
        require(set(envelope) == {'manifest', 'signature'}, 'The update signature envelope is unsupported.')
        body = b64decode(envelope['manifest'], validate=True)
        key.verify(b64decode(envelope['signature'], validate=True), body)
        release = read_json(body)
        require(release['schema'] == 1 and release['product'] == product and release['channel'] == channel,
                'This update is for a different application or release channel.')
        require(str(UUID(release['id'])) == release['id'] and re.fullmatch(r'[0-9a-f]{40}', release['build']),
                'The release identity is invalid.')
        now = clock or datetime.now(timezone.utc)
        since = datetime.fromisoformat(release['published'])
        until = datetime.fromisoformat(release['expires'])
        require(since.tzinfo and until.tzinfo and since <= now + timedelta(minutes=5)
                and now < until <= since + timedelta(days=31), 'This update information has expired or is not yet valid.')
        require(version(release['minimumVersion']) <= version(current) <= version(release['version']),
                'This release cannot update the installed pilot version.')
        require(release['protocolMin'] <= PROTOCOL <= release['protocolMax'], 'Update both devices using a compatible release.')
        package = release['packages'][platform]
        suffix = 'exe' if platform == 'windows' else 'apk'
        require(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,100}\.' + suffix, package['file']),
                'The download reference is invalid.')
        require(type(package['bytes']) is int and 0 < package['bytes'] <= MAX_PACKAGE
                and re.fullmatch(r'[a-f0-9]{64}', package['sha256']), 'The package integrity metadata is invalid.')
        require(package['schemaMin'] <= schema <= package['schemaMax'] and
                type(package['minimumOs']) is int and 0 < package['minimumOs'] <= os_version,
                'This update cannot safely migrate the application on this device.')
        require(isinstance(release['notes'], str) and len(release['notes']) <= 4096, 'Release notes exceed the size limit.')
        if platform == 'android':
            allowed_signer = isinstance(apk_signer, str) and package.get('signerSha256') == apk_signer
            require(package['applicationId'] == apk_id and allowed_signer
                    and type(package['versionCode']) is int and package['versionCode'] >= version_code
                    and (release['version'] == current or package['versionCode'] > version_code),
                    'The Android package identity or version is incompatible.')
        elif package.get('publisherSha256') is not None:
            require(re.fullmatch(r'[a-f0-9]{64}', package['publisherSha256']), 'The publisher identity is invalid.')
        return release
    except InvalidSignature as error:
        raise BillingError('The update signature could not be verified.') from error
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError) as error:
        raise BillingError('The release information could not be verified.') from error


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, url):
        return None


class ReleaseClient:
    def __init__(self, origin, key, *, context=None, product=PRODUCT, channel=CHANNEL, apk_id=APK_ID, apk_signer=APK_SIGNER):
        url = urlsplit(origin)
        require(url.scheme == 'https' and url.hostname and not url.username and not url.password
                and not url.query and not url.fragment and url.path in ('', '/'),
                'The private update service must use a configured HTTPS origin.')
        require(isinstance(key, Ed25519PublicKey), 'The private release verification key is invalid.')
        self.key = key
        self.origin = origin.rstrip('/')
        self.product = product
        self.channel = channel
        self.apk_id = apk_id
        self.apk_signer = apk_signer
        self.opener = build_opener(ProxyHandler({}), NoRedirects(),
                                   HTTPSHandler(context=context or ssl.create_default_context()))

    @classmethod
    def configured(cls, path, **options):
        require(path.is_file() and path.stat().st_size <= 4096, 'Private updates haven’t been configured on this device.')
        config = read_json(path.read_bytes())
        return cls(config['origin'], load_der_public_key(b64decode(config['publicKey'], validate=True)), **options)

    def open(self, relative, access, accept):
        require(isinstance(access, str) and re.fullmatch(r'[A-Za-z0-9._~+/-]{16,2048}={0,2}', access),
                'An authorized update session is required.')
        request = Request(self.origin + relative, headers={
            'Authorization': 'Bearer ' + access, 'Accept': accept, 'Accept-Encoding': 'identity'})
        try:
            return self.opener.open(request, timeout=8)
        except HTTPError as error:
            error.close()
            if error.code in (401, 403):
                raise BillingError('Update access has expired. Start a new authorized session.') from error
            raise BillingError('The private update service is unavailable.') from error

    def check(self, access, platform, schema, os_version, **options):
        options.setdefault('product', self.product)
        options.setdefault('channel', self.channel)
        options.setdefault('apk_id', self.apk_id)
        options.setdefault('apk_signer', self.apk_signer)
        with self.open('/pilot/releases/latest', access, 'application/json') as response:
            return verified_release(response.read(MAX_MANIFEST + 1), self.key, platform, schema, os_version, **options)

    def download(self, release, platform, access, folder, progress=lambda _size: None):
        package = release['packages'][platform]
        folder = Path(folder).resolve()
        folder.mkdir(parents=True, exist_ok=True)
        require(shutil.disk_usage(folder).free >= package['bytes'] + MIN_SPACE, 'Free some space before downloading the update.')
        digest, received = sha256(), 0
        with tempfile.TemporaryDirectory(prefix='.download-', dir=folder) as scratch:
            partial = Path(scratch) / package['file']
            with self.open('/pilot/releases/' + release['id'] + '/' + package['file'], access,
                           'application/octet-stream') as incoming, partial.open('xb') as output:
                while block := incoming.read(256 * 1024):
                    received += len(block)
                    require(received <= package['bytes'], 'The download size did not match the verified release.')
                    digest.update(block)
                    output.write(block)
                    progress(received)
                require(received == package['bytes'] and digest.hexdigest() == package['sha256'],
                        'The downloaded update could not be verified.')
                output.flush()
                os.fsync(output.fileno())
            target = folder / (release['id'] + '-' + package['file'])
            os.replace(partial, target)
        return target


class UpdateTask:
    """Run optional network activity separately from the single billing worker."""
    def __init__(self, config, staging, schema, os_version, *, edition=None, allow_install=True):
        cfg = edition or edition_config()
        win = cfg['windows']
        and_cfg = cfg['android']
        self.config, self.staging, self.schema, self.os_version = config, staging, schema, os_version
        self.edition_id = cfg['editionId']
        self.allow_install = allow_install
        self.product = win.get('updateProduct', PRODUCT)
        self.channel = win.get('updateChannel', CHANNEL)
        self.apk_id = and_cfg.get('applicationId', APK_ID)
        self.apk_signer = APK_SIGNER if self.edition_id == 'private' else and_cfg.get('signerSha256')
        self.lock = Lock()
        self.state = {'state': 'idle', 'version': VERSION, 'configured': self.edition_id == 'public' or config.is_file(),
                      'edition': self.edition_id, 'channel': self.channel, 'product': self.product}
        self.release = None
        self.package = None
        self.session_access = None
        self.session_until = 0.0
        self.next_check = 0.0

    def status(self):
        with self.lock:
            return dict(self.state)

    def submit(self, action, access):
        require(action in ('check', 'download'), 'Unsupported update action.')
        require(self.edition_id == 'public' or self.config.is_file(), 'The update service is not configured.')
        with self.lock:
            require(self.state['state'] not in ('checking', 'downloading'), 'An update operation is already running.')
            self.session_access = access
            self.session_until = monotonic() + 1800
            self.next_check = monotonic() + 900
            self.state.update(state='checking' if action == 'check' else 'downloading', progress=0, message='')
        Thread(target=self.run, args=(action, access), daemon=True).start()
        return self.status()

    def tick(self):
        # Only poll during an explicitly authorized, short-lived in-memory session.
        # Never download automatically or interrupt a verified pending installer.
        with self.lock:
            now = monotonic()
            if not self.session_access or now >= self.session_until:
                self.session_access = None
                return
            if now < self.next_check or self.state['state'] not in ('current', 'error'):
                return
            access = self.session_access
            self.next_check = now + 900
            self.state.update(state='checking', progress=0, message='')
        Thread(target=self.run, args=('check', access), daemon=True).start()

    def run(self, action, access):
        try:
            if self.edition_id == 'public':
                from .public_update import PublicReleaseClient
                client = PublicReleaseClient(self.config, product=self.product, channel=self.channel)
                discovered = client.discover('windows')
                if discovered is None or version(discovered['version']) <= version(VERSION):
                    with self.lock:
                        self.release = self.package = None
                        self.state.update(state='current', latest=None, bytes=0, notes='No newer stable public release is available.',
                                          checked=datetime.now(timezone.utc).isoformat(), signedPublisher=False)
                    return
                if not self.allow_install or not self.config.is_file() or not discovered['manifest']:
                    with self.lock:
                        self.release = self.package = None
                        self.state.update(state='manual', latest=discovered['version'], bytes=discovered['package']['size'],
                                          notes=discovered['notes'], checked=datetime.now(timezone.utc).isoformat(), signedPublisher=False,
                                          message='Trusted update verification is not configured. Review the official release page.')
                    return
                latest = client.check_verified(discovered, self.schema, self.os_version)
            else:
                client = ReleaseClient.configured(self.config, product=self.product, channel=self.channel, apk_id=self.apk_id, apk_signer=self.apk_signer)
                latest = client.check(access, 'windows', self.schema, self.os_version)
            package = latest['packages']['windows']
            with self.lock:
                selected = self.release
                self.release = latest
                self.package = None
                self.state.update(latest=latest['version'], bytes=package['bytes'], notes=latest['notes'],
                                  checked=datetime.now(timezone.utc).isoformat(), signedPublisher=bool(package.get('publisherSha256')))
            if self.edition_id == 'public' and not package.get('publisherSha256'):
                with self.lock:
                    self.state.update(state='manual', message='This Windows release has no verified publisher. Review the official release page.')
                return
            if latest['version'] == VERSION:
                with self.lock:
                    self.state['state'] = 'current'
                return
            if action == 'check' or selected != latest:
                with self.lock:
                    self.state['state'] = 'available'
                return
            def progress(received):
                with self.lock:
                    self.state['progress'] = received
            path = client.download(latest, 'windows', access, self.staging, progress)
            with self.lock:
                self.package = path
                self.state['state'] = 'ready'
        except (BillingError, OSError, ValueError, KeyError, TypeError) as error:
            with self.lock:
                self.state.update(state='error', message=str(error) if isinstance(error, BillingError)
                                  else 'Could not check or download the update. Try again online.')



def windows_publisher(path, expected):
    """Check Authenticode through the OS. A signed manifest may authorize an unsigned pilot."""
    import subprocess
    import sys
    require(sys.platform == "win32", "Windows Setup can only open on Windows.")
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    command = ("$s=Get-AuthenticodeSignature -LiteralPath $env:COUNTER_SETUP_CANDIDATE; "
               "$s.Status.ToString(); if ($s.SignerCertificate) { "
               "$h=[Security.Cryptography.SHA256]::Create(); "
               "[BitConverter]::ToString($h.ComputeHash($s.SignerCertificate.RawData)).Replace('-','').ToLowerInvariant() }")
    result = subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command", command],
                            env={**os.environ, "COUNTER_SETUP_CANDIDATE": str(path)}, capture_output=True,
                            text=True, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
    lines = result.stdout.splitlines()
    require(result.returncode == 0 and (lines == ["NotSigned"] if expected is None else
            lines == ["Valid", expected]), "Windows could not verify the expected installer publisher.")


def prepare_windows(billing):
    from .storage import file_hash
    task = billing.private_updates
    with task.lock:
        release, path = task.release, task.package
        require(task.state["state"] == "ready" and release is not None and path is not None,
                "Download and verify the private update first.")
    package = release["packages"]["windows"]
    now = datetime.now(timezone.utc)
    require(now < datetime.fromisoformat(release["expires"]) and
            now - datetime.fromisoformat(task.status()["checked"]) < timedelta(minutes=10),
            "Check for updates again before installing.")
    require(path.resolve() == path and path.parent == task.staging.resolve() and
            path.stat().st_size == package["bytes"] and file_hash(path) == package["sha256"],
            "The verified installer has changed. Download it again.")
    require(shutil.disk_usage(path.parent).free >= MIN_SPACE, "Free space before preparing the update.")
    require(task.edition_id != 'public' or package.get("publisherSha256"), 'A public update requires a verified Windows publisher.')
    windows_publisher(path, package.get("publisherSha256"))
    billing.linked_vault.create("pre-update")
    return {"path": str(path), "sha256": package["sha256"], "version": release["version"]}
