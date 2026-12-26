"""Clean open-source public A4 GST invoice renderer (v1.2-measured compatible)."""

from dataclasses import dataclass
from datetime import date
from math import ceil
import os
from pathlib import Path
import shutil
from tempfile import NamedTemporaryFile

from PySide6.QtCore import QLineF, QMarginsF, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QPageLayout, QPageSize,
                           QPainter, QPdfWriter, QPen, QTextLayout, QTextOption)
from PySide6.QtWidgets import QWidget

from .domain import RATES, STATES, amount_words, calculate, money, require, tax_type

PAGE_WIDTH, PAGE_HEIGHT = 595.303937, 841.889764
WIDTH, HEIGHT = 794, 1123
LEFT, MID, RIGHT = 28.4, 297.7, 567.0
TOP, BOTTOM = 28.7, 793.7
HEADER_Y, ROW_Y, BODY_END = 212.7, 241.7, 521.7
PRODUCT_X = (LEFT, 58.4, 219.3, 267.3, 311.3, 349.4, 379.4, 434.3, 480.3, RIGHT)
TAX_X = (LEFT, 98.4, 206.4, 296.4, 386.4, 476.4, RIGHT)
TAX_Y = (545.7, 567.7, 591.2, 614.7, 634.7)
ALIGN = Qt.AlignmentFlag
LEFT_ALIGN, CENTER, RIGHT_ALIGN = ALIGN.AlignLeft, ALIGN.AlignHCenter, ALIGN.AlignRight
FONT_SCALE = 4


def face(size, bold=False):
    font = QFont('Arial')
    font.setFamilies(['Arial', 'Liberation Sans', 'DejaVu Sans'])
    font.setPixelSize(round(size * FONT_SCALE))
    font.setBold(bold)
    return font


def wrapped_layout(value, width, font, alignment):
    layout = QTextLayout(value.replace('\n', '\u2028'), font)
    option = QTextOption(alignment)
    option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    layout.setTextOption(option)
    layout.beginLayout()
    height = 0
    while (line := layout.createLine()).isValid():
        line.setLineWidth(width * FONT_SCALE)
        line.setPosition(QPointF(0, height))
        height += line.height()
    layout.endLayout()
    return layout, height


def line_height(item):
    width = PRODUCT_X[2] - PRODUCT_X[1] - 9.6
    _, height = wrapped_layout(item['description'], width, face(9), LEFT_ALIGN)
    return max(21, ceil(height / FONT_SCALE) + 10)


def price(value):
    if not value:
        return value
    if '.' not in value:
        return value + '.00'
    return value + '0' if len(value.split('.')[-1]) == 1 else value


@dataclass
class Document:
    data: dict
    profile: dict
    result: dict
    pages: list
    testing: bool = False
    reference: bool = False
    editor_preview: bool = False

    @property
    def issued(self):
        return bool(self.data.get('number'))

    @classmethod
    def from_data(cls, data, profile=None, *, testing=False, reference=False, editor_preview=False):
        profile = data.get('profile', profile)
        result = data.get('result')
        if result is None:
            result = calculate(data['items'], tax_type(data, profile) == 'interstate')
        pages = [[]]
        capacity = BODY_END - ROW_Y
        room = capacity
        for i, item in enumerate(data['items']):
            height = line_height(item)
            if height > room and pages[-1]:
                pages.append([])
                room = capacity
            pages[-1].append((i, item, height))
            room -= height
        return cls(data, profile, result, pages, testing, reference, editor_preview)


