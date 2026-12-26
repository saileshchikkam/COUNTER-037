"""Resolve edition identity and branding artwork without leaking private assets."""

from pathlib import Path
import sys

from .edition import edition_config, edition_id, is_private, product_name


def edition_name():
    if is_private():
        return product_name()
    if getattr(sys, 'frozen', False):
        path = Path(sys._MEIPASS) / 'edition-name.txt'
        if path.is_file():
            return path.read_text(encoding='utf-8').strip()
    return ''


def mark_path():
    web = Path(__file__).resolve().parents[1] / 'web'
    if is_private():
        if getattr(sys, 'frozen', False):
            frozen_mark = Path(sys._MEIPASS) / 'web' / 'ganesha.svg'
            if frozen_mark.is_file():
                return frozen_mark
        private_mark = web / 'ganesha.svg'
        if private_mark.is_file():
            return private_mark
    return web / 'counter-mark.svg'


def mark_style():
    return 'monochrome' if mark_path().name == 'ganesha.svg' or is_private() else edition_config().get('markStyle', 'receipt')
