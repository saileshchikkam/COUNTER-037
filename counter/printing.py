"""Open the Windows print dialog in a separate process from Billing Studio."""
from pathlib import Path
import sys

from PySide6.QtPrintSupport import QPrintDialog, QPrinter, QPrinterInfo
from PySide6.QtWidgets import QApplication, QDialog

from .document import Document, print_document
from .fonts import load_fonts
from .storage import Store


PRINTED, PRINT_ERROR, CANCELLED, NO_PRINTER = range(4)


def main(directory, key):
    store = Store(Path(directory))
    try:
        invoice = store.invoice(key)
    finally:
        store.close()
    if invoice is None or invoice['document']['status'] != 'ready':
        return PRINT_ERROR
    app = QApplication([sys.argv[0]])
    app.setApplicationName('COUNTER-037')
    load_fonts(app)
    if not QPrinterInfo.availablePrinters():
        return NO_PRINTER
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    dialog = QPrintDialog(printer)
    dialog.setWindowTitle('Print invoice ' + invoice['number'])
    dialog.setOption(QPrintDialog.PrintDialogOption.PrintPageRange, False)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return CANCELLED
    printer.setDocName(invoice['number'])
    try:
        print_document(printer, Document.from_data(invoice))
    except (OSError, ValueError, RuntimeError):
        return PRINT_ERROR
    return PRINT_ERROR if printer.printerState() in (QPrinter.PrinterState.Error, QPrinter.PrinterState.Aborted) else PRINTED


if __name__ == '__main__':
    raise SystemExit(main(*sys.argv[1:]) if len(sys.argv) == 3 else PRINT_ERROR)
