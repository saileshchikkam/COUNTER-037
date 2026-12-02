from pathlib import Path

from PySide6.QtGui import QColor, QPalette

from .fonts import load_fonts


LIGHT = dict(bg='#F6F8FC', surface='#FFFFFF', text='#192333', subtle='#4B5B70', line='#D8E1EC',
             field='#FFFFFF', accent='#142C4C', on_accent='#FFFFFF', tonal='#DFEAF8', preview='#E7EDF5',
             focus='#326BA8', error='#A22125', bar='#142C4C', bar_muted='#C3D4EB', bar_line='#506784',
             bar_hover='#304968', bar_accent='#E0EBFC', bar_on_accent='#142C4C', bar_accent_hover='#C4DAFA')
DARK = dict(bg='#151F2C', surface='#1C2939', text='#F1F5FC', subtle='#BDCBDE', line='#526279',
            field='#202F43', accent='#C0D9FC', on_accent='#112946', tonal='#304862', preview='#263549',
            focus='#9FC7FA', error='#FFB4AB', bar='#0E1B2D', bar_muted='#B9CAE2', bar_line='#566B88',
            bar_hover='#304968', bar_accent='#E0EBFC', bar_on_accent='#142C4C', bar_accent_hover='#C4DAFA')


def theme_colors(dark, seed=None):
    colors = (DARK if dark else LIGHT).copy()
    source = QColor(seed or '')
    if source.isValid():
        hue, saturation, _, _ = source.getHslF()
        for role in ('accent', 'on_accent', 'tonal', 'focus', 'bar', 'bar_muted', 'bar_line', 'bar_hover',
                     'bar_accent', 'bar_on_accent', 'bar_accent_hover'):
            _, original_saturation, lightness, _ = QColor(colors[role]).getHslF()
            colors[role] = QColor.fromHslF(max(0.0, hue), min(saturation, original_saturation), lightness).name()
    return colors


