"""Verify the Phase 02 Desktop Link boundary against isolated test state."""
from contextlib import closing
import base64
from datetime import datetime, timezone
from hashlib import sha256
import json
from zipfile import ZipFile
from io import BytesIO
from threading import Thread
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric import ec
from PySide6.QtGui import QGuiApplication
from PySide6.QtPdf import QPdfDocument

from counter.domain import TEMPLATE, VERSION, amount_words, final_values, new_draft
from counter.fonts import load_fonts
from counter.operating import CANDIDATE
from counter.sales import reports, workbook
from counter.web import Billing, open_environment, wire_result
from mobile.phase00.key_link import PROFILE
from mobile.phase01a.desktop import ZERO, encode, tls_endpoint
from mobile.phase01a.verify_desktop import WitnessAcceptance
from pathlib import Path
import socket
import tempfile
import unittest
from urllib.parse import parse_qs, urlsplit

from counter.domain import BillingError
from counter.mobile_link import MobileLink
from mobile.phase01a.verify_desktop import WitnessAcceptance


class PrivateControls(unittest.TestCase):
    def test_pairing_only_on_selected_interface_and_persist_pause_revoke(self):
        with tempfile.TemporaryDirectory(prefix='counter-phase02-') as directory:
            root = Path(directory).resolve() / 'witness'
            with MobileLink(root, lab=True) as link:
                self.assertEqual(link.status()['status'], 'stopped')
                with self.assertRaises(BillingError):
                    link.action('link-connect', {'address': '0.0.0.0'})
                connection = link.action('link-connect', {'address': '127.0.0.1'})
                self.assertEqual(connection['status'], 'pairing')
                qr = link.action('link-code', {})
                self.assertEqual(set(parse_qs(urlsplit(qr['code']).query)), {'host', 'port', 'pin', 'token'})
                self.assertEqual(link.server.server_address[0], '127.0.0.1')
            with MobileLink(root, lab=True) as link:
                self.assertEqual(link.status()['status'], 'pairing')
                port = link.server.server_port
                link.action('link-disconnect', {})
                with self.assertRaises(OSError):
                    socket.create_connection(('127.0.0.1', port), timeout=1)
                link.action('link-connect', {'address': '127.0.0.1'})
                with self.assertRaises(BillingError):
                    link.action('link-revoke', {})
                link.action('link-revoke', {'confirmed': True})
            with MobileLink(root, lab=True) as link:
                self.assertEqual(link.status()['status'], 'revoked')
                with self.assertRaises(BillingError):
                    link.action('link-connect', {'address': '127.0.0.1'})
                with closing(link.witness.connect()) as db:
                    with self.assertRaises(Exception) as rejected:
                        db.execute("INSERT INTO enrollment VALUES(1,'epoch',X'01','digest')")
                    self.assertIn('explicit recovery', str(rejected.exception))

