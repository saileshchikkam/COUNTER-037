import os
from pathlib import Path
from subprocess import run
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtPdf import QPdfDocument
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from counter.document import Document, export_pdf
from counter.domain import new_draft
from counter.printing import NO_PRINTER, PRINT_ERROR
from counter.storage import Store
from counter.studio import Studio
from counter.theme import theme_colors
from counter.widgets import set_choice
from test_domain import PROFILE, item


def sample(store, *, long=False):
    store.save_profile({**PROFILE, 'bank': 'Example Bank  |  A/C: 00000000',
                        'terms': '1. Retain this invoice for your records.\n2. Pay through bank transfer.'})
    draft = new_draft()
    draft.update(date='2026-12-02', revision=1,
                 party={'name': 'Example School Sports Club', 'address': '24 Sample Lane, Example City',
                        'mobile': '00000 00000', 'gstin': ''},
                 items=[{**item(quantity='4', price='250'), 'description': 'Training volleyball', 'list_price': '280.00'},
                        {**item(18, quantity='2', price='500'), 'description': 'Practice cricket set', 'list_price': '560.00'}])
    if long:
        draft['items'].extend([
            {**item(), 'description': (
                f'Product{i:02d} ' + 'Padded training equipment for a school practice session. ' * 3 + f'End{i:02d}'
            )}
            for i in range(22)
        ])
    return draft


class StudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle('Fusion')

    @classmethod
    def tearDownClass(cls):
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        cls.app.processEvents()

    def setUp(self):
        working = Path(__file__).resolve().parents[1] / 'private' / 'test-runs'
        working.mkdir(parents=True, exist_ok=True)
        self.temp = TemporaryDirectory(dir=working)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = Store(self.root / 'local')
        self.addCleanup(self.store.close)
        self.store.save_profile(PROFILE)
        self.window = Studio(self.store)
        self.addCleanup(self.close_window)
        self.window.show()
        self.window.activateWindow()
        self.app.processEvents()

    def close_window(self):
        self.window.close()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def add(self, rate=5, name='Practice ball', price='250', quantity='4'):
        w = self.window
        for key, value in {'description': name, 'hsn': '9506', 'quantity': quantity, 'unit': 'PCS',
                           'list_price': '275', 'price': price}.items():
            w.product[key].clear()
            QTest.keyClicks(w.product[key], value)
        set_choice(w.rate, rate)
        QTest.keyClick(w.product['price'], Qt.Key.Key_Return)
        self.app.processEvents()

    def pdf_text(self, file):
        doc = QPdfDocument()
        self.assertEqual(doc.load(str(file)), QPdfDocument.Error.None_)
        count = doc.pageCount()
        self.assertGreater(count, 0)
        text = [doc.getAllText(page).text() for page in range(count)]
        size = doc.pagePointSize(0)
        doc.close()
        return text, size

    def test_keyboard_fields_edit_tax_switch_and_draft_autosave(self):
        w = self.window
        QTest.keyClicks(w.party['name'], 'Example Party')
        QTest.keyClicks(w.party['address'], '12 Main Road')
        QTest.keyClicks(w.party['mobile'], '1234567890')
        QTest.keyClicks(w.party['gstin'], '37AAAAA0000A1Z0')
        self.add()
        self.assertEqual(w.product['description'].text(), '')
        self.assertEqual(self.app.focusWidget(), w.product['description'])
        self.assertEqual(w.totals['gross'].text(), '₹1,000.00')
        self.assertEqual(w.tax.item(0, 1).text(), '952.38')
        self.assertEqual(w.tax.item(1, 0).text(), '')
        self.assertEqual(w.tax.item(0, 4).text(), '')
        self.assertEqual(w.preview.canvas.document.data['party']['name'], 'Example Party')
        w.table.selectRow(0)
        w.edit_product()
        set_choice(w.rate, 18)
        QTest.keyClick(w.product['price'], Qt.Key.Key_Return)
        self.assertEqual(w.tax.item(0, 0).text(), '')
        self.assertEqual(w.tax.item(1, 2).text(), '76.27')
        set_choice(w.supply, '29')
        QTest.qWait(450)
        self.assertEqual(w.tax.item(1, 2).text(), '')
        self.assertEqual(w.tax.item(1, 4).text(), '152.54')
        self.assertEqual(w.save_status.text(), 'Draft saved')
        self.assertEqual(self.store.initial_draft()['supply'], '29')
        w.table.selectRow(0)
        w.remove_product()
        self.assertEqual(w.tax.item(2, 5).text(), '')

    def test_layout_theme_and_preview_controls(self):
        w = self.window
        for width, height in ((1280, 720), (1366, 768), (1440, 900), (1920, 1080)):
            w.resize(width, height)
            self.app.processEvents()
            self.assertEqual(w.width(), width)
            self.assertEqual(w.height(), height)
            self.assertTrue(w.issue_button.isVisible())
            self.assertFalse(w.editor_scroll.horizontalScrollBar().maximum())
            self.assertGreater(w.preview.canvas.width(), 200)
        w.toggle_theme()
        self.assertTrue(self.store.setting('dark'))
        w.splitter.setSizes([900, 1000])
        self.app.processEvents()
        self.assertGreater(w.preview.width(), 850)
        w.toggle_expanded()
        self.assertFalse(w.editor_scroll.isVisible())
        w.escape()
        self.assertTrue(w.editor_scroll.isVisible())
        w.toggle_preview()
        self.assertFalse(w.preview.isVisible())
        w.toggle_preview()
        self.assertTrue(w.preview.isVisible())
        w.preview.fit_control.setCurrentIndex(1)
        factor = w.preview.factor()
        w.preview.zoom_by(0.1)
        self.assertGreater(w.preview.factor(), factor)
        w.resize(853, 480)
        self.app.processEvents()
        self.assertEqual((w.width(), w.height()), (853, 480))
        self.assertFalse(w.preview.isVisible())
        self.assertTrue(w.compact_billing)
        w.toggle_preview()
        self.assertTrue(w.preview.isVisible())
        self.assertTrue(w.issue_button.isVisible())

    def test_actual_draft_export_and_issued_pdf_workflow(self):
        w = self.window
        self.add()
        draft_path = self.root / 'draft.pdf'
        with patch('counter.studio.QFileDialog.getSaveFileName', return_value=(str(draft_path), '')):
            w.export_current()
        pages, size = self.pdf_text(draft_path)
        self.assertEqual(len(pages), 1)
        self.assertIn('DRAFT', pages[0])
        self.assertIn('952.38', pages[0])
        self.assertIn('Amount in Words:', pages[0])
        self.assertIn('Place of Supply', pages[0])
        self.assertNotIn('18%', pages[0])
        self.assertAlmostEqual(size.width(), 595, delta=1)
        self.assertAlmostEqual(size.height(), 842, delta=1)
        with patch.object(w, 'confirm', return_value='Issue only'):
            w.issue_or_print()
        self.assertEqual(w.issued['document']['status'], 'ready')
        path = self.store.root / w.issued['document']['location']
        pages, _ = self.pdf_text(path)
        self.assertIn('Original Copy', pages[0])
        self.assertIn(w.issued['number'], pages[0])
        self.assertNotIn('DRAFT', pages[0])
        w.print_finished(NO_PRINTER)
        self.assertIn('No system printer', w.notice.text())
        self.assertEqual(len(self.store.recent_invoices()), 1)
        final_export = self.root / 'exported.pdf'
        with patch('counter.studio.QFileDialog.getSaveFileName', return_value=(str(final_export), '')):
            w.export_current()
        self.assertEqual(final_export.read_bytes(), path.read_bytes())
        reopened = Studio(self.store)
        try:
            self.assertEqual(reopened.issued['number'], w.issued['number'])
        finally:
            reopened.close()
            reopened.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_pdf_overflow_long_text_and_grand_total_once(self):
        w = self.window
        draft = sample(self.store, long=True)
        issued = self.store.finalize(draft)
        file = self.root / 'long.pdf'
        export_pdf(file, Document.from_data(issued))
        pages, size = self.pdf_text(file)
        self.assertGreater(len(pages), 2)
        self.assertEqual(sum(page.count('Grand Total') for page in pages), 1)
        for i in range(22):
            self.assertEqual(sum(page.count(f'Product{i:02d}') for page in pages), 1)
            self.assertEqual(sum(page.count(f'End{i:02d}') for page in pages), 1)
        self.assertTrue(all('TAX INVOICE' in page for page in pages))
        self.assertIn('18%', pages[-1])

    def test_save_and_export_errors_are_visible_and_recoverable(self):
        import sqlite3

        w = self.window
        w.party['name'].setText('Retry draft')
        with patch.object(self.store, 'save_draft', side_effect=sqlite3.OperationalError('disk busy')):
            self.assertFalse(w.save_draft())
        self.assertEqual(w.save_status.text(), 'Save failed')
        self.assertTrue(w.save_draft())
        with patch('counter.studio.QFileDialog.getSaveFileName', return_value=(str(self.root / 'missing' / 'invoice.pdf'), '')):
            w.export_current()
        self.assertIn('Could not export', w.notice.text())

    def test_validation_blocks_invalid_reverse_charge_and_pending_product(self):
        w = self.window
        w.add_product()
        self.assertIn('Enter the product description', w.notice.text())
        self.add()
        set_choice(w.reverse, True)
        w.issue_or_print()
        self.assertIn('Reverse-charge', w.notice.text())
        set_choice(w.reverse, False)
        w.product['description'].setText('Pending')
        w.issue_or_print()
        self.assertIn('currently being entered', w.notice.text())
        self.assertFalse(self.store.recent_invoices())

    def test_print_worker_rejects_pending_documents(self):
        self.add()
        issued = self.store.finalize(self.window.draft)
        process = run([sys.executable, '-m', 'counter.printing', str(self.store.root), issued['id']],
                      check=False, capture_output=True, timeout=10)
        self.assertEqual(process.returncode, PRINT_ERROR)
        self.assertEqual(len(self.store.recent_invoices()), 1)

    def test_theme_text_contrast(self):
        def luminance(code):
            channels = [int(code[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            linear = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in channels]
            return sum(x * weight for x, weight in zip(linear, (0.2126, 0.7152, 0.0722)))

        for dark in (False, True):
            for seed in (None, '#E52A28', '#DAD117', '#14934B', '#5A35E4'):
                colors = theme_colors(dark, seed)
                for a, b in (('text', 'bg'), ('subtle', 'bg'), ('subtle', 'field'), ('on_accent', 'accent'),
                             ('bar_muted', 'bar'), ('bar_on_accent', 'bar_accent')):
                    low, high = sorted(luminance(colors[role]) for role in (a, b))
                    self.assertGreaterEqual((high + 0.05) / (low + 0.05), 4.5, (dark, seed, a, b))

    def test_backup_and_validate_actions(self):
        w = self.window
        self.add()
        destination = self.root / 'destination'
        with patch('counter.studio.QFileDialog.getExistingDirectory', return_value=str(destination)):
            w.backup()
        backup, = destination.iterdir()
        self.assertIn('Backup verified and saved', w.notice.text())
        with patch('counter.studio.QFileDialog.getExistingDirectory', return_value=str(backup)):
            w.verify_backup()
        self.assertIn('Backup verified', w.notice.text())
