"""Centralized edition configuration loader shared across Windows packages and tests."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
PUBLIC_MANIFEST = ROOT / 'editions' / 'public.json'
PRIVATE_TEMPLATE = ROOT / 'editions' / 'private.template.json'
LOCAL_PRIVATE_MANIFEST = Path(
    os.environ.get('COUNTER_PRIVATE_MANIFEST', 'D:/COUNTER-037/Toolchains/Private/edition-private.json')
)


def _read_manifest(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def resolve_manifest(target=None):
    if getattr(sys, 'frozen', False):
        meipass = Path(sys._MEIPASS)
        frozen_json = meipass / 'edition.json'
        if frozen_json.is_file():
            return _read_manifest(frozen_json)
        legacy_name = meipass / 'edition-name.txt'
        if legacy_name.is_file() and legacy_name.read_text(encoding='utf-8').strip():
            manifest = _read_manifest(PRIVATE_TEMPLATE) if PRIVATE_TEMPLATE.is_file() else _read_manifest(meipass / 'edition-public.json')
            manifest['productName'] = legacy_name.read_text(encoding='utf-8').strip()
            manifest['windows']['appName'] = manifest['productName']
            return manifest
        raise RuntimeError('The installed edition manifest is missing.')
    override = os.environ.get('COUNTER_EDITION_MANIFEST', '').strip()
    if override and target is None:
        return _read_manifest(override)
    selected = (target or os.environ.get('COUNTER_EDITION', '')).strip().casefold()
    if selected == 'private':
        if LOCAL_PRIVATE_MANIFEST.is_file():
            return _read_manifest(LOCAL_PRIVATE_MANIFEST)
        return _read_manifest(PRIVATE_TEMPLATE)
    return _read_manifest(PUBLIC_MANIFEST)


def edition_config(target=None):
    return resolve_manifest(target)


@contextmanager
def temporary_edition(target, manifest=None):
    prev_ed = os.environ.get('COUNTER_EDITION')
    prev_man = os.environ.get('COUNTER_EDITION_MANIFEST')
    os.environ['COUNTER_EDITION'] = target
    if manifest is not None:
        os.environ['COUNTER_EDITION_MANIFEST'] = str(manifest)
    else:
        os.environ.pop('COUNTER_EDITION_MANIFEST', None)
    try:
        yield
    finally:
        if prev_ed is None:
            os.environ.pop('COUNTER_EDITION', None)
        else:
            os.environ['COUNTER_EDITION'] = prev_ed
        if prev_man is None:
            os.environ.pop('COUNTER_EDITION_MANIFEST', None)
        else:
            os.environ['COUNTER_EDITION_MANIFEST'] = prev_man


def edition_id():
    return edition_config()['editionId']


def is_private():
    return edition_id() == 'private'


def product_name():
    return edition_config()['productName']


def app_version():
    return edition_config()['version']


def windows_config():
    return edition_config()['windows']


def android_config():
    return edition_config()['android']


def is_valid_edition_id(value):
    return value in ('public', 'private')