def _draw_text(painter, value, x, y, width, height, *, size=9, bold=False, align=LEFT_ALIGN, wrap=False, top=False):
    content = str(value)
    if not content:
        return
    flags = int(align | (ALIGN.AlignTop if top else ALIGN.AlignVCenter))
    available_width, available_height = width * FONT_SCALE, height * FONT_SCALE
    painter.save()
    painter.translate(x, y)
    painter.scale(1 / FONT_SCALE, 1 / FONT_SCALE)
    if wrap:
        layout, used_height = wrapped_layout(content, width, face(size, bold), align)
        while size > 6.5 and used_height > available_height:
            size -= 0.5
            layout, used_height = wrapped_layout(content, width, face(size, bold), align)
        offset = 0 if top else (available_height - used_height) / 2
        layout.draw(painter, QPointF(0, max(0, offset)))
    else:
        font = face(size, bold)
        while size > 6.5 and QFontMetricsF(font).horizontalAdvance(content) > available_width:
            size -= 0.5
            font = face(size, bold)
        painter.setFont(font)
        painter.drawText(QRectF(0, 0, available_width, available_height), flags, content)
    painter.restore()


def _h(painter, y, left=LEFT, right=RIGHT):
    painter.drawLine(QLineF(left, y, right, y))


def _v(painter, x, top, bottom):
    painter.drawLine(QLineF(x, top, x, bottom))


def _cells(painter, cols, start, end, values, *, left=(), right=(), bold=False, size=9, wrap=()):
    for index, value in enumerate(values):
        x, edge = cols[index:index + 2]
        align = LEFT_ALIGN if index in left else RIGHT_ALIGN if index in right else CENTER
        _draw_text(painter, value, x + 4.8, start + 1, edge - x - 9.6, end - start - 2,
                   size=size, bold=bold, align=align, wrap=index in wrap)


def _header(painter, document):
    data, profile = document.data, document.profile
    _draw_text(painter, 'GSTIN: ' + profile['gstin'], 33.2, 31, 205, 13, bold=True)
    if document.issued and data.get('template_version') == 'v1.2-recipient-v1':
        copy = 'ORIGINAL FOR RECIPIENT'
    else:
        copy = 'Original Copy' if document.issued or document.reference or document.editor_preview else 'DRAFT · NOT ISSUED'
    _draw_text(painter, copy, 403, 31, 157.8, 13, align=RIGHT_ALIGN)
    _draw_text(painter, 'TAX INVOICE', LEFT, 44, RIGHT - LEFT, 15, size=11, bold=True, align=CENTER)
    _draw_text(painter, profile['name'], LEFT + 5, 60, RIGHT - LEFT - 10, 24, size=20, bold=True, align=CENTER)
    _draw_text(painter, profile['address'], LEFT + 5, 85, RIGHT - LEFT - 10, 13, size=8.5, align=CENTER, wrap=True)
    _draw_text(painter, 'Cell: ' + profile['phone'], LEFT, 97, RIGHT - LEFT, 13, align=CENTER)
    _h(painter, 116.7)
    _v(painter, MID, 116.7, HEADER_Y)
    party = data['party']
    _draw_text(painter, 'Party Details:', 33.2, 119, 95, 14, size=10, bold=True)
    _draw_text(painter, party['name'], 33.2, 134, 256, 14, size=10, bold=True)
    _draw_text(painter, party['address'], 33.2, 149, 256, 20, wrap=True, top=True)
    for label, value, y in (('Party Mobile No.', party['mobile'], 169), ('GSTIN / UIN', party['gstin'], 182.5)):
        _draw_text(painter, label, 33.2, y, 67, 13)
        _draw_text(painter, ':', 101, y, 6, 13)
        _draw_text(painter, value, 111, y, 180, 13)
    details = (
        ('Invoice No.', data.get('number', '')),
        ('Dated', date.fromisoformat(data['date']).strftime('%d/%m/%Y')),
        ('Place of Supply', f"{data['supply']} - {STATES[data['supply']]}"),
        ('Reverse Charge', 'Yes' if data['reverse'] else 'No'),
    )
    for i, (label, value) in enumerate(details):
        y = 119 + 16.35 * i
        _draw_text(painter, label, 302.5, y, 72, 13, bold=i == 0)
        _draw_text(painter, ':', 374, y, 7, 13, bold=i == 0)
        _draw_text(painter, '' if document.reference else value, 384, y, 176, 13)


