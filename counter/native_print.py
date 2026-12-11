"""Print the verified original PDF through Qt and the Windows printer driver."""

import sys

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, Qt
from PySide6.QtGui import QPageLayout, QPageSize, QPainter
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPrintSupport import QPrintDialog, QPrinter, QPrinterInfo
from PySide6.QtWidgets import QDialog

from .domain import require


def render_page(pdf, page, dpi):
    points = pdf.pagePointSize(page)
    require(not points.isEmpty(), 'The archived page size is invalid.')
    image = pdf.render(page, (points * (dpi / 72)).toSize())
    require(not image.isNull(), 'An archived invoice page could not be rendered.')
    return image


def print_pages(pdf, printer, title):
    first = printer.fromPage() or 1
    last = min(pdf.pageCount(), printer.toPage() or pdf.pageCount())
    pages = list(range(first - 1, last))
    require(pages, 'Select at least one invoice page.')
    if printer.pageOrder() == QPrinter.PageOrder.LastPageFirst:
        pages.reverse()
    windows = sys.platform == 'win32' and printer.outputFormat() == QPrinter.OutputFormat.NativeFormat
    if windows or not printer.supportsMultipleCopies():
        copies = printer.copyCount()
        require(1 <= copies <= 99, 'Select between 1 and 99 copies.')
        pages = pages * copies if printer.collateCopies() else [page for page in pages for _ in range(copies)]
        printer.setCopyCount(1)
    if windows:
        from .windows_spool import print_windows
        print_windows(pdf, printer, pages, title, render_page)
        return
    painter = QPainter()
    require(painter.begin(printer), 'Windows could not start the print job.')
    try:
        for index, page in enumerate(pages):
            require(index == 0 or printer.newPage(), 'Windows could not start the next page.')
            image = render_page(pdf, page, min(printer.resolution(), 300))
            area = printer.pageLayout().paintRectPixels(printer.resolution())
            size = image.size().scaled(area.size(), Qt.AspectRatioMode.KeepAspectRatio)
            painter.drawImage(QRectF((area.width() - size.width()) / 2, (area.height() - size.height()) / 2,
                                     size.width(), size.height()), image)
    finally:
        ended = painter.end()
    require(ended and printer.printerState() not in (QPrinter.PrinterState.Error, QPrinter.PrinterState.Aborted),
            'Windows reported a printer error. The archived invoice remains available for reprinting.')


def print_original(content, title, parent=None, *, printer=None, show_dialog=True):
    buffer = QBuffer()
    buffer.setData(QByteArray(content))
    require(buffer.open(QIODevice.OpenModeFlag.ReadOnly), 'The archived invoice could not be opened.')
    pdf = QPdfDocument(parent)
    try:
        pdf.load(buffer)
        require(pdf.status() == QPdfDocument.Status.Ready and pdf.pageCount() > 0,
                'The verified original could not be read by the print service.')
        if printer is None:
            require(QPrinterInfo.availablePrinters(), 'Windows has no available printer. Use Export PDF instead.')
            printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setDocName(title)
        printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
        printer.setPageOrientation(QPageLayout.Orientation.Portrait)
        if show_dialog:
            dialog = QPrintDialog(printer, parent)
            dialog.setWindowTitle('Print archived invoice')
            dialog.setMinMax(1, pdf.pageCount())
            dialog.setOption(QPrintDialog.PrintDialogOption.PrintPageRange, pdf.pageCount() > 1)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return False
        require(printer.pageLayout().pageSize().id() == QPageSize.PageSizeId.A4 and
                printer.pageLayout().orientation() == QPageLayout.Orientation.Portrait,
                'Select A4 portrait to print this invoice snapshot.')
        print_pages(pdf, printer, title)
        return True
    finally:
        pdf.close()
        pdf.deleteLater()
        buffer.close()