def apply_theme(app, dark, seed=None):
    t = theme_colors(dark, seed)
    family = app.property('studioFont')
    if not family:
        family = load_fonts(app)
        app.setProperty('studioFont', family)
    arrow = Path(__file__).with_name('assets') / ('arrow-dark.svg' if dark else 'arrow-light.svg')
    palette = QPalette()
    for role, token in {'Window': 'bg', 'Base': 'field', 'AlternateBase': 'bg', 'WindowText': 'text',
                        'Text': 'text', 'Button': 'surface', 'ButtonText': 'text', 'Highlight': 'accent',
                        'HighlightedText': 'on_accent', 'PlaceholderText': 'subtle'}.items():
        palette.setColor(getattr(QPalette.ColorRole, role), QColor(t[token]))
    app.setPalette(palette)
    app.setStyleSheet('''
        QWidget {{ font-family: "{family}"; font-size: 15px; color: {text}; }}
        QMainWindow, QDialog, QWidget#editor {{ background: {bg}; }}
        QLabel[role="muted"] {{ color: {subtle}; }}
        QLabel[role="error"] {{ color: {error}; }}
        QLabel[role="title"] {{ font-size: 31px; font-weight: 700; }}
        QLabel[role="section"] {{ font-size: 21px; font-weight: 650; }}
        QLabel[role="field"] {{ font-size: 14px; font-weight: 600; }}
        QLabel[role="brand"] {{ font-size: 17px; font-weight: 750; letter-spacing: 1px; }}
        QLabel[role="docTitle"] {{ font-size: 17px; font-weight: 650; }}
        QLabel#brandMark {{ background: {accent}; color: {on_accent}; border-radius: 10px; font-size: 20px; font-weight: 750; }}
        QFrame#topbar, QFrame#previewbar {{ background: {surface}; border-bottom: 1px solid {line}; }}
        QFrame#preview {{ background: {preview}; }}
        QFrame#rule {{ background: {line}; max-height: 1px; min-height: 1px; }}
        QFrame#productEntry {{ background: {surface}; border: 1px solid {line}; border-radius: 13px; }}
        QPushButton {{ padding: 0 13px; min-height: 36px; background: {surface}; border: 1px solid {line};
                       border-radius: 8px; font-weight: 600; }}
        QPushButton:hover {{ background: {tonal}; }}
        QPushButton:focus, QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QDateEdit:focus,
        QTableWidget:focus, QListWidget:focus {{ border: 2px solid {focus}; }}
        QPushButton:disabled {{ color: {subtle}; background: {bg}; }}
        QPushButton[kind="primary"] {{ color: {on_accent}; background: {accent}; border: 1px solid {accent}; min-height: 45px; }}
        QPushButton[kind="primary"]:hover {{ border: 2px solid {focus}; }}
        QPushButton[kind="primary"]:disabled {{ color: {subtle}; background: {tonal}; border-color: {line}; }}
        QPushButton[kind="plain"] {{ border: 1px solid transparent; background: transparent; }}
        QPushButton[kind="plain"]:hover {{ background: {tonal}; }}
        QPushButton[kind="plain"]:focus {{ border-color: {focus}; }}
        QLineEdit, QPlainTextEdit, QComboBox, QDateEdit {{ background: {field}; border: 1px solid {line};
            border-radius: 7px; padding: 6px 10px; min-height: 31px; font-size: 16px; }}
        QLineEdit, QPlainTextEdit {{ placeholder-text-color: {subtle}; }}
        QLineEdit[readOnly="true"] {{ background: {bg}; color: {subtle}; }}
        QComboBox, QDateEdit {{ padding-right: 27px; }}
        QComboBox::drop-down, QDateEdit::drop-down {{ width: 24px; border: none; }}
        QComboBox::down-arrow, QDateEdit::down-arrow {{ image: url("{arrow}"); width: 13px; height: 13px; }}
        QComboBox QAbstractItemView {{ background: {surface}; selection-background-color: {accent}; color: {text}; }}
        QScrollArea {{ background: transparent; border: none; }}
        QScrollBar:vertical {{ background: transparent; width: 11px; margin: 0; }}
        QScrollBar::handle:vertical {{ background: {line}; border-radius: 4px; min-height: 32px; margin: 1px; }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
        QSplitter::handle {{ background: {line}; }}
        QSplitter::handle:hover {{ background: {focus}; }}
        QTableWidget, QListWidget {{ background: {surface}; border: 1px solid {line}; border-radius: 8px; gridline-color: {line}; }}
        QHeaderView::section {{ background: {tonal}; border: none; padding: 6px; font-weight: 650; }}
        QFrame#billing {{ background: {bar}; border: 0; }}
        QFrame#billing QLabel {{ color: white; }}
        QFrame#billing QLabel[role="muted"] {{ color: {bar_muted}; font-size: 13px; }}
        QFrame#billing QLabel[role="error"] {{ color: #FFB4AB; }}
        QLabel#total {{ font-size: 36px; font-weight: 750; }}
        QLabel[role="money"] {{ font-size: 18px; font-weight: 650; }}
        QFrame#billing QPushButton {{ background: transparent; border: 1px solid {bar_line}; color: white; min-height: 44px; }}
        QFrame#billing QPushButton:hover {{ background: {bar_hover}; }}
        QFrame#billing QPushButton:focus {{ border: 2px solid {bar_accent_hover}; }}
        QFrame#billing QPushButton[kind="primary"] {{ background: {bar_accent}; color: {bar_on_accent}; border-color: {bar_accent}; }}
        QFrame#billing QPushButton[kind="primary"]:hover {{ background: {bar_accent_hover}; }}
        QFrame#billing QPushButton:disabled {{ background: transparent; color: {bar_muted}; border-color: {bar_line}; }}
        QToolTip {{ color: {text}; background: {surface}; border: 1px solid {line}; padding: 4px; }}
    '''.format(**t, family=family, arrow=arrow.as_posix()))