def _footer(painter, document):
    profile = document.profile
    totals = document.result['totals']
    present = bool(document.data['items'])
    painter.fillRect(QRectF(LEFT, BODY_END, RIGHT - LEFT, TAX_Y[0] - BODY_END), QColor('#eff0f1'))
    for y in (BODY_END, *TAX_Y, 661.7, 695.7):
        _h(painter, y)
    for x in (267.3, 480.3):
        _v(painter, x, BODY_END, TAX_Y[0])
    for x in TAX_X[1:-1]:
        _v(painter, x, TAX_Y[0], TAX_Y[-1])
    _draw_text(painter, 'Grand Total', LEFT + 4, BODY_END, 230.2, 24, size=10, bold=True, align=RIGHT_ALIGN)
    _draw_text(painter, '₹ ' + money(totals['gross']) if present else '', 484, BODY_END, 78, 24,
               size=10, bold=True, align=RIGHT_ALIGN)
    _cells(painter, TAX_X, TAX_Y[0], TAX_Y[1],
           ('Tax Rate', 'Taxable Amt.', 'CGST Amt.', 'SGST Amt.', 'IGST Amt.', 'Total Tax'), bold=True, size=8.5)
    groups = {group['rate']: group for group in document.result['groups']}
    rows = [(f'{rate}%' if rate in groups or document.reference else '', groups.get(rate, {})) for rate in RATES]
    rows.append(('Total', totals if present else {}))
    for index, (label, values) in enumerate(rows):
        _cells(painter, TAX_X, TAX_Y[index + 1], TAX_Y[index + 2],
               (label, *(money(values.get(k)) for k in ('taxable', 'cgst', 'sgst', 'igst', 'tax'))),
               bold=index == 2, right=(1, 2, 3, 4, 5))
    _draw_text(painter, 'Amount in Words:', 33.2, 637, 87, 13, bold=True)
    _draw_text(painter, amount_words(totals['gross']) if present else '', 122, 636.5, 437, 22, wrap=True, top=True)
    bank, _, account = profile['bank'].partition('\n')
    _draw_text(painter, 'Bank Details:  ' + bank, 33.2, 664, 529, 13, bold=True)
    _draw_text(painter, account, 33.2, 676.5, 529, 14, wrap=True)
    _draw_text(painter, 'Terms & Conditions', 33.2, 698, 256, 13, bold=True)
    term_lines = profile['terms'].splitlines()
    if term_lines and len(term_lines) <= 5 and all(len(line) <= 75 for line in term_lines):
        for index, line in enumerate(term_lines):
            _draw_text(painter, line, 33.2, 712.5 + 13.2 * index, 255, 12, size=8)
    else:
        _draw_text(painter, profile['terms'], 33.2, 713, 255, 72, size=8, wrap=True, top=True)
    _v(painter, MID, 695.7, BOTTOM)
    _h(painter, 720.7, MID)
    _draw_text(painter, "Receiver's Signature:", 302.5, 698, 256, 13, bold=True)
    _draw_text(painter, 'For ' + profile['name'] if profile['name'] else '', 302.5, 723, 259.7, 15,
               size=10, bold=True, align=RIGHT_ALIGN)
    _draw_text(painter, 'Authorised Signatory', 302.5, 771.5, 259.7, 13, bold=True, align=RIGHT_ALIGN)


