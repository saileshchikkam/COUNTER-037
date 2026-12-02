import os
from pathlib import Path

from PySide6.QtGui import QFont, QFontDatabase


PAPER_FAMILY = 'DejaVu Sans'


def load_fonts(app):
    assets = Path(__file__).with_name('assets')
    for face in ('DejaVuSans.ttf', 'DejaVuSans-Bold.ttf'):
        QFontDatabase.addApplicationFont(str(assets / face))
    windows = os.environ.get('WINDIR')
    primary = PAPER_FAMILY
    if windows:
        base = Path(windows) / 'Fonts'
        for face in ('arial.ttf', 'arialbd.ttf'):
            QFontDatabase.addApplicationFont(str(base / face))
        for face in ('segoeui.ttf', 'segoeuib.ttf', 'seguisb.ttf'):
            if QFontDatabase.addApplicationFont(str(base / face)) >= 0:
                primary = 'Segoe UI'
    app.setFont(QFont(primary))
    return primary
