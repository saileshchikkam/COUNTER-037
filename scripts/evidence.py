"""Capture synthetic screenshots and PDFs from the running Billing Studio."""
from argparse import ArgumentParser
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.extend([str(ROOT), str(ROOT / 'tests')])
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QSize
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QApplication

from counter.document import Document, export_pdf
from counter.storage import Store
from counter.studio import Studio
from test_studio import sample


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    options = parser.parse_args()
    output = options.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    start = perf_counter()
    app = QApplication([])
    app.setStyle('Fusion')
    with TemporaryDirectory(dir=output) as scratch:
        store = Store(scratch)
        draft = sample(store)
        store.save_draft(draft)
        studio = Studio(store)
        studio.show()
        app.processEvents()
        print(f'Initial Qt paint and fixture setup: {perf_counter() - start:.3f} s')
        if os.environ.get('QT_SCALE_FACTOR', '1') == '1':
            for width, height in ((1280, 720), (1366, 768), (1440, 900), (1920, 1080)):
                studio.resize(width, height)
                app.processEvents()
                assert studio.issue_button.isVisible() and not studio.editor_scroll.horizontalScrollBar().maximum()
                print(f'{width} × {height}: editor={studio.splitter.sizes()[0]}, preview={studio.splitter.sizes()[1]}')
            studio.resize(1440, 900)
            app.processEvents()
            assert studio.grab().save(str(output / 'Billing-Studio-Light.png'))
            studio.toggle_theme()
            studio.preview.fit_control.setCurrentIndex(1)
            studio.editor_scroll.verticalScrollBar().setValue(studio.editor_scroll.verticalScrollBar().maximum())
            app.processEvents()
            assert studio.grab().save(str(output / 'Billing-Studio-Dark.png'))
            archived = store.finalize(draft)
            for filename, data in (('Example-Invoice-Mixed-GST.pdf', archived),
                                   ('Example-Invoice-Multipage.pdf', store.finalize(sample(store, long=True)))):
                export_pdf(output / filename, Document.from_data(data))
                pdf = QPdfDocument()
                assert pdf.load(str(output / filename)) == QPdfDocument.Error.None_
                print(f'{filename}: {pdf.pageCount()} A4 page(s)')
                if filename == 'Example-Invoice-Mixed-GST.pdf':
                    assert pdf.render(0, QSize(794, 1123)).save(str(output / 'Example-Invoice-Review.png'))
                pdf.close()
        else:
            scale = float(os.environ['QT_SCALE_FACTOR'])
            studio.resize(round(1440 / scale), round(900 / scale))
            app.processEvents()
            assert studio.issue_button.isVisible()
            print(f'Scale {scale:.0%}: Qt renders a {studio.width()} × {studio.height()} logical window '
                  f'at device pixel ratio {studio.devicePixelRatioF():g}.')
        studio.close()
        store.close()


if __name__ == '__main__':
    main()
