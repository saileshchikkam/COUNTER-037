"""Resolve the selected mark without packaging the personalized development asset."""

from pathlib import Path
import sys


def mark_path():
    web = Path(__file__).resolve().parents[1] / 'web'
    private_mark = web / 'ganesha.svg'
    return private_mark if not getattr(sys, 'frozen', False) and private_mark.is_file() else web / 'counter-mark.svg'
