"""Resolve the selected mark without packaging the personalized development asset."""

from pathlib import Path
import sys


def edition_name():
    if getattr(sys, 'frozen', False):
        path = Path(sys._MEIPASS) / 'edition-name.txt'
        if path.is_file():
            return path.read_text(encoding='utf-8').strip()
    return ''


def mark_path():
    web = Path(__file__).resolve().parents[1] / 'web'
    private_mark = web / 'ganesha.svg'
    return private_mark if private_mark.is_file() and (not getattr(sys, 'frozen', False) or edition_name()) else web / 'counter-mark.svg'
