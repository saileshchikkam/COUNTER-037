"""Public GitHub stable release discovery and signed update asset transport."""
from base64 import b64decode
from pathlib import Path
import re
import ssl
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPSHandler, HTTPRedirectHandler, ProxyHandler, Request, build_opener

from cryptography.hazmat.primitives.serialization import load_der_public_key
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .domain import BillingError, require
from .private_update import ReleaseClient, MAX_MANIFEST, MAX_PACKAGE, read_json, verified_release

REPOSITORY = 'saileshchikkam/COUNTER-037'
API = 'https://api.github.com/repos/' + REPOSITORY + '/releases/latest'
RELEASES = 'https://github.com/' + REPOSITORY + '/releases'
ENVELOPE = 'COUNTER-037-release.json'
HOSTS = {'api.github.com', 'github.com', 'release-assets.githubusercontent.com', 'objects.githubusercontent.com'}

def allowed(url):
    parsed = urlsplit(url)
    return parsed.scheme == 'https' and parsed.hostname in HOSTS and parsed.port in (None, 443) and not parsed.username and not parsed.password and not parsed.fragment

class GitHubRedirects(HTTPRedirectHandler):
    max_redirections = 3

    def redirect_request(self, request, fp, code, message, headers, url):
        require(allowed(url), 'The public release redirected outside GitHub.')
        return super().redirect_request(request, fp, code, message, headers, url)

def parse_latest(raw, platform):
    release = read_json(raw)
    tag = release.get('tag_name', '')
    require(release.get('draft') is False and release.get('prerelease') is False
            and re.fullmatch(r'v(?:0|[1-9]\d{0,4})\.(?:0|[1-9]\d{0,4})\.(?:0|[1-9]\d{0,4})', tag),
            'No compatible stable public release was returned.')
    require(platform in ('windows', 'android'), 'Unknown update platform.')
    target = tag[1:]
    name = f'COUNTER-037-Setup-{target}-x64.exe' if platform == 'windows' else f'COUNTER-037-{target}.apk'
    assets = release.get('assets', [])
    require(isinstance(assets, list) and len(assets) <= 40, 'The public release asset list is invalid.')

    def asset(exact, maximum, optional=False):
        selected = [item for item in assets if item.get('name') == exact]
        if not selected and optional:
            return None
        require(len(selected) == 1, 'The public release asset is missing or ambiguous.')
        item = selected[0]
        expected = RELEASES + '/download/' + tag + '/' + exact
        require(item.get('browser_download_url') == expected
                and type(item.get('size')) is int and 0 < item['size'] <= maximum
                and re.fullmatch(r'sha256:[a-f0-9]{64}', item.get('digest') or ''),
                'The public release asset failed identity or integrity checks.')
        return {'file': exact, 'size': item['size'], 'sha256': item['digest'][7:], 'url': expected}

    notes = release.get('body') or ''
    require(isinstance(notes, str), 'Invalid public release notes.')
    return {'version': target, 'notes': notes[:4096], 'package': asset(name, MAX_PACKAGE),
            'manifest': asset(ENVELOPE, MAX_MANIFEST, optional=True)}

class PublicReleaseClient:
    def __init__(self, config, *, product, channel):
        self.config, self.product, self.channel = Path(config), product, channel
        require(channel == 'public', 'Public updates require the public edition.')
        self.opener = build_opener(ProxyHandler({}), GitHubRedirects(), HTTPSHandler(context=ssl.create_default_context()))
        self.discovered = None
        self.release = None

    def fetch(self, url, accept):
        require(allowed(url), 'Unexpected public release URL.')
        return self.opener.open(Request(url, headers={'User-Agent': 'COUNTER-037', 'Accept': accept,
                                                       'Accept-Encoding': 'identity'}), timeout=12)

    def discover(self, platform):
        try:
            with self.fetch(API, 'application/vnd.github+json') as response:
                raw = response.read(512 * 1024 + 1)
        except HTTPError as error:
            error.close()
            if error.code == 404:
                return None
            raise BillingError('The public release service is unavailable.') from error
        require(len(raw) <= 512 * 1024, 'Public release details exceed the size limit.')
        self.discovered = parse_latest(raw, platform)
        return self.discovered

    def check_verified(self, discovered, schema, os_version, **options):
        require(discovered == self.discovered and discovered['manifest'], 'Check the stable public release first.')
        require(self.config.is_file() and self.config.stat().st_size <= 4096, 'The trusted public release key is unavailable.')
        key = load_der_public_key(b64decode(read_json(self.config.read_bytes())['publicKey'], validate=True))
        require(isinstance(key, Ed25519PublicKey), 'The trusted public release key is invalid.')
        from hashlib import sha256
        manifest = discovered['manifest']
        with self.fetch(manifest['url'], 'application/octet-stream') as response:
            raw = response.read(MAX_MANIFEST + 1)
        require(len(raw) == manifest['size'] and sha256(raw).hexdigest() == manifest['sha256'],
                'The release metadata does not match GitHub.')
        release = verified_release(raw, key, 'windows', schema, os_version, product=self.product, channel=self.channel, **options)
        package = release['packages']['windows']
        asset = discovered['package']
        require(release['version'] == discovered['version'] and package['file'] == asset['file']
                and package['bytes'] == asset['size'] and package['sha256'] == asset['sha256'],
                'The signed release does not match the published Windows asset.')
        self.release = release
        return release

    def open(self, relative, access, accept):
        require(self.release and self.discovered, 'Check the signed public release first.')
        package = self.discovered['package']
        require(relative == '/pilot/releases/' + self.release['id'] + '/' + package['file'], 'Unexpected public package request.')
        return self.fetch(package['url'], accept)

    def download(self, release, platform, access, folder, progress):
        require(platform == 'windows' and release == self.release and release['packages']['windows'].get('publisherSha256'),
                'A public Windows update requires trusted publisher verification.')
        return ReleaseClient.download(self, release, platform, access, folder, progress)