def render(painter, document, page, width=WIDTH, height=HEIGHT):
    painter.save()
    painter.scale(width / PAGE_WIDTH, height / PAGE_HEIGHT)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    painter.fillRect(QRectF(0, 0, PAGE_WIDTH, PAGE_HEIGHT), QColor('white'))
    painter.setPen(QPen(QColor('#202020'), 0.6))
    _header(painter, document)
    painter.fillRect(QRectF(LEFT, HEADER_Y, RIGHT - LEFT, ROW_Y - HEADER_Y), QColor('#eff0f1'))
    for y in (HEADER_Y, ROW_Y):
        _h(painter, y)
    for x in PRODUCT_X[1:-1]:
        _v(painter, x, HEADER_Y, BODY_END)
    _cells(painter, PRODUCT_X, HEADER_Y, ROW_Y,
           ('S.N.', 'Description of Goods', 'HSN/SAC\nCode', 'GST %', 'Qty.', 'Unit', 'List Price', 'Price', 'Amount (₹)'),
           left=(1,), bold=True, size=8.5, wrap=(2,))
    y = ROW_Y
    for index, item, row_height in document.pages[page]:
        end = y + row_height
        _cells(painter, PRODUCT_X, y, end, (
            index + 1, item['description'], item['hsn'], f"{item['rate']}%", item['quantity'], item['unit'],
            price(item['list_price']), price(item['price']), money(document.result['lines'][index]),
        ), left=(1,), right=(4, 6, 7, 8), wrap=(1,))
        _h(painter, end)
        y = end
    if page + 1 == len(document.pages):
        _footer(painter, document)
    else:
        _h(painter, BODY_END)
        _draw_text(painter, 'Continued on the next page', LEFT, BODY_END + 8, RIGHT - LEFT - 6, 16, align=RIGHT_ALIGN)
    painter.drawRect(QRectF(LEFT, TOP, RIGHT - LEFT, BOTTOM - TOP))
    if len(document.pages) > 1:
        _draw_text(painter, f'Page {page + 1} of {len(document.pages)}', LEFT, 798, RIGHT - LEFT, 13, align=CENTER)
    if document.testing:
        _draw_text(painter, 'TEST DOCUMENT · NOT FOR BUSINESS USE', LEFT, 812, RIGHT - LEFT, 14,
                   size=10, bold=True, align=CENTER)
    painter.restore()


def print_document(device, document):
    device.setPageLayout(QPageLayout(QPageSize(QPageSize.PageSizeId.A4), QPageLayout.Orientation.Portrait,
                                     QMarginsF(0, 0, 0, 0)))
    painter = QPainter()
    require(painter.begin(device), 'Could not open the print or PDF destination.')
    try:
        for page in range(len(document.pages)):
            require(not page or device.newPage(), 'The print or PDF device rejected the next page.')
            viewport = painter.viewport()
            scale = min(viewport.width() / WIDTH, viewport.height() / HEIGHT)
            painter.save()
            painter.translate((viewport.width() - WIDTH * scale) / 2, (viewport.height() - HEIGHT * scale) / 2)
            render(painter, document, page, WIDTH * scale, HEIGHT * scale)
            painter.restore()
    finally:
        painter.end()


def write_pdf(path, document):
    device = QPdfWriter(str(path))
    device.setResolution(300)
    device.setTitle(document.data.get('number', 'COUNTER-037 draft'))
    device.setCreator('COUNTER-037')
    print_document(device, document)
    del device
    require(Path(path).stat().st_size > 100, 'The PDF could not be generated.')


def _target_pdf(path, write):
    path = Path(path)
    with NamedTemporaryFile(dir=path.parent, suffix='.tmp', delete=False) as stream:
        staging = Path(stream.name)
    try:
        write(staging)
        os.replace(staging, path)
    finally:
        staging.unlink(missing_ok=True)


def export_pdf(path, document):
    _target_pdf(path, lambda staging: write_pdf(staging, document))


def export_archived_pdf(path, archived):
    if Path(path).resolve() != archived.resolve():
        _target_pdf(path, lambda staging: shutil.copyfile(archived, staging))


class Paper(QWidget):
    def __init__(self):
        super().__init__()
        self.document = None
        self.page = 0
        self.setAccessibleName('Invoice paper preview')

    def set_scale(self, scale):
        self.setFixedSize(QSize(round(WIDTH * scale), round(HEIGHT * scale)))
        self.update()

    def paintEvent(self, event):
        if self.document is not None:
            painter = QPainter(self)
            render(painter, self.document, self.page, self.width(), self.height())
            painter.end()
