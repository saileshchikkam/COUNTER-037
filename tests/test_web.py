import contextlib
from datetime import date
from http.client import HTTPResponse
from io import BytesIO
import json
from pathlib import Path
import os
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

from PySide6.QtGui import QImage
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QApplication

from counter.domain import BillingError
from counter.fonts import load_fonts
from counter.storage import Store
from counter.web import Billing, Handler, TEST_SETTING, open_environment, open_test_store
from counter.operating import CANDIDATE, PRODUCTION, PRODUCTION_TEMPLATE


PROFILE = dict(name='Example Sporting Goods', gstin='37AAAAA0000A1Z0', state='37', series='TST',
               address='1 Sample Road, Example City', phone='00000 00000',
               bank='Example Bank\nA/C No.: 00000 | IFSC Code: TEST0000000',
               terms='Goods once sold can not be taken back.')
PARTY = dict(name='Example School Sports Club', address='24 Sample Lane, Example City', mobile='', gstin='')


def item(quantity='4', price='250', rate=5):
    return dict(description='Practice ball', hsn='9506', rate=rate, quantity=quantity, unit='pcs',
                list_price='600', price=price)


class BufferedConnection:
    """Exercise BaseHTTPRequestHandler framing with an in-memory bidirectional connection."""

    def __init__(self, payload):
        self.input = payload
        self.output = bytearray()

    def makefile(self, mode, *_):
        if mode == 'rb':
            return BytesIO(self.input)
        raise AssertionError(mode)

    def sendall(self, data):
        self.output.extend(data)

    def settimeout(self, _timeout):
        pass


class DesktopLifecycleTests(unittest.TestCase):
    def test_closed_parent_channel_is_a_normal_worker_shutdown_signal(self):
        from PySide6.QtNetwork import QLocalSocket
        from counter.web import DesktopChannelClosed, LocalServer
        from unittest.mock import Mock
        maintain = Mock()
        channel = SimpleNamespace(waitForReadyRead=lambda timeout: False,
                                  state=lambda: QLocalSocket.LocalSocketState.UnconnectedState)
        server = SimpleNamespace(desktop_channel=channel, maintain=maintain)
        with self.assertRaises(DesktopChannelClosed):
            LocalServer.service_actions(server)
        maintain.assert_not_called()
        channel.state = lambda: QLocalSocket.LocalSocketState.ConnectedState
        LocalServer.service_actions(server)
        maintain.assert_called_once()

    def test_save_as_cancel_and_collision_do_not_overwrite_existing_export(self):
        from counter.web_desktop import Window
        from unittest.mock import Mock
        with TemporaryDirectory() as work:
            folder = Path(work).resolve()
            existing = folder / 'Invoice.pdf'
            existing.write_bytes(b'original')
            host = SimpleNamespace(requests=SimpleNamespace(token=b'token'),
                                   export_folder=lambda: folder, notify_download=Mock())
            for selected in ('', str(existing), str(folder / 'Wrong.xlsx')):
                with self.subTest(selected=selected), patch(
                        'counter.web_desktop.QFileDialog.getSaveFileName', return_value=(selected, '')):
                    download = Mock()
                    download.downloadFileName.return_value = 'Invoice.pdf'
                    Window.download(host, folder, download)
                    download.cancel.assert_called_once()
                    download.accept.assert_not_called()
                    self.assertEqual(existing.read_bytes(), b'original')
            target = folder / 'New.pdf'
            with patch('counter.web_desktop.QFileDialog.getSaveFileName', return_value=(str(target), '')):
                download = Mock()
                download.downloadFileName.return_value = 'Invoice.pdf'
                host.download_finished = Mock()
                Window.download(host, folder, download)
                download.setDownloadDirectory.assert_called_once_with(str(folder))
                download.setDownloadFileName.assert_called_once_with(target.name)
                download.accept.assert_called_once()

    def test_windows_data_folder_protection_strips_inherited_broad_access(self):
        if os.name != 'nt':
            self.skipTest('Windows ACL restriction test requires Windows.')
        import subprocess
        from counter.desktop_store import protect_directory
        with TemporaryDirectory() as work:
            root = Path(work).resolve() / 'StoreRoot'
            (root / 'Store').mkdir(parents=True)
            (root / 'Store' / 'sample.txt').write_text('ok', encoding='ascii')
            protect_directory(root)
            self.assertEqual((root / 'Store' / 'sample.txt').read_text(encoding='ascii'), 'ok')
            (root / 'Store' / 'sample.txt').write_text('updated', encoding='ascii')
            acl = subprocess.run(['icacls', str(root)], capture_output=True, text=True, check=True).stdout
            child_acl = subprocess.run(['icacls', str(root / 'Store' / 'sample.txt')],
                                       capture_output=True, text=True, check=True).stdout
            self.assertNotIn('Authenticated Users', acl)
            self.assertNotIn('BUILTIN\\Users', acl)
            self.assertNotIn('(I)', acl)
            self.assertNotIn('Authenticated Users', child_acl)
            self.assertNotIn('BUILTIN\\Users', child_acl)


class WebTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        load_fonts(cls.app)

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / 'test-data'
        self.store = open_test_store(self.root, seed_private=False)
        self.addCleanup(lambda: self.store.close())
        self.billing = Billing(self.store)
        self.server = SimpleNamespace(server_port=3707, billing=self.billing)
        self.store.save_profile(PROFILE)

    def call(self, path, value=None, *, host='127.0.0.1:3707', origin='http://127.0.0.1:3707', method='POST', token=''):
        raw = json.dumps(value if value is not None else {}).encode()
        headers = (f'{method} /{path} HTTP/1.1\r\nHost: {host}\r\nOrigin: {origin}\r\n'
                   f'X-Counter-037: billing\r\nContent-Type: application/json\r\n'
                   f'X-Counter-Desktop: {token}\r\n'
                   f'Content-Length: {len(raw)}\r\nConnection: close\r\n\r\n')
        request = BufferedConnection(headers.encode() + raw)
        Handler(request, ('127.0.0.1', 1), self.server)
        response = HTTPResponse(BufferedConnection(request.output))
        response.begin()
        content = response.read()
        return response, json.loads(content) if response.getheader('Content-Type', '').startswith('application/json') else content

    def api(self, action, value=None):
        if action == 'finalize':
            if not self.store.invoice(value['id']):
                self.api('save', value)
            value = {**value, 'saved_revision': value['revision']}
        elif action == 'save' and 'base_revision' not in value:
            previous = self.store.get_draft(value['id'])
            value = {**value, 'base_revision': previous['revision'] if previous else -1}
        response, content = self.call('api/' + action, value)
        self.assertEqual(response.status, 200, content if response.status != 200 else '')
        return content

    def draft(self):
        return {**self.api('new'), 'party': PARTY, 'items': [item(), item('2', '500', 18)], 'revision': 1}

    def pdf_text(self, content):
        path = self.root / 'inspection.pdf'
        path.write_bytes(content)
        pdf = QPdfDocument()
        self.assertEqual(pdf.load(str(path)), QPdfDocument.Error.None_)
        size = pdf.pagePointSize(0)
        self.assertAlmostEqual(size.width(), 595, delta=1)
        self.assertAlmostEqual(size.height(), 842, delta=1)
        body = '\n'.join(pdf.getAllText(page).text() for page in range(pdf.pageCount()))
        pdf.close()
        return body

    def test_http_bridge_rejects_foreign_origins_hosts_and_paths(self):
        response, initial = self.call('api/initialize', host='localhost:3707', origin='http://localhost:3707')
        self.assertEqual(response.status, 200)
        self.assertEqual(initial['preview']['pages'], 1)
        self.assertEqual(self.call('api/initialize', host='localhost:3707')[0].status, 403)
        self.assertEqual(self.call('api/initialize', origin='https://elsewhere.example')[0].status, 403)
        self.assertEqual(self.call('api/initialize', host='elsewhere.example:3707')[0].status, 403)
        self.assertEqual(self.call('assets/../../counter.sqlite3', method='GET')[0].status, 404)
        self.assertEqual(self.call('api/discard', method='GET')[0].status, 404)

    def test_stale_tab_cannot_overwrite_issue_or_recreate_a_draft(self):
        original = self.draft()
        latest = {**original, 'base_revision': 0}
        self.assertEqual(self.call('api/save', latest)[0].status, 200)
        self.assertEqual(self.call('api/save', latest)[0].status, 200)
        stale = {**latest, 'revision': 9, 'date': '2026-04-30'}
        self.assertEqual(self.call('api/save', stale)[0].status, 422)
        self.assertEqual(self.call('api/finalize', {**stale, 'saved_revision': 0})[0].status, 422)
        self.assertEqual(self.call('api/finalize', {**stale, 'saved_revision': 1})[0].status, 422)
        self.assertEqual(self.call('api/discard', {'id': original['id'], 'revision': 0})[0].status, 422)
        self.assertEqual(self.store.get_draft(original['id'])['date'], original['date'])
        self.api('discard', {'id': original['id'], 'revision': 1})
        self.assertEqual(self.call('api/save', stale)[0].status, 422)
        self.assertEqual(self.call('api/finalize', {**latest, 'saved_revision': 1})[0].status, 422)
        self.assertIsNone(self.store.get_draft(original['id']))
        self.assertFalse(self.store.recent_invoices())

    def test_busy_and_read_only_database_report_failed_save(self):
        draft = {**self.draft(), 'base_revision': 0}
        self.store.db.execute('PRAGMA busy_timeout=0')
        with contextlib.closing(open_test_store(self.root, seed_private=False)) as other, other.transaction():
            reply, content = self.call('api/save', draft)
            self.assertEqual(reply.status, 503)
            self.assertIn('database is busy', content['error'])
            self.assertEqual(self.store.get_draft(draft['id'])['revision'], 0)
        self.store.db.execute('PRAGMA query_only=ON')
        try:
            reply, content = self.call('api/save', draft)
            self.assertEqual(reply.status, 500)
            self.assertIn('Could not write', content['error'])
            self.assertEqual(self.store.get_draft(draft['id'])['revision'], 0)
        finally:
            self.store.db.execute('PRAGMA query_only=OFF')
        self.assertEqual(self.call('api/save', draft)[0].status, 200)
        self.assertEqual(self.store.get_draft(draft['id'])['revision'], 1)

    def test_automatic_backup_retries_after_database_lock(self):
        vault = self.billing.vault
        self.store.db.execute('PRAGMA busy_timeout=0')
        with contextlib.closing(open_test_store(self.root, seed_private=False)) as other, other.transaction():
            vault.tick()
            self.assertIsNone(self.store.setting('daily_backup'))
        vault.next_check = 0
        vault.tick()
        self.assertTrue(self.store.setting('daily_backup'))
        self.assertTrue(vault.status()['healthy'])

    def test_missing_archive_with_unknown_renderer_keeps_issued_snapshot(self):
        invoice = self.api('finalize', self.draft())['record']
        original = self.store.invoice(invoice['id'])
        self.store.archived_document(original).unlink()
        self.billing.documents.pdf_path(original, include_name=True).unlink()
        with patch.object(self.store, 'invoice', return_value={**original, 'template_version': 'future-test'}):
            response, content = self.call('api/book-document', {'id': original['id'], 'page': 0, 'recover': True})
        self.assertEqual(response.status, 422)
        self.assertIn('historical template is unavailable', content['error'])
        self.assertEqual(self.store.invoice(original['id']), original)
        self.assertIsNone(self.store.archived_document(original))

    def test_owner_sequence_preview_confirmation_and_financial_year_lock(self):
        proposal = dict(year=2026, initial=350, prefix='BK', padding=5, revision=0)
        proposed = self.api('numbering-preview', proposal)
        self.assertEqual(proposed['next'], [f'TST/26/BK-{number:05d}' for number in range(350, 355)])
        self.assertEqual(self.call('api/numbering-save', proposal)[0].status, 422)
        self.api('numbering-save', {**proposal, 'confirmed': True})
        self.assertEqual(self.call('api/numbering-save', {**proposal, 'confirmed': True})[0].status, 422)
        discarded = self.api('new')
        self.api('discard', {'id': discarded['id'], 'revision': discarded['revision']})
        self.assertEqual(self.api('numbering', {'date': '2026-12-10'})['next'][0], proposed['next'][0])
        invalid = {**self.draft(), 'date': '2026-12-10', 'reverse': True}
        self.api('save', invalid)
        self.assertEqual(self.call('api/finalize', {**invalid, 'saved_revision': 1})[0].status, 422)
        first = self.api('finalize', {**self.draft(), 'date': '2026-12-10'})['record']
        second = self.api('finalize', {**self.draft(), 'date': '2027-03-31'})['record']
        self.assertEqual([first['number'], second['number']], proposed['next'][:2])
        locked = self.api('numbering', {'year': 2026})
        self.assertEqual(locked['last'], second['number'])
        self.assertTrue(locked['locked'])
        self.assertEqual(self.call('api/numbering-save', {**proposal, 'revision': 1, 'confirmed': True})[0].status, 422)
        self.assertEqual(self.api('numbering', {'date': '2027-04-01'})['next'][0], 'TST/27-28/00001')
        unpadded = self.api('numbering-preview', {**proposal, 'year': 2027, 'initial': 350, 'padding': 0})
        self.assertEqual(unpadded['next'][0], 'TST/27/BK-350')
        self.assertEqual(self.call('api/numbering-preview', {**proposal, 'year': 2027, 'prefix': '../'})[0].status, 422)

    def custom_numbering(self, year, initial, **options):
        current = self.api('numbering', {'year': year})
        return dict(year=year, initial=str(initial), style=True, style_revision=current['style_revision'],
                    confirmed=True, pad=True, padding=3, prefix='', use_prefix=False, use_year=False,
                    separator='-') | options

    def test_numeric_formats_continue_and_roll_over_without_renumbering(self):
        historic = self.api('finalize', {**self.draft(), 'date': '2026-04-01'})['record']
        old = self.store.invoice(historic['id'])
        old_pdf = self.store.archived_document(old).read_bytes()
        self.api('numbering-save', self.custom_numbering(2026, 1))
        for label in ('001', '002', '003'):
            draft = {**self.draft(), 'date': '2026-12-10'}
            issued = self.api('finalize', draft)['record']
            self.assertEqual(issued['number'], label)
        self.assertEqual(self.api('finalize', draft)['record']['number'], '003')
        self.api('numbering-save', self.custom_numbering(2027, 234))
        first = self.api('numbering', {'year': 2027})
        self.assertEqual(first['next'][:3], ['234', '235', '236'])
        self.api('numbering-save', self.custom_numbering(2027, 999))
        for label in ('999', '1000'):
            issued = self.api('finalize', {**self.draft(), 'date': '2027-04-01'})['record']
            self.assertEqual(issued['number'], label)
        self.assertEqual(self.store.invoice(old['id']), old)
        self.assertEqual(self.store.archived_document(old).read_bytes(), old_pdf)
        report = self.api('reports', {'period': 'range', 'date': '2027-04-01', 'to': '2027-04-01'})
        self.assertEqual(report['totals']['count'], 2)
        self.assertEqual([row['number'] for row in report['recent_invoices']], ['1000', '999'])
        with ZipFile(BytesIO(self.api('book-xlsx', {'scope': 'invoice', 'id': issued['id']}))) as workbook:
            self.assertIn(b'1000', workbook.read('xl/sharedStrings.xml'))
        self.api('numbering-save', self.custom_numbering(2028, 1))
        self.assertEqual(self.api('finalize', {**self.draft(), 'date': '2028-04-01'})['record']['number'], '001')

    def test_style_prefix_year_and_documented_forward_reconciliation(self):
        price = self.custom_numbering(2026, 10, prefix='BK', use_prefix=True, use_year=True, separator='/')
        self.assertEqual(self.api('numbering-preview', price)['next'][0], 'BK/26-27/010')
        self.api('numbering-save', price)
        issued = self.api('finalize', {**self.draft(), 'date': '2026-12-10'})['record']
        self.assertEqual(issued['number'], 'BK/26-27/010')
        updates = {key: value for key, value in price.items() if key in ('prefix', 'use_prefix', 'use_year', 'separator')}
        for invalid, next_number in (('backwards', 10), ('reason required', 15)):
            with self.subTest(invalid=invalid):
                attempt = self.custom_numbering(2026, next_number, **updates)
                self.assertEqual(self.call('api/numbering-save', attempt)[0].status, 422)
        latest = self.custom_numbering(2026, 15, reason='Paper bills 011 through 014 issued', **updates)
        self.api('numbering-save', latest)
        status = self.api('numbering', {'year': 2026})
        self.assertEqual((status['last'], status['next'][0]), ('BK/26-27/010', 'BK/26-27/015'))
        audit = self.store.db.execute("SELECT subject FROM audit WHERE event='numbering.reconciled'").fetchone()[0]
        self.assertIn('Paper bills', audit)
        checkpoint = self.store.backup(self.root.parent / 'numbering-backups')
        later = self.custom_numbering(2026, 16, reason='Another paper bill', **updates)
        self.api('numbering-save', later)
        with self.assertRaisesRegex(BillingError, 'move a configured invoice sequence backwards'):
            self.store.restore(checkpoint, self.billing.recovery)

    def test_reconcile_legacy_series_preserves_last_digital_identifier(self):
        last = self.api('finalize', {**self.draft(), 'date': '2026-12-10'})['record']['number']
        change = self.custom_numbering(2026, 9, legacy_forward=True, reason='Issued paper bills 2 through 8')
        self.assertEqual(self.api('numbering-preview', change)['next'][0], 'TST/26-27/00009')
        state = self.api('numbering-save', change)
        self.assertEqual(state['last'], last)
        self.assertEqual(self.api('finalize', {**self.draft(), 'date': '2026-12-10'})['record']['number'], 'TST/26-27/00009')

    def test_readable_pdf_copy_retry_and_backup_reconstruction(self):
        self.api('numbering-save', dict(year=2026, initial=350, prefix='', padding=5, confirmed=True, revision=0))
        draft = {**self.draft(), 'date': '2026-12-10'}
        with patch.object(self.billing.documents, 'pdf', side_effect=OSError('fixture write failure')):
            result = self.api('finalize', draft)
            self.assertIn('readable copy needs attention', result['warning'])
            self.assertEqual(self.call('api/export', result['record'])[0].status, 422)
        invoice = self.store.invoice(draft['id'])
        readable = self.billing.documents.pdf_path(invoice, include_name=True)
        self.assertEqual(readable.parts[-5:], ('2026', '12 - December 2026', 'Invoice PDFs', '10 December 2026',
                                              'Invoice-TST_26-27_00350 - 10 December 2026 - Example School Sports Club.pdf'))
        self.assertFalse(readable.exists())
        self.api('vault-archive-retry')
        original = self.store.archived_document(invoice)
        self.assertEqual(readable.read_bytes(), original.read_bytes())
        snapshot = self.billing.backup_path(self.api('vault-backup')['name'])
        with contextlib.closing(open_test_store(self.root.parent / 'restored', seed_private=False)) as restored:
            recovered = Billing(restored)
            restored.restore(snapshot, recovered.recovery)
            recovered.retry_archives()
            self.assertEqual(restored.numbering('26-27', 'TST')['next'][0], 'TST/26-27/00351')
            self.assertEqual(recovered.documents.pdf_path(invoice, include_name=True).read_bytes(), original.read_bytes())
        self.assertEqual(self.api('finalize', draft)['record']['number'], invoice['number'])

    def test_excel_copy_and_folder_actions_use_fixed_local_paths(self):
        invoice = self.api('finalize', {**self.draft(), 'date': '2026-12-10'})['record']
        download = self.api('book-xlsx', {'scope': 'invoice', 'id': invoice['id'], 'save_copy': True})
        month = self.billing.documents.calendar_folder('2026-12-10', 'Sales Excel Sheets')
        folder = month / '10 December 2026'
        report, = folder.glob('*.xlsx')
        self.assertEqual(report.read_bytes(), download)
        for scope, destination, name, filters in (('month', month, 'December 2026 - Monthly Sales.xlsx', {}),
                                    ('daily', folder, '10 December 2026 - Daily Sales.xlsx', {'from': '2026-12-10', 'to': '2026-12-10'}),
                                    ('range', self.billing.documents.folder('Excel Reports','Date Ranges'), '2026-12-10 to 2027-01-01 - Sales.xlsx',
                                     {'from': '2026-12-10', 'to': '2027-01-01'})):
            data = self.api('book-xlsx', {'scope': scope, 'year': 2026, 'month': 12, 'filters': filters, 'save_copy': True})
            self.assertEqual((destination / name).read_bytes(), data)
        self.assertEqual(self.api('vault')['excel_count'], 4)
        with patch.object(os, 'startfile', create=True) as launch:
            for kind in ('pdf', 'excel', 'primary'):
                self.api('vault-open', {'kind': kind, 'path': str(self.root)})
                self.assertTrue(launch.call_args.args[0].is_relative_to(self.billing.documents.root))
            self.api('vault-open', {'kind': 'period', 'period': '2026-12'})
            self.assertEqual(launch.call_args.args[0].name, '12 - December 2026')
            self.api('vault-open', {'kind': 'document', 'id': invoice['id']})
            self.assertEqual(launch.call_args.args[0], self.billing.documents.invoice_folder('2026-12-10', day=True))
            launch.reset_mock()
            for invalid in ({'kind': 'path', 'path': str(self.root)}, {'kind': 'period', 'period': '../../'}, {'kind': 'secondary'}):
                self.assertEqual(self.call('api/vault-open', invalid)[0].status, 422)
            launch.assert_not_called()

    def test_report_period_files_use_their_reporting_windows(self):
        for period, first, last, folder, filename in (
            ('calendar', '2026-01-01', '2026-12-31', ('Excel Reports', '2026'), '2026 - Annual Sales.xlsx'),
            ('financial', '2026-04-01', '2027-03-31', ('Excel Reports', 'FY 2026-27'), '2026-27 - Financial Year Sales.xlsx'),
            ('range', '2026-12-02', '2026-12-05', ('Documents', '2026', '12 - December 2026', 'Sales Excel Sheets'), '2026-12-02 to 2026-12-05 - Sales.xlsx'),
        ):
            result = self.api('book-xlsx', {'year': 2026, 'month': 12, 'scope': 'range', 'report_period': period,
                                          'filters': {'from': first, 'to': last}})
            self.assertEqual(self.billing.documents.folder(*folder).joinpath(filename).read_bytes(), result)

    def test_legacy_calendar_migration_is_verified_repeatable_and_preserves_conflicts(self):
        issued = self.api('finalize', {**self.draft(), 'date': '2026-12-10'})['record']
        invoice = self.store.invoice(issued['id'])
        documents = self.billing.documents
        new_pdf = documents.pdf_path(invoice, include_name=True)
        original = self.store.archived_document(invoice)
        legacy_pdf = documents.pdf_path(invoice, include_name=True, legacy=True)
        legacy_pdf.parent.mkdir(parents=True)
        new_pdf.rename(legacy_pdf)
        workbook = self.api('book-xlsx', {'scope': 'invoice', 'id': issued['id']})
        month = documents.calendar_folder('2026-12-10', 'Sales Excel Sheets')
        current, = (month / '10 December 2026').glob('*.xlsx')
        legacy_book = legacy_pdf.with_name(current.name.replace(' - 10 December 2026', ''))
        current.rename(legacy_book)
        current.write_bytes(b'different existing workbook')
        self.assertEqual(self.billing.migrate_readable(), (1, 1, 0))
        self.assertEqual(self.billing.migrate_readable(), (1, 1, 0))
        self.assertEqual(new_pdf.read_bytes(), original.read_bytes())
        self.assertEqual(legacy_pdf.read_bytes(), original.read_bytes())
        self.assertEqual(legacy_book.read_bytes(), workbook)
        self.assertEqual(current.read_bytes(), b'different existing workbook')
        copy, = current.parent.glob(f'{current.stem}-*.xlsx')
        self.assertEqual(copy.read_bytes(), workbook)
        self.assertEqual(len(self.store.recent_invoices()), 1)
        new_pdf.write_bytes(b'different existing PDF')
        self.assertEqual(self.billing.migrate_readable(), (0, 1, 1))
        self.assertEqual(new_pdf.read_bytes(), b'different existing PDF')

    def test_desktop_http_requires_session_on_reads_and_writes(self):
        self.server.desktop_token = b'fixture-secret'
        self.assertEqual(self.call('', method='GET')[0].status, 403)
        self.assertEqual(self.call('api/initialize')[0].status, 403)
        self.assertEqual(self.call('api/initialize', token='fixture-secret', origin='https://example.invalid')[0].status, 403)
        self.assertEqual(self.call('api/initialize', token='fixture-secret')[0].status, 200)
        self.assertEqual(self.call('private/counter.sqlite3', token='fixture-secret', method='GET')[0].status, 404)

    def test_desktop_appearance_survives_a_new_backend(self):
        value = {'text': 'large', 'density': 'compact', 'reduce': True}
        self.assertNotIn('appearance', self.api('initialize'))
        self.assertEqual(self.call('api/appearance', value)[0].status, 422)
        document_root = self.root.parent / 'Installed documents'
        self.server.billing = Billing(self.store, document_root)
        self.assertEqual(self.api('appearance', value), value)
        self.assertEqual(self.call('api/appearance', {**value, 'reduce': 'yes'})[0].status, 422)
        with contextlib.closing(open_test_store(self.root, seed_private=False)) as reopened:
            self.assertEqual(Billing(reopened, document_root).initialize()['appearance'], value)

    def test_production_gate_and_cross_environment_restore(self):
        parent = self.root.parent
        backup = self.store.backup(parent / 'Development backups')
        with contextlib.closing(open_environment(parent / 'production', PRODUCTION, create=True)) as production:
            with self.assertRaisesRegex(BillingError, 'different store environment'):
                open_test_store(production.root)
            with self.assertRaisesRegex(BillingError, 'original store environment'):
                production.restore(backup, parent / 'Recovery')
            prod_backup = production.backup(parent / 'Production backups')
            with self.assertRaisesRegex(BillingError, 'original store environment'):
                self.store.restore(prod_backup, parent / 'Recovery')
            self.server.billing = Billing(production, parent / 'Production documents')
            profile = self.api('profile', PROFILE)
            self.assertEqual(profile['series'], 'INV')
            self.assertFalse(self.store.setting('production_activation'))
            self.assertEqual(self.call('api/activate-production', {'confirmed': True})[0].status, 422)
            for malformed in (
                {'state': profile['state']},
                {'state': profile['state'], 'revision': '', 'goods': {'9506': 18}},
                {'state': profile['state'], 'revision': 'unapproved', 'goods': {'9506': 12}},
                {'state': profile['state'], 'revision': 'unapproved', 'goods': {'invalid': 18}},
            ):
                with patch('counter.operating.PRODUCTION_POLICY', {profile['gstin']: malformed}):
                    self.assertEqual(self.call('api/activate-production', {'confirmed': True})[0].status, 422)
                    self.assertFalse(production.setting('production_activation'))
            draft = {**self.draft(), 'transaction': 'ordinary-domestic-goods'}
            self.api('save', {**draft, 'base_revision': 0})
            self.assertEqual(self.call('api/finalize', {**draft, 'saved_revision': draft['revision']})[0].status, 422)
            self.assertFalse(production.recent_invoices())
            self.assertEqual(self.call('api/save', {**draft, 'transaction': 'SEZ', 'base_revision': 1})[0].status, 422)
        with contextlib.closing(open_environment(parent / 'candidate', CANDIDATE, create=True)) as candidate:
            with self.assertRaisesRegex(BillingError, 'different store environment'):
                open_test_store(candidate.root)
            with self.assertRaisesRegex(BillingError, 'original store environment'):
                candidate.restore(backup, parent / 'Recovery')

    def test_approved_synthetic_production_uses_configured_number_and_versioned_original(self):
        parent = self.root.parent
        today = date.today()
        year = today.year - (today.month < 4)
        with contextlib.closing(open_environment(parent / 'production', PRODUCTION, create=True)) as production:
            self.server.billing = Billing(production, parent / 'Production documents')
            profile = self.api('profile', PROFILE)
            policy = {profile['gstin']: {'state': profile['state'], 'revision': 'synthetic-test', 'goods': {'9506': 18}}}
            with patch('counter.operating.PRODUCTION_POLICY', policy):
                self.api('activate-production', {'confirmed': True})
                self.api('numbering-save', self.custom_numbering(year, 45))
                draft = {**self.draft(), 'date': today.isoformat(), 'transaction': 'ordinary-domestic-goods',
                         'items': [item('1', '118', 18)]}
                self.api('save', {**draft, 'base_revision': 0})
                response, result = self.call('api/finalize', {**draft, 'saved_revision': draft['revision']})
                self.assertEqual(response.status, 200, result)
                issued = result['record']
                self.assertEqual(issued['number'], '045')
                self.assertEqual(issued['template_version'], PRODUCTION_TEMPLATE)
                body = self.pdf_text(self.api('export', issued))
                self.assertIn('ORIGINAL FOR RECIPIENT', body)
                self.assertNotIn('TEST DOCUMENT', body)
                self.assertEqual(issued['result']['totals']['tax'], '1800')
                self.assertIn('DRAFT', self.pdf_text(self.api('export', draft)))

    def test_print_only_retrieves_verified_original_and_handles_spooler_results(self):
        from PySide6.QtPrintSupport import QPrinter
        from counter.native_print import print_original
        issued = self.api('finalize', self.draft())['record']
        original = self.store.archived_document(self.store.invoice(issued['id']))
        self.assertEqual(self.call('api/desktop-print', {'id': issued['id']})[0].status, 422)
        self.server.desktop_token = b'fixture-secret'
        response, content = self.call('api/desktop-print', {'id': issued['id']}, token='fixture-secret')
        self.assertEqual(response.status, 200)
        self.assertEqual(content, original.read_bytes())
        self.assertEqual(self.call('api/desktop-print', {'id': '../../'}, token='fixture-secret')[0].status, 422)
        with patch('counter.native_print.QPrinterInfo.availablePrinters', return_value=[]):
            with self.assertRaisesRegex(BillingError, 'no available printer'):
                print_original(content, 'Fixture')
        output = self.root / 'spooler.pdf'
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(str(output))
        with patch('counter.native_print.QPrintDialog') as dialog:
            dialog.return_value.exec.return_value = 0
            self.assertFalse(print_original(content, 'Fixture', printer=printer))
        self.assertFalse(output.exists())
        self.assertTrue(print_original(content, 'Fixture', printer=printer, show_dialog=False))
        pdf = QPdfDocument()
        try:
            self.assertEqual(pdf.load(str(output)), QPdfDocument.Error.None_)
            self.assertEqual(pdf.pageCount(), 1)
            self.assertAlmostEqual(pdf.pagePointSize(0).height(), 842, delta=1)
        finally:
            pdf.close()
        self.assertEqual(len(self.store.recent_invoices()), 1)

    def test_search_filing_and_privacy_preserve_the_canonical_original(self):
        entry = {**self.draft(), 'date': '2026-12-05', 'party': {**PARTY, 'name': 'Māyā / <Club>'}}
        issued = self.api('finalize', entry)['record']
        stored = self.store.invoice(issued['id'])
        named = self.billing.documents.pdf_path(stored, include_name=True)
        original = self.store.archived_document(stored)
        self.assertEqual(named.parent.name, '05 December 2026')
        self.assertTrue(named.name.endswith(' - Māyā Club.pdf'))
        for query in (issued['number'], 'māyā', '2026-12', '2026-12-05'):
            self.assertEqual(self.api('vault-search', {'query': query})[0]['id'], issued['id'])
        self.assertEqual(self.api('export', issued), named.read_bytes())
        named.write_bytes(b'conflicting local copy')
        self.assertEqual(self.call('api/export', issued)[0].status, 422)
        self.assertEqual(named.read_bytes(), b'conflicting local copy')
        self.assertTrue(original.read_bytes().startswith(b'%PDF-'))
        named.write_bytes(original.read_bytes())
        self.assertFalse(self.api('vault-customer-names', {'include': False})['customer_names'])
        self.assertFalse(named.exists())
        self.assertEqual(self.billing.documents.pdf_path(stored).read_bytes(), original.read_bytes())

    def test_hsn_suggestions_deduplicate_nonempty_codes(self):
        for description, hsn in (('One ball', '9506'), ('Another ball', '9506'), ('Racket', '9507')):
            self.store.save_product({**item(), 'description': description, 'hsn': hsn})
        rows = self.api('suggest', {'kind': 'products', 'field': 'hsn', 'query': '950'})
        self.assertEqual({row['hsn'] for row in rows}, {'9506', '9507'})
        self.assertEqual(len(rows), 2)

    def test_initial_preview_has_private_supplier_fields_separate_from_party(self):
        initial = self.api('initialize')
        self.assertEqual(initial['profile']['gstin'], PROFILE['gstin'])
        self.assertEqual(initial['record']['party']['gstin'], '')
        self.assertEqual(initial['preview']['pages'], 1)
        self.assertTrue(self.store.setting(TEST_SETTING))

    def test_system_theme_persists_and_startup_brand_is_html_escaped(self):
        self.api('theme', {'theme': 'system'})
        self.assertEqual(self.api('initialize')['theme'], 'system')
        self.assertEqual(self.call('api/theme', {'theme': 'invalid'})[0].status, 422)
        self.store.save_profile({**PROFILE, 'name': 'Example "Shop" <Store> & Co.'})
        self.billing.edition = {**self.billing.edition, 'productName': 'Example "App" <Edition> & Co.'}
        shell = self.root / 'index.html'
        shell.write_text('<meta name="counter-brand" content="__COUNTER_BRAND__">', encoding='utf-8')
        with patch('counter.web.DIST', self.root):
            response, content = self.call('', method='GET')
        self.assertEqual(response.status, 200)
        self.assertIn(b'Example &quot;App&quot; &lt;Edition&gt; &amp; Co.', content)
        self.assertNotIn(b'Store', content)

    def test_mixed_rates_and_6000_rounding(self):
        expected = dict(gross='200000', taxable='179984', tax='20016', cgst='10008', sgst='10008', igst=None)
        self.assertEqual(self.api('validate', self.draft())['totals'], expected)
        draft = self.draft()
        draft['items'] = [item('3', '1000'), item('3', '1000', 18)]
        result = self.api('validate', draft)
        expected.update(gross='600000', taxable='539951', tax='60049', cgst='30025', sgst='30024')
        self.assertEqual(result['totals'], expected)
        for group in result['groups']:
            self.assertEqual(int(group['tax']), int(group['cgst']) + int(group['sgst']))
            self.assertEqual(int(group['gross']), int(group['taxable']) + int(group['tax']))

    def test_edit_delete_and_interstate_preview(self):
        from base64 import b64decode
        draft = self.draft()
        draft['items'][0] = self.api('item', item('2', '700', 18))['item']
        del draft['items'][1]
        draft['supply'] = '33'
        preview = self.api('preview', {'record': draft, 'page': 30})
        self.assertEqual(preview['page'], 0)
        self.assertEqual([group['rate'] for group in preview['result']['groups']], [18])
        self.assertIsNone(preview['result']['totals']['cgst'])
        self.assertEqual(preview['result']['totals']['tax'], preview['result']['totals']['igst'])
        self.assertFalse(QImage.fromData(b64decode(preview['image'])).isNull())
        pdf = self.pdf_text(self.api('export', draft))
        self.assertNotIn('5%', pdf)
        self.assertIn('18%', pdf)
        self.assertIn('Total', pdf)

    def test_autosave_recovers_pending_entry_and_rejects_stale_revision(self):
        draft = self.draft()
        draft['entry'] = {'description': 'Partially entered product'}
        self.api('save', draft)
        with contextlib.closing(open_test_store(self.root, seed_private=False)) as reopened:
            recovery = Billing(reopened).initialize()['record']
        self.assertEqual(recovery['entry']['description'], draft['entry']['description'])
        self.assertEqual(recovery['items'], draft['items'])
        response, _ = self.call('api/save', {**draft, 'revision': 0, 'base_revision': 0})
        self.assertEqual(response.status, 422)

    def test_customer_and_product_persistence(self):
        customer = self.api('customer-save', {'value': PARTY})['id']
        result = self.api('product-save', {'value': item()})['id']
        with contextlib.closing(open_test_store(self.root, seed_private=False)) as reopened:
            self.assertEqual(reopened.customers(), [(customer, PARTY)])
            self.assertEqual(reopened.products(), [(result, item(quantity='1'))])

    def test_new_invoice_recovers_after_reload_and_quantity_increment_preserves_decimal(self):
        issued = self.api('finalize', self.draft())['record']
        blank = self.api('new')
        self.assertNotEqual(blank['id'], issued['id'])
        self.assertEqual(self.api('initialize')['record']['id'], blank['id'])
        change = self.api('item-increment', item(quantity='1.125'))['item']
        self.assertEqual(change['quantity'], '2.125')
        self.assertEqual(self.call('api/item-increment', item(quantity='999999'))[0].status, 422)

    def test_export_finalize_duplicate_and_open_record(self):
        draft = self.draft()
        self.api('save', draft)
        self.assertIn('DRAFT', self.pdf_text(self.api('export', draft)))
        original = self.api('finalize', draft)['record']
        duplicate = self.api('finalize', draft)['record']
        self.assertEqual(original['number'], duplicate['number'])
        self.assertEqual(original['document']['status'], 'ready')
        self.assertTrue(original['number'].startswith('TST/'))
        self.assertEqual(len(self.api('records')['issued']), 1)
        actual = self.api('record', {'id': original['id'], 'issued': True})
        self.assertEqual(actual, original)
        content = self.api('export', actual)
        pdf = self.pdf_text(content)
        self.assertIn('Original Copy', pdf)
        self.assertIn('TEST DOCUMENT', pdf)
        self.assertIn('1,799.84', pdf)
        self.assertEqual(content, (self.root / actual['document']['location']).read_bytes())

    def test_backup_verify_restore_and_validate_synthetic_only(self):
        draft = self.draft()
        self.api('save', draft)
        name = self.api('backup')['name']
        self.assertEqual(self.api('verify-backup', {'name': name})['name'], name)
        self.api('save', {**draft, 'revision': 2, 'items': []})
        restored = self.api('restore', {'name': name})
        self.assertEqual(restored['record']['items'], draft['items'])
        self.assertEqual(restored['record']['revision'], 1)
        self.assertEqual(len(list(self.billing.recovery.iterdir())), 1)
        self.assertEqual(self.call('api/restore', {'name': '../bad'})[0].status, 422)

    def test_existing_schema_compatibility_with_production_write_protection(self):
        old_root = self.root.parent / 'old'
        with contextlib.closing(Store(old_root)) as original:
            original.save_profile(PROFILE)
            original.save_draft(self.draft())
        with self.assertRaisesRegex(BillingError, 'different store environment'):
            open_test_store(old_root)
        with contextlib.closing(Store(old_root)) as compatible:
            self.assertEqual(len(compatible.initial_draft()['items']), 2)
            self.assertIsNone(compatible.setting(TEST_SETTING))

    def test_exact_money_transport_above_javascript_safe_integer(self):
        draft = self.draft()
        draft['items'] = [item('999999', '99999999', 18)] * 30
        result = self.api('validate', draft)
        self.assertGreater(int(result['totals']['gross']), 2**53)
        self.assertEqual(int(result['totals']['gross']), sum(map(int, result['lines'])))

    def test_explicit_tax_type_preserves_inclusive_totals_and_guards_issuance(self):
        draft = {**self.draft(), 'tax_type': 'interstate'}
        self.api('save', draft)
        self.assertEqual(self.api('initialize')['record']['tax_type'], 'interstate')
        preview = self.api('preview', {'record': draft, 'page': 0})['result']['totals']
        self.assertEqual((preview['gross'], preview['taxable'], preview['cgst']), ('200000', '179984', '10008'))
        self.assertIsNone(preview['igst'])
        response, failure = self.call('api/finalize', {**draft, 'saved_revision': draft['revision']})
        self.assertEqual(response.status, 422)
        self.assertIn('Select CGST + SGST', failure['error'])
        self.assertIsNone(self.store.invoice(draft['id']))
        updated = {**draft, 'revision': 2, 'supply': '33', 'tax_type': None}
        interstate = self.api('preview', {'record': updated, 'page': 0})['result']['totals']
        self.assertEqual(self.api('validate', updated)['totals'], interstate)
        issued = self.api('finalize', updated)['record']
        self.assertEqual(issued['tax_type'], 'interstate')
        self.assertEqual(issued['result']['totals'], interstate)
        self.assertIn('IGST', self.pdf_text(self.api('export', issued)))

    def test_book_uses_invoice_dates_and_keeps_financial_year_numbering(self):
        december = self.api('finalize', {**self.draft(), 'date': '2025-12-02'})['record']
        self.api('preferences-save', {'supply': '37', 'auto_pdf': False})
        self.api('numbering-save', {'year': 2026, 'initial': 101, 'prefix': '', 'padding': 5,
                                    'revision': 0, 'confirmed': True})
        january = self.api('finalize', {**self.draft(), 'date': '2026-01-01'})['record']
        april = self.api('finalize', {**self.draft(), 'date': '2026-04-01'})['record']
        self.api('save', {**self.draft(), 'date': '2024-08-19'})
        overview = self.api('book-year', {'year': 2025})
        self.assertEqual(overview['years'], [2026, 2025, 2024])
        self.assertEqual(len(overview['months']), 12)
        self.assertEqual([month['count'] for month in overview['months']], [0] * 11 + [1])
        monthly = self.api('book-month', {'year': 2025, 'month': 12})
        self.assertEqual(monthly['days'][0]['date'], '2025-12-02')
        self.assertEqual(monthly['days'][0]['records'][0]['number'], december['number'])
        self.assertEqual(december['year'], january['year'])
        self.assertNotEqual(january['year'], april['year'])
        self.assertTrue(january['number'].endswith('/00002'))
        self.assertTrue(april['number'].endswith('/00101'))

    def test_book_combines_filters_and_distinguishes_invalid_gstin(self):
        date = '2026-12-02'
        def save_issued(supply, gstin):
            draft = {**self.draft(), 'date': date, 'supply': supply,
                     'party': {**PARTY, 'gstin': gstin, 'mobile': '+91 99999-00000'}}
            return self.api('finalize', draft)['record']

        retail = save_issued('37', '')
        business = save_issued('33', '33BBBBB1111B1Z0')
        save_issued('37', '37BBBBB1111B1Z0')
        invalid = {**self.draft(), 'date': '2026-12-03', 'party': {**PARTY, 'gstin': 'INVALID'}}
        self.api('save', invalid)
        def filtered(**filters):
            return self.api('book-month', {'year': 2026, 'month': 12, 'filters': filters})

        for record, kind, customer in ((business, 'interstate', 'b2b'), (retail, 'intrastate', 'b2c')):
            result = filtered(tax_type=kind, customer=customer, rate='18', query='9999900000', status='issued', **{'from': date, 'to': date})
            self.assertEqual((result['monthly']['count'], result['filtered']['count']), (3, 1))
            self.assertEqual(result['days'][0]['records'][0]['id'], record['id'])
        invalid_result = filtered(status='draft')
        self.assertEqual(invalid_result['days'][0]['records'][0]['customer'], 'invalid')
        self.assertEqual(filtered(status='draft', customer='b2c')['count'], 0)
        self.assertEqual(filtered(tax_type='interstate', customer='b2b', rate='5')['count'], 1)

    def test_book_sums_mixed_rate_snapshots_and_excludes_drafts_and_voids(self):
        draft = {**self.draft(), 'date': '2026-12-02'}
        self.api('finalize', draft)
        self.api('finalize', {**self.draft(), 'date': '2026-12-03', 'supply': '33'})
        voided = self.api('finalize', {**self.draft(), 'date': '2026-12-03'})['record']
        self.api('book-void', {'id': voided['id'], 'reason': 'Synthetic correction'})
        self.api('save', {**self.draft(), 'date': '2026-12-04'})
        report = self.api('book-month', {'year': 2026, 'month': 12})
        five, eighteen, total = report['gst']
        self.assertEqual((five['lines'], five['gross'], five['taxable'], five['tax']), (2, '200000', '190476', '9524'))
        self.assertEqual((eighteen['lines'], eighteen['gross'], eighteen['taxable'], eighteen['tax']), (2, '200000', '169492', '30508'))
        self.assertEqual((total['lines'], total['gross'], total['cgst'], total['sgst'], total['igst']),
                         (4, '400000', '10008', '10008', '20016'))
        self.assertEqual((report['count'], report['monthly']['count'], report['monthly']['tax']), (4, 2, '40032'))
        self.assertEqual([day['date'] for day in report['days']], ['2026-12-04', '2026-12-03', '2026-12-02'])

    def test_book_draft_crud_and_correction_do_not_change_original(self):
        original = self.api('finalize', self.draft())['record']
        key = original['id']
        pdf = self.api('export', original)
        correction = self.api('book-duplicate', {'id': key, 'correction': True})
        self.assertEqual(correction['correction_of'], key)
        self.assertNotEqual(correction['id'], key)
        self.assertEqual(self.api('record', {'id': correction['id'], 'issued': False})['correction_of'], key)
        self.assertEqual(self.api('record', {'id': key, 'issued': True, 'activate': False}), original)
        self.assertEqual(self.store.setting('active_draft'), correction['id'])
        revised = {**correction, 'revision': 1, 'party': {**PARTY, 'name': 'Corrected synthetic customer'}}
        self.api('save', revised)
        self.assertEqual(self.call('api/book-delete-draft', {'id': correction['id'], 'revision': 0})[0].status, 422)
        issued = self.api('finalize', revised)['record']
        self.assertEqual(issued['correction_of'], key)
        self.assertNotEqual(issued['number'], original['number'])
        duplicate = self.api('book-duplicate', {'id': key})
        self.assertNotIn('correction_of', duplicate)
        self.api('book-delete-draft', {'id': duplicate['id'], 'revision': 0})
        self.assertIsNone(self.store.get_draft(duplicate['id']))
        self.assertEqual(self.call('api/book-delete-draft', {'id': key, 'revision': 0})[0].status, 422)
        self.assertEqual(self.call('api/book-void', {'id': key, 'reason': ' '})[0].status, 422)
        self.api('book-void', {'id': key, 'reason': 'Synthetic void recorded'})
        self.api('book-void', {'id': key, 'reason': 'Synthetic void recorded'})
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM audit WHERE event='invoice.test-voided'").fetchone()[0], 1)
        self.assertEqual(self.api('record', {'id': key, 'issued': True}), original)
        self.assertEqual(self.api('export', original), pdf)

    def test_catalog_memory_uses_idempotent_issuance_and_preserves_standard_prices(self):
        product = {**item(price='400'), 'aliases': 'training sphere'}
        product_id = self.api('catalog-save', {'kind': 'products', 'value': product})['id']
        self.assertEqual(self.api('suggest', {'kind': 'products', 'field': 'description', 'query': 'training'})[0]['id'], product_id)
        party = {**PARTY, 'mobile': '99999 00000'}
        draft = {**self.draft(), 'party': party, 'items': [item(price='275')]}
        original = self.api('finalize', draft)['record']
        self.assertEqual(self.api('finalize', draft)['record'], original)
        lookup = self.api('suggest', {'kind': 'products', 'field': 'description', 'query': ''})[0]
        self.assertEqual((lookup['id'], lookup['price'], lookup['last_price'], lookup['usage']), (product_id, '400', '275', 1))
        second = {**self.draft(), 'party': {**party, 'mobile': '9999900000'},
                  'items': [{**item(price='275'), 'unit': 'box'}]}
        self.api('finalize', second)
        directory = self.api('catalog', {'kind': 'customers'})
        self.assertEqual(len(directory), 1)
        self.assertEqual(len(directory[0]['history']), 2)
        self.assertEqual(len(self.api('catalog', {'kind': 'products'})), 2)
        self.api('catalog-archive', {'kind': 'products', 'id': product_id, 'archived': True})
        self.assertEqual(self.api('suggest', {'kind': 'products', 'field': 'description', 'query': 'training'}), [])

    def test_phase05g_refresh_rates_and_workbook_alignment(self):
        draft = {**self.draft(), 'date': '2026-12-02'}
        self.api('save', draft)
        before = self.store.get_draft(draft['id'])
        result = self.api('refresh-state')
        self.assertEqual(result['profile'], PROFILE)
        self.assertNotIn('record', result)
        self.assertEqual(self.store.get_draft(draft['id']), before)
        issued = self.api('finalize', draft)['record']
        self.assertEqual(self.api('finalize', draft)['record'], issued)
        number = self.api('numbering', {'year': 2026, 'date': draft['date']})
        blank = self.api('new')
        self.assertEqual(blank['items'], [])
        self.assertFalse(any(blank['party'].values()))
        self.assertEqual(self.api('numbering', {'year': 2026, 'date': draft['date']}), number)
        single = {**self.draft(), 'date': '2026-12-02', 'items': [item(rate=18)]}
        second = self.api('finalize', single)['record']
        month = self.api('book-month', {'year': 2026, 'month': 12, 'filters': {}})
        records = {row['id']: row for day in month['days'] for row in day['records']}
        self.assertEqual(records[issued['id']]['rates'], [5, 18])
        self.assertEqual(records[second['id']]['rates'], [18])
        self.store.save_profile({**PROFILE, 'name': 'Example Future Supplier'})
        raw = self.api('book-xlsx', {'scope': 'invoice', 'id': issued['id']})
        ns = {'s': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
        with ZipFile(BytesIO(raw)) as book:
            strings = book.read('xl/sharedStrings.xml')
            self.assertIn(PROFILE['name'].encode(), strings)
            self.assertNotIn(b'Example Future Supplier', strings)
            self.assertIn(b'Development records', strings)
            styles = ElementTree.fromstring(book.read('xl/styles.xml')).find('s:cellXfs', ns)
            numeric = 0
            for path in book.namelist():
                if not path.startswith('xl/worksheets/sheet') or not path.endswith('.xml'):
                    continue
                sheet = ElementTree.fromstring(book.read(path))
                for row in sheet.findall('.//s:row', ns):
                    index = int(row.attrib['r'])
                    if index not in (5, 6, 8) and index < 9:
                        continue
                    for cell in row.findall('s:c', ns):
                        alignment = styles[int(cell.get('s', '0'))].find('s:alignment', ns)
                        self.assertIsNotNone(alignment, (path, cell.get('r')))
                        self.assertEqual(alignment.get('horizontal'), 'center' if index in (5, 8) else 'left')
                        self.assertEqual(alignment.get('vertical'), 'center')
                        if index >= 9 and cell.get('t') is None and cell.find('s:v', ns) is not None:
                            numeric += 1
                self.assertIsNotNone(sheet.find('s:autoFilter', ns))
                self.assertIsNotNone(sheet.find('.//s:pane', ns))
            self.assertGreater(numeric, 0)

    def test_reports_and_xlsx_use_saved_tax_totals_and_literal_text(self):
        draft = {**self.draft(), 'date': '2026-12-02', 'party': {**PARTY, 'name': '=2+3'}}
        original = self.api('finalize', draft)['record']
        report = self.api('reports', {'date': '2026-12-02', 'period': 'financial'})
        self.assertEqual((report['from'], report['to']), ('2026-04-01', '2027-03-31'))
        self.assertEqual(report['totals']['gross'], original['result']['totals']['gross'])
        self.assertEqual(report['gst'][-1]['tax'], original['result']['totals']['tax'])
        response, file = self.call('api/book-xlsx', {'year': 2026, 'month': 12, 'filters': {'rate': '18'}})
        self.assertEqual(response.status, 200)
        self.assertIn('.xlsx', response.getheader('Content-Disposition'))
        ns = {'s': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
        with ZipFile(BytesIO(file)) as book:
            meta = ElementTree.fromstring(book.read('xl/workbook.xml'))
            self.assertEqual(len(meta.findall('.//s:sheet', ns)), 10)
            self.assertIn(b'=2+3', book.read('xl/sharedStrings.xml'))
            def cell(sheet, ref):
                root = ElementTree.fromstring(book.read(f'xl/worksheets/sheet{sheet}.xml'))
                return root.find(f".//s:c[@r='{ref}']/s:v", ns).text
            self.assertEqual(cell(2, 'I9'), '2000')
            self.assertEqual(cell(6, 'D9'), '1000')
            self.assertEqual(cell(7, 'D9'), '1000')
            self.assertEqual(cell(10, 'B9'), '1')
            self.assertTrue(cell(2, 'A9').isdigit())
            self.assertNotIn(b'<f>', book.read('xl/worksheets/sheet2.xml'))

    def test_vault_automatic_and_secondary_copies_are_verified_and_restorable(self):
        secondary = self.root.parent / 'secondary'
        secondary.mkdir()
        self.api('vault-secondary', {'folder': str(secondary)})
        self.billing.vault.tick()
        status = self.api('vault')
        self.assertTrue(status['healthy'])
        self.assertEqual(status['last']['copies'], 2)
        name = status['last']['name']
        self.assertEqual(self.api('verify-backup', {'name': name})['name'], name)
        mirror = next((secondary / 'COUNTER-037-backups' / 'automatic').iterdir())
        self.assertTrue(Store.validate_backup(mirror)['files'])
        self.api('restore', {'name': name})
        self.assertTrue(list(self.billing.recovery.iterdir()))

    def test_v06_address_policy_keeps_multiline_drafts_and_blocks_unprintable_issuance(self):
        draft = {**self.draft(), 'party': {**PARTY, 'address': '  4 Sample Road\r\nSector Two  '}}
        self.api('save', draft)
        self.assertEqual(self.store.get_draft(draft['id'])['party']['address'], '4 Sample Road\nSector Two')
        self.assertIsNone(self.api('preview', {'record': draft, 'page': 0})['address_warning'])
        overflow = {**draft, 'revision': 2, 'party': {**PARTY, 'address': '\n'.join(['Long locality line'] * 8)}}
        self.api('save', overflow)
        self.assertIn('approved invoice area', self.api('preview', {'record': overflow, 'page': 0})['address_warning'])
        for endpoint in ('validate', 'finalize', 'export'):
            self.assertEqual(self.call('api/' + endpoint, {**overflow, 'saved_revision': 2})[0].status, 422)
        self.assertIsNone(self.store.invoice(draft['id']))

    def test_v06_mobile_identity_equivalence_without_automatic_merge(self):
        def save(name, number):
            return self.call('api/catalog-save', {'kind': 'customers', 'value': {**PARTY, 'name': name, 'mobile': number}})

        self.assertEqual(save('Sample Buyer', '09999900000')[0].status, 200)
        self.assertEqual(save('Sample Buyer', '+91 99999-00000')[0].status, 422)
        self.assertEqual(save('Sample Buyer', '99999 00000')[0].status, 422)
        self.assertEqual(save('Sample Buyer Two', '9999900000')[0].status, 200)
        self.assertEqual(save('Sample Buyer', '+1 (202) 555-0137')[0].status, 200)
        self.assertEqual(save('Bad Buyer', '+00 12345')[0].status, 422)
        rows = self.api('catalog', {'kind': 'customers'})
        self.assertEqual(len(rows), 3)
        self.assertEqual(sum(row['possible_duplicate'] for row in rows), 2)
        self.assertEqual(len(self.api('suggest', {'kind': 'customers', 'field': 'mobile', 'query': '+919999900000'})), 2)
        self.api('finalize', {**self.draft(), 'party': {**PARTY, 'name': 'Sample Buyer', 'mobile': '+91 99999-00000'}})
        rows = self.api('catalog', {'kind': 'customers'})
        self.assertEqual(sorted(row['total'] for row in rows), ['0', '0', '200000'])
        buyer = next(row for row in rows if row['total'] == '200000')
        self.api('catalog-save', {'kind': 'customers', 'id': buyer['id'],
                                  'value': {**buyer, 'name': 'Example Renamed Buyer'}})
        found = next(row for row in self.api('catalog', {'kind': 'customers'}) if row['id'] == buyer['id'])
        self.assertEqual(found['total'], '200000')
        self.assertEqual(found['history'], buyer['history'])

    def test_v06_saved_pdf_uses_the_archive_and_can_recover_missing_pages(self):
        draft = {**self.draft(), 'items': [item()] * 31}
        issued = self.api('finalize', draft)['record']
        key = issued['id']
        original = self.api('export', issued)
        self.assertIn(issued['number'], self.pdf_text(original))
        page = self.api('book-document', {'id': key, 'page': 1})
        self.assertEqual(page['page'], 1)
        self.assertGreater(page['pages'], 1)
        archive = self.root / issued['document']['location']
        archive.unlink()
        self.assertTrue(self.api('book-document', {'id': key, 'page': 0})['missing'])
        self.assertEqual(self.api('book-document', {'id': key, 'page': 0, 'recover': True})['pages'], page['pages'])
        self.assertEqual(self.store.invoice(key)['number'], issued['number'])
        archive.write_bytes(b'test corrupt file')
        response, problem = self.call('api/book-document', {'id': key, 'page': 0, 'recover': True})
        self.assertEqual(response.status, 422)
        self.assertIn('checksum', problem['error'])
        self.assertEqual(archive.read_bytes(), b'test corrupt file')

    def test_v06_xlsx_scope_includes_records_beyond_the_first_page_and_crosses_months(self):
        month, year = 11, 2026
        for _ in range(52):
            draft = self.draft()
            self.store.finalize({**draft, 'date': '2026-11-30'})
        december = self.store.finalize({**self.draft(), 'date': '2026-12-01'})
        params = {'year': year, 'month': month}
        self.assertEqual(self.api('book-month', {**params, 'page': 2})['days'][0]['issued_count'], 52)
        cases = [({}, 52, 'November 2026 - Monthly Sales.xlsx', 10),
                 ({'scope': 'daily', 'filters': {'from': '2026-11-30', 'to': '2026-11-30'}}, 52,
                  '30 November 2026 - Daily Sales.xlsx', 10),
                 ({'scope': 'range', 'filters': {'from': '2026-11-30', 'to': '2026-12-01'}}, 53,
                  '2026-11-30 to 2026-12-01 - Sales.xlsx', 10),
                 ({'scope': 'filtered', 'filters': {'rate': '18'}}, 52, 'November 2026 - Monthly Sales - Filtered ', 10),
                 ({'scope': 'invoice', 'id': december['id']}, 1,
                  "Invoice-" + december['number'].replace('/', '_') + ' - 01 December 2026.xlsx', 3)]
        ns = {'s': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
        for scope, invoice_count, name, sheets in cases:
            with self.subTest(name=name):
                response, data = self.call('api/book-xlsx', {**params, **scope, 'page': 1})
                self.assertEqual(response.status, 200)
                self.assertEqual(int(response.getheader('Content-Length')), len(data))
                self.assertEqual(response.getheader('Content-Type'), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
                self.assertIn(name, response.getheader('Content-Disposition'))
                with ZipFile(BytesIO(data)) as book:
                    self.assertIsNone(book.testzip())
                    meta = ElementTree.fromstring(book.read('xl/workbook.xml'))
                    self.assertEqual(len(meta.findall('.//s:sheet', ns)), sheets)
                    register = ElementTree.fromstring(book.read(f'xl/worksheets/sheet{2 if sheets == 10 else 1}.xml'))
                    self.assertEqual(len([row for row in register.findall('.//s:row', ns) if int(row.attrib['r']) >= 9]), invoice_count)

    def test_v06_vault_secondary_failure_and_restore_missing_original(self):
        invoice = self.api('finalize', self.draft())['record']
        archive = self.root / invoice['document']['location']
        original = archive.read_bytes()
        backup = self.api('vault-backup')['name']
        secondary = self.root.parent / 'secondary-failure'
        secondary.mkdir()
        self.api('vault-secondary', {'folder': str(secondary)})
        secondary.rmdir()
        response, issue = self.call('api/vault-backup')
        self.assertEqual(response.status, 422)
        self.assertIn('Primary copy was saved', issue['error'])
        self.assertEqual(self.api('vault')['last']['name'], backup)
        archive.unlink()
        self.api('restore', {'name': backup})
        self.assertEqual(archive.read_bytes(), original)
        self.assertEqual(self.api('record', {'id': invoice['id'], 'issued': True, 'activate': False}), invoice)
        safety = next(self.billing.recovery.iterdir())
        self.assertTrue(Store.validate_backup(safety))

    def test_v06_settings_persist_and_historic_profile_is_unchanged(self):
        invoice = self.api('finalize', self.draft())['record']
        archived = self.api('export', invoice)
        self.api('profile', {**PROFILE, 'name': 'Example Updated Supplier', 'phone': '12345-67890',
                             'bank': 'Example Updated Bank', 'terms': 'Example updated terms'})
        self.api('theme', {'theme': 'dark'})
        self.api('preferences-save', {'supply': '33', 'auto_pdf': False, 'start_number': 1})
        with contextlib.closing(open_test_store(self.root, seed_private=False)) as reopened:
            bridge = Billing(reopened)
            self.assertEqual(bridge.initialize()['theme'], 'dark')
            self.assertEqual(bridge.new()['supply'], '33')
            self.assertFalse(bridge.preferences()['auto_pdf'])
            self.assertEqual(reopened.profile()['name'], 'Example Updated Supplier')
            self.assertEqual(reopened.invoice(invoice['id'])['profile'], PROFILE)
            self.assertEqual(bridge.export(invoice)[0], archived)