class FinancialPipeline(unittest.TestCase):
    signed = WitnessAcceptance.signed
    enroll = WitnessAcceptance.enroll

    @classmethod
    def setUpClass(cls):
        cls.application = QGuiApplication.instance() or QGuiApplication([])
        load_fonts(cls.application)

    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='counter-phase02-pipeline-')
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        self.store = open_environment(root / 'store', CANDIDATE, create=True)
        self.addCleanup(self.store.close)
        self.store.save_profile(PROFILE)
        self.link = MobileLink(root / 'witness', lab=True)
        self.addCleanup(self.link.close)
        self.witness = self.link.witness
        self.clock = datetime(2027, 3, 31, 18, 29, tzinfo=timezone.utc)
        self.witness.clock = lambda: self.clock
        self.witness.rotate_pairing_code()
        self.token = self.witness.secret
        self.server = tls_endpoint(self.witness, '127.0.0.1', 0)
        Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.billing = Billing(self.store, root / 'COUNTER-037 Data', mobile_link=self.link)
        self.device = ec.generate_private_key(ec.SECP256R1())
        self.epoch = str(uuid4())
        self.events = []

    def payload(self, ack=0):
        return dict(epoch=self.epoch, nonce=str(uuid4()), billing=2, cursor=len(self.events),
                    head=self.events[-1]['digest'] if self.events else ZERO, ack=ack,
                    ackDigest=self.events[ack - 1]['digest'] if ack else ZERO, events=self.events[ack:])

    def invoice(self, source, number, date, supply='37'):
        draft = new_draft(supply)
        draft.update(date=date, party={'name': 'Example customer', 'address': '1 Example Street'}, items=[
            dict(description='Example ball', hsn='9506', quantity='2.375', unit='Nos', list_price='125', price='118', rate=18),
            dict(description='Example training cone', hsn='9506', quantity='1.5', unit='Nos', price='105', rate=5)])
        if source == 'desktop':
            self.store.save_draft(draft)
            draft = self.store.get_draft(draft['id'])
            self.assertTrue(self.billing.finalize({**draft, 'saved_revision': draft['revision']})['pending'])
            _, reply = self.signed('exchange', self.payload(len(self.events)))
            self.assertEqual(reply['requests'][0]['id'], draft['id'])
            _, legacy = self.signed('exchange', {**self.payload(len(self.events)), 'billing': 1})
            self.assertEqual(legacy['requests'], [])
        draft, profile, totals = final_values(draft, PROFILE)
        return dict(id=draft['id'], year=2026 if date.startswith('2027-03') else 2027, cursor=len(self.events)+1,
                    previous=self.events[-1]['digest'] if self.events else ZERO, ordinal=number,
                    date=date, issuedAt=self.clock.isoformat(), draft=draft, profile=profile, result=wire_result(totals),
                    synthetic=True, source=source, number=str(number).zfill(3), billing=2,
                    calculationVersion=VERSION, templateVersion=TEMPLATE,
                    words=amount_words(totals['totals']['gross']), grossPaise=str(totals['totals']['gross']),
                    taxPaise=str(totals['totals']['tax']))

    def append(self, receipt):
        body = encode(receipt).decode('ascii')
        self.events.append(dict(record=body, digest=sha256(body.encode()).hexdigest()))

    def test_phone_proposal_and_legacy_receipts_are_distinct_from_financial_sync(self):
        self.assertEqual(self.enroll()[0], 200)
        self.link.start('127.0.0.1')
        self.assertEqual(self.billing.action('numbering', {'date': '2027-03-31'})['next'], [])
        key = str(uuid4())
        self.append(dict(cursor=1, id=key, previous=ZERO, year=2026, number='001', ordinal=1,
                         date='2027-03-31', issuedAt=self.clock.isoformat(), source='phone',
                         synthetic=True, grossPaise=11800, taxPaise=1800,
                         product='Example product 1', customer='Example customer 1'))
        self.assertEqual(self.signed('exchange', {**self.payload(), 'authorityNext': {'day': '2027-03-31', 'ordinal': 2}})[0], 200)
        self.assertEqual(self.billing.action('numbering', {'date': '2027-03-31'})['next'], ['002'])
        self.link.start('127.0.0.1')
        self.assertEqual(self.billing.action('numbering', {'date': '2027-03-31'})['next'], [])
        self.assertEqual(self.billing.action('link-status', {})['status'], 'waiting')
        self.assertEqual(self.signed('exchange', {**self.payload(1), 'authorityNext': {'day': '2027-03-31', 'ordinal': 2}})[0], 200)
        self.assertEqual(self.billing.action('numbering', {'date': '2027-03-31'})['next'], ['002'])
        self.assertFalse(self.link.fresh_exchange('2099-01-01T00:00:00+00:00', 20))
        self.assertEqual(self.billing.action('link-status', {})['witnessed'], 1)
        self.assertEqual(self.billing.action('link-status', {})['financialImported'], 0)
        self.assertIsNone(self.store.invoice(key))
        self.assertEqual(self.signed('exchange', {**self.payload(1), 'authorityNext': {'day': '2027-03-31', 'ordinal': 4}})[0], 200)
        self.assertEqual(self.billing.action('numbering', {'date': '2027-03-31'})['next'], [])
        self.clock = datetime(2027, 3, 31, 18, 31, tzinfo=timezone.utc)
        self.assertEqual(self.signed('exchange', {**self.payload(1), 'authorityNext': {'day': '2027-04-01', 'ordinal': 1}})[0], 200)
        self.assertEqual(self.billing.action('numbering', {'date': '2027-04-01'})['next'], ['001'])
        self.assertEqual(self.billing.action('numbering', {'date': '2027-03-31'})['next'], [])
        phone = self.invoice('phone', 1, '2027-04-01')
        self.append(phone)
        self.assertEqual(self.signed('exchange', self.payload(1))[0], 200)
        waiting = self.billing.action('link-status', {})
        self.assertEqual((waiting['financialReceived'], waiting['pendingImports'], waiting['originalsArchived']), (1, 1, 0))
        self.link.drain(self.billing)
        done = self.billing.action('link-status', {})
        self.assertEqual((done['witnessed'], done['financialImported'], done['originalsArchived']), (2, 1, 1))
        self.assertEqual(self.billing.action('numbering', {'date': '2027-04-01'})['next'], [])
        self.link.close()
        self.assertEqual(self.billing.action('numbering', {'date': '2027-04-01'})['next'], [])

    def test_expired_desktop_request_is_visible_but_not_dispatched(self):
        self.assertEqual(self.enroll()[0], 200)
        receipt = self.invoice('desktop', 1, '2027-03-31')
        key = receipt['id']
        self.assertEqual(self.billing.action('issuance-status', {'id': key}), {'pending': True})
        self.clock = datetime(2027, 3, 31, 18, 31, tzinfo=timezone.utc)
        self.assertEqual(self.billing.action('issuance-status', {'id': key}),
                         {'pending': True, 'expired': True})
        self.assertEqual(self.signed('exchange', self.payload())[1]['requests'], [])
        self.assertIsNotNone(self.store.get_draft(key))
        self.assertIsNone(self.store.invoice(key))

    def test_windows_draft_offline_rollover_exact_pdf_and_reporting(self):
        self.assertEqual(self.enroll()[0], 200)
        desktop = self.invoice('desktop', 1, '2027-03-31')
        key = desktop['id']
        request = {**desktop['draft'], 'saved_revision': desktop['draft']['revision']}
        self.assertIsNone(self.store.invoice(key))
        self.assertEqual(self.billing.action('issuance-status', {'id': key}), {'pending': True})
        self.assertEqual(self.billing.finalize(request), {'pending': True, 'request': key})
        self.assertEqual(self.billing.action('save', desktop['draft']), {'revision': desktop['draft']['revision']})
        with self.assertRaisesRegex(BillingError, 'submitted version is preserved'):
            self.billing.action('save', {**desktop['draft'], 'revision': desktop['draft']['revision'] + 1})
        with self.assertRaisesRegex(BillingError, 'submitted version is preserved'):
            self.billing.action('discard', {'id': key, 'revision': desktop['draft']['revision']})
        self.append(desktop)
        self.assertEqual(self.signed('exchange', self.payload())[0], 200)
        # A repeated signed upload after losing the response must keep the first committed receipt.
        self.assertEqual(self.signed('exchange', self.payload())[1]['cursor'], 1)
        request = dict(id=desktop['id'], epoch=self.epoch, nonce=str(uuid4()), offset=0)
        self.assertTrue(self.signed('original', request)[1]['pending'])
        self.billing.mobile_link.drain(self.billing)
        issued = self.billing.action('issuance-status', {'id': key})['record']
        self.assertEqual((issued['number'], issued['document']['status']), ('001', 'ready'))
        self.assertEqual(self.billing.finalize({**desktop['draft'], 'saved_revision': desktop['draft']['revision']})['record']['id'], key)
        self.clock = datetime(2027, 3, 31, 18, 31, tzinfo=timezone.utc)
        phone = self.invoice('phone', 1, '2027-04-01', supply='36')
        self.append(phone)
        self.assertEqual(self.signed('exchange', self.payload(1))[0], 200)
        self.billing.mobile_link.drain(self.billing)
        returned = self.store.invoice(phone['id'])
        self.assertEqual((returned['number'], returned['date'], returned['year']), ('001', '2027-04-01', '27-28'))
        self.assertEqual(wire_result(returned['result']), phone['result'])
        original = self.store.archived_document(returned)
        self.assertTrue(original.is_file())
        readable = self.billing.documents.pdf_path(returned, include_name=self.store.setting('readable_customer_names', True),
                                                   customer_first=bool(self.billing.mobile_link))
        self.assertEqual(readable.read_bytes(), original.read_bytes())
        self.assertIn('2027', str(readable))
        pdf = QPdfDocument()
        self.assertEqual(pdf.load(str(original)), QPdfDocument.Error.None_)
        self.assertGreater(pdf.pageCount(), 0)
        pdf.close()
        request = dict(id=phone['id'], epoch=self.epoch, nonce=str(uuid4()), offset=0)
        self.assertEqual(self.signed('original', request, key=ec.generate_private_key(ec.SECP256R1()))[0], 409)
        first = self.signed('original', request)[1]
        chunks = bytearray(base64.b64decode(first['bytes']))
        while len(chunks) < first['size']:
            request['offset'] = len(chunks)
            block = self.signed('original', request)[1]
            chunks.extend(base64.b64decode(block['bytes']))
        self.assertEqual(bytes(chunks), original.read_bytes())
        self.assertEqual(sha256(chunks).hexdigest(), returned['document']['checksum'])
        self.assertEqual(len(self.store.recent_invoices()), 2)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM invoice_sequences').fetchone()[0], 0)
        self.assertCountEqual(self.signed('exchange', self.payload(2))[1]['archived'], [desktop['id'], phone['id']])
        self.assertTrue(self.signed('exchange', self.payload(2))[1]['products'])
        for period in ('daily', 'monthly', 'financial'):
            report = reports(self.store, {'period': period, 'date': '2027-04-01'})
            self.assertEqual(str(report['totals']['gross']), phone['grossPaise'])
            self.assertEqual(str(report['totals']['tax']), phone['taxPaise'])
        annual = reports(self.store, {'period': 'calendar', 'date': '2027-04-01'})
        self.assertEqual(annual['totals']['count'], 2)
        self.assertEqual(int(annual['totals']['gross']), int(desktop['grossPaise']) + int(phone['grossPaise']))
        self.assertEqual(int(annual['totals']['tax']), int(desktop['taxPaise']) + int(phone['taxPaise']))
        self.assertEqual(int(annual['gst'][-1]['tax']), int(annual['totals']['tax']))
        workbook_bytes = workbook(self.store, {'scope': 'daily', 'year': 2027, 'month': 4,
                                                'filters': {'from': '2027-04-01', 'to': '2027-04-01'}})
        with ZipFile(BytesIO(workbook_bytes)) as spreadsheet:
            self.assertIsNone(spreadsheet.testzip())
            self.assertIn('xl/workbook.xml', spreadsheet.namelist())
        original.write_bytes(original.read_bytes() + b'changed fixture')
        request['offset'] = 0
        self.assertEqual(self.signed('original', request)[0], 409)

    def test_phone_original_requires_signed_resumable_transfer(self):
        from base64 import b64encode
        from counter.mobile_link import DOCUMENT_BLOCK

        self.assertEqual(self.enroll()[0], 200)
        phone = self.invoice('phone', 1, '2027-03-31')
        phone['originalSource'] = 'android-v1'
        self.append(phone)
        self.assertEqual(self.signed('exchange', self.payload())[1]['originalsWanted'], [phone['id']])
        self.link.drain(self.billing)
        pending = self.store.invoice(phone['id'])
        with self.assertRaisesRegex(BillingError, 'Waiting for the Android original'):
            self.billing.archive(pending)
        self.assertEqual(pending['document']['status'], 'pending')
        # Transfer fixture makes the two-block protocol observable without requiring a native renderer.
        data = b'%PDF-' + b'synthetic samples ' * 9000
        digest = sha256(data).hexdigest()
        meta = dict(id=phone['id'], epoch=self.epoch, template=TEMPLATE, sha256=digest, size=len(data))
        def send(**updates):
            return self.signed('mobile-original', {**meta, 'nonce': str(uuid4()), **updates})
        self.assertEqual(send()[1]['offset'], 0)
        self.assertEqual(send(template='unsupported')[0], 409)
        first = b64encode(data[:DOCUMENT_BLOCK]).decode('ascii')
        last = data[DOCUMENT_BLOCK:]
        self.assertEqual(send(offset=0, bytes=first)[1]['offset'], DOCUMENT_BLOCK)
        self.assertEqual(send(offset=0, bytes=first)[1]['offset'], DOCUMENT_BLOCK)
        self.assertEqual(send()[1]['offset'], DOCUMENT_BLOCK)
        self.assertEqual(send(sha256='a' * 64)[0], 409)
        self.assertEqual(send(offset=DOCUMENT_BLOCK, bytes=b64encode(b'X' + last[1:]).decode())[0], 409)
        self.link.drain(self.billing)
        self.assertEqual(self.store.invoice(phone['id'])['document']['status'], 'pending')
        self.assertEqual(send(offset=DOCUMENT_BLOCK, bytes=b64encode(last).decode())[1]['offset'], len(data))
        self.link.drain(self.billing)
        self.link.drain(self.billing)
        invoice = self.store.invoice(phone['id'])
        self.assertEqual(self.store.archived_document(invoice).read_bytes(), data)
        self.assertEqual(self.signed('exchange', self.payload(1))[1]['archived'], [phone['id']])

    def test_pending_originals_and_failed_import_do_not_block_later_financial_records(self):
        from unittest.mock import patch

        self.assertEqual(self.enroll()[0], 200)
        waiting = []
        for ordinal in range(1, 5):
            receipt = self.invoice('phone', ordinal, '2027-03-31')
            receipt['originalSource'] = 'android-v1'
            waiting.append(receipt)
            self.append(receipt)
        self.assertEqual(self.signed('exchange', self.payload())[0], 200)
        self.link.drain(self.billing)
        for receipt in waiting:
            status = self.billing.action('issuance-status', {'id': receipt['id']})
            self.assertEqual(status['record']['document']['status'], 'pending')
        with patch.object(self.store, 'write_issued', side_effect=RuntimeError('Temporary write failure')):
            desktop = self.invoice('desktop', 5, '2027-03-31')
            self.append(desktop)
            self.assertEqual(self.signed('exchange', self.payload(4))[0], 200)
            self.link.drain(self.billing)
            self.assertEqual(self.billing.action('issuance-status', {'id': desktop['id']}), {'pending': True})
        later = self.invoice('phone', 6, '2027-03-31')
        self.append(later)
        self.assertEqual(self.signed('exchange', self.payload(5))[0], 200)
        self.link.drain(self.billing)
        self.assertEqual(self.billing.action('issuance-status', {'id': later['id']})['record']['number'], '006')
        with patch('counter.mobile_link.monotonic', return_value=self.link.retry_after[desktop['id']] + 1):
            self.link.drain(self.billing)
        self.assertEqual(self.billing.action('issuance-status', {'id': desktop['id']})['record']['number'], '005')
        counts = self.billing.action('link-status', {})
        self.assertEqual((counts['financialImported'], counts['originalsArchived'], counts['pendingDocuments']), (6, 2, 4))

    def test_changed_financial_projection_is_rejected(self):
        self.assertEqual(self.enroll()[0], 200)
        bad = self.invoice('phone', 1, '2027-03-31')
        bad['result']['totals']['tax'] = '1'
        self.append(bad)
        self.assertEqual(self.signed('exchange', self.payload())[0], 409)
        self.assertEqual(self.link.status()['witnessed'], 0)
    def test_linked_backup_restores_isolated_and_requires_current_head(self):
        from contextlib import closing
        from pathlib import Path
        from counter.private_recovery import create, inspect_restore, validate
        self.assertEqual(self.enroll()[0], 200)
        receipt = self.invoice('phone', 1, '2027-03-31')
        self.append(receipt)
        self.assertEqual(self.signed('exchange', self.payload())[0], 200)
        self.link.drain(self.billing)
        root = self.store.root.parent
        target, meta = create(self.store, self.witness, root / 'snapshots','manual')
        self.assertEqual(meta['ledger']['financial'],1)
        self.assertEqual(meta['ledger']['originals'],1)
        self.assertEqual(validate(target),meta)
        self.assertEqual(inspect_restore(target,root/'recovery-inspection'),meta['ledger'])
        self.assertFalse(any(target.rglob('*.pem')))
        self.billing.linked_vault.tick()
        scheduled = list((self.billing.linked_vault.primary / 'automatic').glob('COUNTER-037-*'))
        self.assertEqual(len(scheduled),1)
        self.assertEqual(validate(scheduled[0])['ledger'],meta['ledger'])
        self.billing.linked_vault.next_check = 0
        self.billing.linked_vault.tick()
        self.assertEqual(len(list((self.billing.linked_vault.primary / 'automatic').glob('COUNTER-037-*'))),1)
        report = self.billing.action('private-diagnostics', {})
        self.assertEqual(set(report), {'version','os','osVersion','schema','protocol','connection','lastSync',
                                         'pendingImports','pendingDocuments','update','backup','edition'})
        self.assertIn(report['edition'], ('public', 'private'))
        self.assertNotIn('Example',json.dumps(report))
        original = next(target.rglob('*.pdf'))
        original.write_bytes(original.read_bytes() + b'corruption')
        with self.assertRaises(BillingError):
            validate(target)
        # The desktop never uses an old head to authorize an Android update.
        with closing(self.witness.connect()) as db, db:
            db.execute('INSERT OR REPLACE INTO update_recovery VALUES(1,?,?,?)',(0, ZERO, self.clock.isoformat()))
        stale = self.signed('exchange', {**self.payload(1),'updateRecovery':True})[1]
        self.assertNotIn('updateRecovery',stale)
        with closing(self.witness.connect()) as db, db:
            cursor, digest = self.witness.head(db)
            db.execute('INSERT OR REPLACE INTO update_recovery VALUES(1,?,?,?)',(cursor,digest,self.clock.isoformat()))
        active = self.signed('exchange', {**self.payload(1),'updateRecovery':True})[1]
        self.assertEqual(active['updateRecovery']['head'],digest)

    def test_revisioned_profile_and_immutable_original(self):
        self.assertEqual(self.enroll()[0], 200)
        self.link.apply_catalog(self.store)
        initial = self.signed('exchange', {**self.payload(), 'profileProtocol': 1, 'profileRevision': 1})[1]
        self.assertEqual(initial['profileRevision'], 1)
        prior = self.invoice('phone', 1, '2027-03-31')
        self.append(prior)
        self.assertEqual(self.signed('exchange', self.payload())[0], 200)
        self.link.drain(self.billing)
        original = self.store.archived_document(self.store.invoice(prior['id']))
        digest = sha256(original.read_bytes()).hexdigest()
        edited = {**PROFILE, 'name': 'Example updated supplier', 'phone': '1234567890',
                  'address': '2 Example Street', 'bank': 'Example bank', 'terms': 'Example terms'}
        self.store.save_profile(edited)
        self.link.publish_catalog(self.store)
        updated = self.signed('exchange', {**self.payload(1), 'profileProtocol': 1, 'profileRevision': 1})[1]
        self.assertEqual((updated['profileRevision'], updated['profile']), (2, edited))
        self.link.publish_catalog(self.store)
        self.assertEqual(self.signed('exchange', {**self.payload(1), 'profileProtocol': 1, 'profileRevision': 2})[1]['profileRevision'], 2)
        self.assertEqual(self.signed('exchange', {**self.payload(1), 'profileProtocol': 1, 'profileRevision': 99})[0], 409)
        # A disconnected phone may legitimately issue using its last approved profile.
        old_offline = self.invoice('phone', 2, '2027-03-31')
        self.append(old_offline)
        self.assertEqual(self.signed('exchange', self.payload(1))[0], 200)
        newer = self.invoice('phone', 3, '2027-03-31')
        newer['profile'] = edited
        newer['profileRevision'] = 2
        self.append(newer)
        self.assertEqual(self.signed('exchange', self.payload(2))[0], 200)
        self.link.drain(self.billing)
        self.assertEqual(self.store.invoice(prior['id'])['profile'], PROFILE)
        self.assertEqual(sha256(original.read_bytes()).hexdigest(), digest)
        self.assertEqual(self.store.invoice(old_offline['id'])['profile'], PROFILE)
        self.assertEqual(self.store.invoice(newer['id'])['profile'], edited)
        forged = self.invoice('phone', 4, '2027-03-31')
        forged['profileRevision'] = 2
        self.append(forged)
        self.assertEqual(self.signed('exchange', self.payload(3))[0], 409)

    def test_large_incremental_library_and_bounded_queries(self):
        from time import perf_counter
        from contextlib import closing
        from counter.storage import encode as encode_row
        self.assertEqual(self.enroll()[0], 200)
        start = perf_counter()
        with self.store.transaction():
            self.store.db.executemany('INSERT INTO products VALUES(?,?,?,?,?)', [
                (str(uuid4()), f'Example product {i:05}', '9506',
                 encode_row(dict(description=f'Example product {i:05}',hsn='9506',unit='Nos',rate=18,price='118',list_price='125',quantity='1')), '2027-03-31')
                for i in range(10000)])
            self.store.db.executemany('INSERT INTO customers VALUES(?,?,?)', [
                (str(uuid4()), f'Example customer {i:05}', encode_row(dict(name=f'Example customer {i:05}',gstin='',address='',mobile='')))
                for i in range(5000)])
        for _ in range(25):
            self.link.publish_catalog(self.store)
        publish = perf_counter() - start
        # Use the actual exchange formatter; one signed network request proves
        # authentication and later pages exercise the same transaction body.
        first = self.signed('exchange', {**self.payload(), 'libraryProtocol': 1, 'libraryCursor': 0})[1]['libraryPage']
        self.assertEqual(len(first['rows']),60)
        self.assertEqual(first['head'],15000)
        import sqlite3
        with closing(sqlite3.connect(':memory:')) as local, closing(self.witness.connect()) as witness:
            local.executescript("""CREATE TABLE mobile_catalog(kind TEXT,id TEXT,body TEXT,search TEXT,sort TEXT,pending INTEGER,PRIMARY KEY(kind,id));
                CREATE INDEX mobile_catalog_order ON mobile_catalog(kind,sort,id);
                CREATE TABLE invoices(cursor INTEGER PRIMARY KEY,id TEXT,year INTEGER,day TEXT,record TEXT);
                CREATE INDEX mobile_invoice_day ON invoices(day,cursor DESC);
                CREATE INDEX mobile_invoice_year_day ON invoices(year,day,cursor DESC);""")
            offset = 0
            max_payload = 0
            start = perf_counter()
            while True:
                reply = self.witness.decorate_reply(witness, {**self.payload(), 'libraryProtocol': 1, 'libraryCursor': offset}, {'cursor':0})
                page = reply['libraryPage']
                max_payload = max(max_payload,len(encode_row(page).encode()))
                self.assertLessEqual(len(page['rows']),60)
                for kind,key,body,seq in page['rows']:
                    fields = ('description','hsn') if kind == 'products' else ('name','gstin','mobile','address')
                    search = ' '.join(body.get(field,'') for field in fields).lower()
                    local.execute('INSERT INTO mobile_catalog VALUES(?,?,?,?,?,0)', (kind,key,encode_row(body),search,body[fields[0]].lower()))
                offset = page['cursor']
                if offset == page['head']: break
            transfer = perf_counter() - start
            self.assertEqual(local.execute("SELECT count(*) FROM mobile_catalog WHERE kind='products'").fetchone()[0],10000)
            self.assertEqual(local.execute("SELECT count(*) FROM mobile_catalog WHERE kind='customers'").fetchone()[0],5000)
            self.assertEqual(self.witness.decorate_reply(witness, {**self.payload(),'libraryProtocol':1,'libraryCursor':offset}, {'cursor':0})['libraryPage']['rows'],[])
            local.executemany('INSERT INTO invoices VALUES(?,?,?,?,?)', [(i,str(uuid4()),2026,'2027-03-31',
                encode_row(dict(billing=2,customer=f'Example customer {i:05}',number=str(i).zfill(3))))
                for i in range(1,10001)])
            def measure(sql,args):
                start=perf_counter()
                rows=local.execute(sql,args).fetchall()
                return len(rows),round((perf_counter()-start)*1000,3)
            query='SELECT body FROM mobile_catalog WHERE kind=? AND instr(search,?)>0 ORDER BY sort,id LIMIT ? OFFSET ?'
            measurements={}
            for kind,last in [('products','09999'),('customers','04999')]:
                for term,off,label in [('',0,'initial'),('',4900,'deep page'),(last,0,'search')]:
                    count,ms=measure(query,(kind,term,26,off))
                    self.assertEqual(count,1 if term else 26)
                    measurements[f'{kind} {label} ms']=ms
            history="""SELECT record FROM invoices WHERE json_extract(record,'$.billing')=2 AND
                instr(lower(coalesce(json_extract(record,'$.customer'),'') || ' ' || json_extract(record,'$.number') || ' ' || day),?)>0
                ORDER BY cursor DESC LIMIT ? OFFSET ?"""
            for term,off,label in [('',0,'initial'),('',9900,'deep page'),('example customer 10000',0,'search')]:
                count,ms=measure(history,(term,26,off))
                self.assertEqual(count,1 if term else 26)
                measurements[f'history {label} ms']=ms
            print('PHASE04 PERFORMANCE', json.dumps(dict(publish_seconds=round(publish,3),transfer_seconds=round(transfer,3),
                maximum_page_bytes=max_payload,**measurements),sort_keys=True))
        # An edit publishes only one changed row to a caught-up peer.
        with self.store.transaction():
            row=self.store.db.execute('SELECT id,snapshot FROM products LIMIT 1').fetchone()
            self.store.write_catalog('products',row[0],{**json.loads(row[1]),'price':'120'})
        self.link.publish_catalog(self.store)
        delta=self.signed('exchange',{**self.payload(),'libraryProtocol':1,'libraryCursor':offset})[1]['libraryPage']
        self.assertEqual(len(delta['rows']),1)
        self.assertEqual(delta['rows'][0][2]['price'],'120')

    def test_catalog_replay_stable_id_and_conflict(self):
        self.assertEqual(self.enroll()[0], 200)
        from counter import catalog
        data = dict(description='Example racket', hsn='9506', unit='Nos', rate=18, price='118', list_price='')
        creation = dict(op=str(uuid4()), kind='products', value=data)
        message = {**self.payload(), 'catalogChanges': [creation]}
        self.assertEqual(self.signed('exchange', message)[0], 200)
        self.link.apply_catalog(self.store)
        repeated = self.signed('exchange', message)[1]['catalogReplies'][creation['op']]
        ident = repeated['id']
        self.assertTrue(repeated['saved'])
        self.assertEqual(len(catalog.entries(self.store, 'products')), 1)
        self.link.drain(self.billing)
        snapshot_reply = self.signed('exchange', self.payload())[1]
        snapshot = snapshot_reply['products'][0]
        unchanged = self.signed('exchange', {**self.payload(), 'catalogRevision': snapshot_reply['catalogRevision']})[1]
        self.assertNotIn('products', unchanged)
        self.assertNotIn('customers', unchanged)
        self.assertEqual(snapshot['id'], ident)
        with self.store.transaction():
            catalog.save(self.store, 'products', {**data, 'price': '120'}, ident)
        conflict = dict(op=str(uuid4()), kind='products', id=ident, revision=snapshot['revision'],
                        value={**data, 'price': '121'})
        update = {**self.payload(), 'catalogChanges': [conflict]}
        self.assertEqual(self.signed('exchange', update)[0], 200)
        self.link.apply_catalog(self.store)
        result = self.signed('exchange', update)[1]['catalogReplies'][conflict['op']]
        self.assertFalse(result['saved'])
        self.assertEqual(catalog.entries(self.store, 'products')[0]['price'], '120')
        customer = dict(op=str(uuid4()), kind='customers', value={'name': 'Example customer', 'address': 'Example address'})
        self.assertEqual(self.signed('exchange', {**self.payload(), 'catalogChanges': [customer]})[0], 200)
        self.link.apply_catalog(self.store)
        customer_reply = self.signed('exchange', {**self.payload(), 'catalogChanges': [customer]})[1]
        saved_customer = customer_reply['customers'][0]
        self.assertEqual(saved_customer['id'], customer_reply['catalogReplies'][customer['op']]['id'])
        edit = dict(op=str(uuid4()), kind='customers', id=saved_customer['id'], revision=saved_customer['revision'],
                    value={'name': 'Example customer updated', 'address': 'Example address'})
        self.assertEqual(self.signed('exchange', {**self.payload(), 'catalogChanges': [edit]})[0], 200)
        self.link.apply_catalog(self.store)
        updated = self.signed('exchange', self.payload())[1]['customers'][0]
        self.assertEqual(updated['name'], 'Example customer updated')
        self.assertEqual(updated['id'], saved_customer['id'])
        product = self.signed('exchange', self.payload())[1]['products'][0]
        archive = dict(op=str(uuid4()), kind='products', id=product['id'], revision=product['revision'], value={}, archive=True)
        self.assertEqual(self.signed('exchange', {**self.payload(), 'catalogChanges': [archive]})[0], 200)
        self.link.apply_catalog(self.store)
        self.assertTrue(self.signed('exchange', self.payload())[1]['products'][0]['archived'])
        self.link.action('link-revoke', {'confirmed': True})
        self.assertEqual(self.signed('exchange', self.payload())[0], 409)
