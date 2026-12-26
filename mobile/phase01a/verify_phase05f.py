"""Verify Phase 05F unified edition separation, clean public billing, and cross-edition isolation."""
from base64 import b64encode
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
import unittest
from urllib.parse import urlsplit

from PySide6.QtGui import QGuiApplication
from PySide6.QtPdf import QPdfDocument

from counter import desktop_store, edition
from counter.domain import BillingError, TEMPLATE, final_values, new_draft
from counter.fonts import load_fonts
from counter.mobile_link import MobileLink
from counter.operating import CANDIDATE
from counter.public_document import Document as PublicDocument, write_pdf as write_public_pdf
from counter.sales import reports, workbook
from counter.web import Billing, open_environment
from mobile.phase00.key_link import PROFILE
from mobile.phase01a.desktop import tls_endpoint
from mobile.phase01a.verify_phase05s_arch import FakeV2Phone


PUBLIC_PROFILE = {
    **PROFILE,
    'name': 'Meridian Athletic Goods',
    'series': 'TST',
}


def _sample_draft(day='2026-12-26', customer='Example Buyer'):
    draft = new_draft(PUBLIC_PROFILE['state'])
    draft['date'] = day
    draft['party'] = {
        'name': customer,
        'address': '14 Stadium Road, Bengaluru',
        'mobile': '9000000000',
        'gstin': '',
    }
    draft['items'] = [{
        'description': 'Match Basketball',
        'hsn': '9506',
        'quantity': '2',
        'unit': 'Nos',
        'list_price': '590',
        'price': '590',
        'rate': 18,
    }]
    return draft


