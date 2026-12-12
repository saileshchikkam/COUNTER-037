"""Emit a CycloneDX inventory for the Windows candidate and its build tools."""

from argparse import ArgumentParser
from importlib import metadata
import json
from pathlib import Path
import platform
import sqlite3
from urllib.parse import quote

from PySide6.QtCore import qVersion
from PySide6.QtWebEngineCore import qWebEngineChromiumSecurityPatchVersion, qWebEngineChromiumVersion


RUNTIME = ('PySide6', 'PySide6_Essentials', 'PySide6_Addons', 'PySide6_WebEngine', 'PySide6_Pdf', 'shiboken6', 'XlsxWriter')
BUILD = ('PyInstaller', 'pyinstaller-hooks-contrib', 'packaging', 'altgraph', 'pefile', 'pywin32-ctypes', 'setuptools')
ROOT = Path(__file__).resolve().parents[1]


def component(name, version, usage, package_url=None):
    return {'type': 'library', 'name': name, 'version': version, 'scope': 'required' if usage == 'runtime' else 'excluded',
            **({'purl': package_url} if package_url else {}),
            'properties': [{'name': 'counter:usage', 'value': usage}]}


def inventory(compiler, node, npm):
    packages = json.loads((ROOT / 'package-lock.json').read_text(encoding='utf-8'))['packages']
    items = []
    for path, locked in sorted(packages.items()):
        if not path or not (ROOT / path / 'package.json').is_file():
            continue
        actual = json.loads((ROOT / path / 'package.json').read_text(encoding='utf-8'))
        if actual['version'] != locked['version']:
            raise ValueError('An installed npm dependency does not match the release lockfile.')
        name, version = actual['name'], actual['version']
        items.append(component(name, version, 'build' if locked.get('dev') else 'runtime', f'pkg:npm/{quote(name, safe="/")}@{version}'))
    for packages, usage in ((RUNTIME, 'runtime'), (BUILD, 'build')):
        for package in packages:
            version = metadata.version(package)
            items.append(component(package, version, usage, f'pkg:pypi/{package.lower().replace("_", "-")}@{version}'))
    items.extend(component(*values) for values in (
        ('CPython', platform.python_version(), 'runtime'), ('SQLite', sqlite3.sqlite_version, 'runtime'),
        ('Qt WebEngine and Qt PDF', '6.140.0', 'runtime'),
        ('Qt', qVersion(), 'runtime'), ('Chromium base', qWebEngineChromiumVersion(), 'runtime'),
        ('Qt WebEngine Chromium security patch level', qWebEngineChromiumSecurityPatchVersion(), 'runtime'),
        ('Inno Setup', compiler, 'build'), ('Node.js', node, 'build'), ('npm', npm, 'build'),
    ))
    return {'bomFormat': 'CycloneDX', 'specVersion': '1.6', 'version': 1,
            'metadata': {'component': {'type': 'application', 'name': 'COUNTER-037', 'version': '1.0.0-rc4',
                                      'properties': [{'name': 'counter:windows-build', 'value': '5'}]}},
            'components': items}


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--compiler', required=True)
    parser.add_argument('--node', required=True)
    parser.add_argument('--npm', required=True)
    args = parser.parse_args()
    args.output.write_text(json.dumps(inventory(args.compiler, args.node, args.npm), indent=2) + '\n', encoding='utf-8')