class Phase05FTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])
        load_fonts(cls.app)

    def test_edition_manifest_defaults_and_isolation_tokens(self):
        pub = edition.edition_config('public')
        priv = edition.edition_config('private')
        self.assertEqual(pub['editionId'], 'public')
        self.assertEqual(pub['productName'], 'COUNTER-037')
        self.assertEqual(pub['windows']['registryKey'], r'Software\COUNTER-037\Public')
        self.assertEqual(pub['windows']['qrScheme'], 'counterpublic')
        self.assertEqual(pub['windows']['nsdService'], '_counterpublic._tcp.local.')
        self.assertEqual(pub['windows']['discoveryPort'], 47838)
        self.assertFalse(pub['seedFixtureProfile'])

        self.assertEqual(priv['editionId'], 'private')
        self.assertEqual(priv['windows']['qrScheme'], 'counterpilot')
        self.assertEqual(priv['windows']['nsdService'], '_counterpilot._tcp.local.')
        self.assertEqual(priv['windows']['discoveryPort'], 47837)
        self.assertNotEqual(pub['windows']['mutex'], priv['windows']['mutex'])
        self.assertNotEqual(pub['windows']['aumid'], priv['windows']['aumid'])
        self.assertNotEqual(pub['android']['applicationId'], priv['android']['applicationId'])

        with edition.temporary_edition('public'):
            self.assertEqual(desktop_store.store_key(CANDIDATE), r'Software\COUNTER-037\Public')
        with edition.temporary_edition('private'):
            self.assertEqual(desktop_store.store_key(CANDIDATE), r'Software\COUNTER-037\ReleaseCandidate')

    def test_frozen_manifest_cannot_be_overridden(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'edition.json').write_text(json.dumps(edition.edition_config('public')), encoding='utf-8')
            override = root / 'override.json'
            override.write_text(json.dumps(edition.edition_config('private')), encoding='utf-8')
            with patch.object(sys, 'frozen', True, create=True), patch.object(sys, '_MEIPASS', str(root), create=True), edition.temporary_edition('private', override):
                self.assertEqual(edition.edition_id(), 'public')
                self.assertEqual(edition.edition_config('private')['editionId'], 'public')

    def test_public_clean_initialization_and_standalone_offline_workflow(self):
        with edition.temporary_edition('public'):
            tmp = TemporaryDirectory(prefix='counter-pub-')
            self.addCleanup(tmp.cleanup)
            root = Path(tmp.name).resolve()
            store = open_environment(root / 'store', CANDIDATE, create=True)
            self.addCleanup(store.close)
            link = MobileLink(root / 'witness', lab=True, edition='public')
            self.addCleanup(link.close)
            clock = datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc)
            link.witness.clock = lambda: clock
            billing = Billing(store, root / 'COUNTER-037 Data', mobile_link=link)

            # Verify completely clean initial public financial and sync state.
            self.assertEqual(store.profile()['name'], '')
            self.assertEqual(store.recent_invoices(), [])
            self.assertEqual(store.recent_drafts(), [])
            self.assertEqual(store.customers(), [])
            self.assertEqual(store.products(), [])
            with closing(link.witness.connect()) as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM mobile_profiles').fetchone()[0], 0)
                self.assertEqual(db.execute('SELECT COUNT(*) FROM receipts').fetchone()[0], 0)
                self.assertEqual(db.execute('SELECT COUNT(*) FROM billing_requests').fetchone()[0], 0)
                self.assertEqual(db.execute('SELECT holder FROM authority_state WHERE id=1').fetchone()[0], 'desktop')

            # Issuing fails cleanly until Business Setup is completed, without requiring Android.
            with self.assertRaises(BillingError):
                billing.finalize(_sample_draft())

            # Configure public business profile, save draft, and issue offline without Android.
            billing.action('profile', PUBLIC_PROFILE)
            saved_draft = _sample_draft()
            store.save_draft(saved_draft)
            saved_draft = store.get_draft(saved_draft['id'])
            self.assertEqual(len(store.recent_drafts()), 1)
            issued = billing.finalize({**saved_draft, 'saved_revision': saved_draft['revision']})
            rec = issued['record']
            self.assertEqual(rec['number'], '001')
            self.assertIsNotNone(store.archived_document(store.invoice(rec['id'])))
            self.assertEqual(sha256(store.archived_document(store.invoice(rec['id'])).read_bytes()).hexdigest(), rec['document']['checksum'])

            # Verify readable customer-first export name & privacy toggle.
            _, fn = billing.export(rec)
            self.assertEqual(fn, 'Example Buyer-001-26-12-2026.pdf')
            billing.action('vault-customer-names', {'include': False})
            _, fn_priv = billing.export(rec)
            self.assertEqual(fn_priv, 'Invoice-001-26-12-2026.pdf')
            billing.action('vault-customer-names', {'include': True})

            # Verify Invoice Book, Reports, Excel export, and next number without Android.
            self.assertEqual(len(store.recent_invoices()), 1)
            rep = reports(store, {'period': 'monthly', 'date': '2026-12-26'})
            self.assertEqual(rep['totals']['count'], 1)
            xlsx_bytes = workbook(store, {'year': 2026, 'month': 12, 'scope': 'monthly'})
            self.assertGreater(len(xlsx_bytes), 1000)
            self.assertEqual(link.number_status('2026-12-26')['currentNext'], '002')

            # Verify public backup creation and isolated restore.
            store.set_setting('counter_edition', 'public')
            backup_res = billing.action('backup', {})
            backup_dir = billing.backups / backup_res['name']
            with patch.object(desktop_store, 'registered_root', return_value=None):
                with self.assertRaisesRegex(BillingError, 'billing-only backup'):
                    desktop_store.install_store(root / 'unsafe-restore', 'restore', backup=backup_dir)
                self.assertFalse((root / 'unsafe-restore').exists())
            restored = open_environment(root / 'restored-store', CANDIDATE, create=True)
            self.addCleanup(restored.close)
            restored.restore(backup_dir, root / 'recovery')
            self.assertEqual(len(restored.recent_invoices()), 1)
            restored_row = restored.invoice(rec['id'])
            self.assertEqual(restored_row['document']['checksum'], rec['document']['checksum'])

            # An installed billing database must remain bound to its original numbering history.
            store.set_setting('counter_edition', 'public')
            restored.set_setting('counter_edition', 'public')
            orphan = root / 'orphan'
            orphan.mkdir()
            restored.close()
            (root / 'restored-store').rename(orphan / 'Store')
            with self.assertRaisesRegex(BillingError, 'numbering ledger is missing'):
                desktop_store.checked_database(orphan)
            # A complete original witness is acceptable.
            store.close()
            (root / 'store').rename(root / 'Store')
            self.assertEqual(desktop_store.checked_database(root), root / 'Store')

    def test_cross_edition_pairing_and_sync_rejection(self):
        tmp = TemporaryDirectory(prefix='counter-iso-')
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        pub_dir, priv_dir = root / 'pub', root / 'priv'
        pub_dir.mkdir()
        priv_dir.mkdir()
        pub_store = open_environment(pub_dir / 'store', CANDIDATE, create=True)
        self.addCleanup(pub_store.close)
        pub_store.save_profile(PUBLIC_PROFILE)
        priv_store = open_environment(priv_dir / 'store', CANDIDATE, create=True)
        self.addCleanup(priv_store.close)
        priv_store.save_profile(PROFILE)

        pub_link = MobileLink(pub_dir / 'witness', lab=True, edition='public')
        self.addCleanup(pub_link.close)
        priv_link = MobileLink(priv_dir / 'witness', lab=True, edition='private')
        self.addCleanup(priv_link.close)
        clock = datetime(2026, 12, 26, 11, 0, tzinfo=timezone.utc)
        pub_link.witness.clock = lambda: clock
        priv_link.witness.clock = lambda: clock
        pub_link.witness.rotate_pairing_code()
        priv_link.witness.rotate_pairing_code()

        pub_srv = tls_endpoint(pub_link.witness, '127.0.0.1', 0)
        priv_srv = tls_endpoint(priv_link.witness, '127.0.0.1', 0)
        Thread(target=pub_srv.serve_forever, daemon=True).start()
        Thread(target=priv_srv.serve_forever, daemon=True).start()
        self.addCleanup(pub_srv.server_close)
        self.addCleanup(pub_srv.shutdown)
        self.addCleanup(priv_srv.server_close)
        self.addCleanup(priv_srv.shutdown)

        # Distinct QR schemes.
        pub_link.action('link-connect', {'address': '127.0.0.1'})
        priv_link.action('link-connect', {'address': '127.0.0.1'})
        self.assertEqual(urlsplit(pub_link.action('link-code', {})['code']).scheme, 'counterpublic')
        self.assertEqual(urlsplit(priv_link.action('link-code', {})['code']).scheme, 'counterpilot')

        # Public Windows rejects Private Android & omitted edition.
        priv_phone = FakeV2Phone(edition='private')
        c1, _ = priv_phone.enroll(pub_srv, pub_link.witness.secret)
        self.assertEqual(c1, 409)
        priv_body = json.dumps({
            'epoch': priv_phone.epoch, 'peer': priv_phone.public_der_b64(),
            'token': pub_link.witness.secret, 'authorityProtocol': 2, 'edition': 'private',
        }, separators=(',', ':')).encode('utf-8')
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        priv_sig = b64encode(priv_phone.key.sign(priv_body, ec.ECDSA(hashes.SHA256()))).decode('ascii')
        with self.assertRaises(BillingError) as ctx:
            pub_link.witness.enroll(priv_body, priv_sig)
        self.assertIn('Cross-edition', str(ctx.exception))

        omitted = FakeV2Phone(edition='public')
        c_omit, _ = omitted.post(pub_srv, '/pilot/enroll', {
            'epoch': omitted.epoch, 'peer': omitted.public_der_b64(),
            'token': pub_link.witness.secret, 'authorityProtocol': 2,
        })
        self.assertEqual(c_omit, 409)

        # Private Windows rejects Public Android.
        pub_phone = FakeV2Phone(edition='public')
        c2, _ = pub_phone.enroll(priv_srv, priv_link.witness.secret)
        self.assertEqual(c2, 409)

        # Cross-opening witness DB fails cleanly.
        with self.assertRaises(BillingError):
            MobileLink(pub_dir / 'witness', lab=True, edition='private')

        # Genuine Public-to-Public pairing + forged cross-edition exchange rejection.
        pub_link.witness.rotate_pairing_code()
        blank_pub_billing = Billing(pub_store, pub_dir / 'COUNTER-037 Data', mobile_link=pub_link)
        c_ok, er = pub_phone.enroll(pub_srv, pub_link.witness.secret)
        self.assertEqual(c_ok, 200)
        self.assertEqual(er['edition'], 'public')

        c_bad_sync, _ = pub_phone.sync(pub_srv, extra={'edition': 'private'})
        self.assertEqual(c_bad_sync, 409)

        c_sync, s_reply = pub_phone.sync(pub_srv)
        self.assertEqual(c_sync, 200)
        self.assertEqual(s_reply['edition'], 'public')

        # Issue locally on Public Desktop and verify synced PDF matches SHA-256 on Public Phone.
        issued = blank_pub_billing.finalize(_sample_draft())
        pub_phone.sync(pub_srv)
        wid = issued['record']['id']
        self.assertIn(wid, pub_phone.pdfs)
        self.assertEqual(pub_phone.pdfs[wid][1], issued['record']['document']['checksum'])

    def test_blank_public_desktop_imports_standalone_phone_profile_and_invoice(self):
        with edition.temporary_edition('public'):
            tmp = TemporaryDirectory(prefix='counter-standalone-sync-')
            self.addCleanup(tmp.cleanup)
            root = Path(tmp.name).resolve()
            store = open_environment(root / 'store', CANDIDATE, create=True)
            self.addCleanup(store.close)
            link = MobileLink(root / 'witness', lab=True, edition='public')
            self.addCleanup(link.close)
            clock = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
            link.witness.clock = lambda: clock
            link.witness.rotate_pairing_code()
            srv = tls_endpoint(link.witness, '127.0.0.1', 0)
            Thread(target=srv.serve_forever, daemon=True).start()
            self.addCleanup(srv.server_close)
            self.addCleanup(srv.shutdown)
            Billing(store, root / 'COUNTER-037 Data', mobile_link=link)

            phone = FakeV2Phone(edition='public')
            c_enr, _ = phone.enroll(srv, link.witness.secret)
            self.assertEqual(c_enr, 200)
            code, reply = phone.sync(srv, extra={
                'profileProtocol': 1, 'profileRevision': 1, 'profile': PUBLIC_PROFILE,
            })
            self.assertEqual(code, 200)
            self.assertEqual(reply['profileRevision'], 1)
            self.assertEqual(reply['profile']['name'], PUBLIC_PROFILE['name'])
            with closing(link.witness.connect()) as db:
                row = db.execute('SELECT revision,snapshot FROM mobile_profiles ORDER BY revision DESC LIMIT 1').fetchone()
                self.assertEqual(row[0], 1)
                self.assertEqual(json.loads(row[1])['name'], PUBLIC_PROFILE['name'])

    def test_clean_public_renderer_pdf_output(self):
        tmp = TemporaryDirectory(prefix='counter-pub-pdf-')
        self.addCleanup(tmp.cleanup)
        draft, profile, result = final_values(_sample_draft(), PUBLIC_PROFILE)
        pdf_path = Path(tmp.name) / 'public-sample.pdf'
        document = PublicDocument.from_data({
            **draft, 'number': '001', 'financial_year': '26-27', 'result': result, 'issued_at': '2026-12-26T10:00:00+05:30',
        }, profile, testing=True)
        write_public_pdf(pdf_path, document)
        self.assertTrue(pdf_path.is_file())
        doc = QPdfDocument()
        self.addCleanup(doc.close)
        doc.load(str(pdf_path))
        self.assertEqual(doc.status(), QPdfDocument.Status.Ready)
        self.assertEqual(doc.pageCount(), 1)
        text = doc.getAllText(0).text()
        self.assertIn('TAX INVOICE', text)
        self.assertIn('Meridian Athletic Goods', text)
        self.assertIn('Example Buyer', text)


if __name__ == '__main__':
    unittest.main(verbosity=2)
