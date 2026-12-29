"""Phase 09 verification: isolated paired production support and peer-rollback detection."""
from base64 import b64encode
from contextlib import closing
from datetime import date, datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from PySide6.QtGui import QGuiApplication
from PySide6.QtPdf import QPdfDocument

from counter.domain import BillingError, VERSION, amount_words, final_values, financial_year, new_draft, profile_data
from counter.fonts import load_fonts
from counter.mobile_link import MobileLink
import counter.operating as operating
from counter.operating import CANDIDATE, PRODUCTION, PRODUCTION_TEMPLATE
from counter.web import Billing, open_environment, wire_result
from mobile.phase00.key_link import PROFILE, canonical
from mobile.phase01a.desktop import ZERO, encode


class Phase09ProductionPairedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])
        load_fonts(cls.app)

    def _sign(self, key, body):
        raw = canonical(body).encode('utf-8')
        sig = b64encode(key.sign(raw, ec.ECDSA(hashes.SHA256()))).decode('ascii')
        return raw, sig

    def _pdf_text(self, path):
        doc = QPdfDocument()
        doc.load(str(path))
        try:
            return '\n'.join(doc.getAllText(i).text() for i in range(doc.pageCount()))
        finally:
            doc.close()

    def test_production_paired_issuance_sync_isolation_and_peer_rollback(self):
        policy = {
            PROFILE['gstin']: {
                'state': PROFILE['state'],
                'revision': 'p09-rev1',
                'goods': {'9506': 18},
            }
        }
        today = date.today().isoformat()
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            store_dir = root / 'store'
            docs_dir = root / 'docs'
            witness_dir = root / 'witness'
            prod_profile = profile_data({**PROFILE, 'series': 'INV'}, complete=True)
            with patch.object(operating, 'PRODUCTION_POLICY', policy):
                with closing(open_environment(store_dir, PRODUCTION, create=True)) as store, \
                        MobileLink(witness_dir, lab=True, edition='private', store_mode=PRODUCTION) as link:
                    store.save_profile(prod_profile)
                    store.set_setting('production_activation', [prod_profile['gstin'], 'p09-rev1'])
                    billing = Billing(store, docs_dir, mobile_link=link)
                    self.assertFalse(billing.testing)
                    self.assertEqual(billing.series, 'INV')

                    phone_key = ec.generate_private_key(ec.SECP256R1())
                    pub_der = b64encode(phone_key.public_key().public_bytes(
                        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
                    )).decode('ascii')
                    epoch = str(uuid4())
                    link.witness.deadline = 1e12
                    link.witness.secret = '123456'

                    # Cross-environment enrollment (candidate -> production) must be rejected.
                    bad_req, bad_sig = self._sign(phone_key, {
                        'epoch': epoch, 'peer': pub_der, 'token': '123456',
                        'authorityProtocol': 2, 'edition': 'private', 'mode': CANDIDATE,
                    })
                    with self.assertRaises(BillingError):
                        link.witness.enroll(bad_req, bad_sig)

                    # Matching production enrollment succeeds and reports mode='production'.
                    ok_req, ok_sig = self._sign(phone_key, {
                        'epoch': epoch, 'peer': pub_der, 'token': '123456',
                        'authorityProtocol': 2, 'edition': 'private', 'mode': PRODUCTION,
                    })
                    reply = link.witness.enroll(ok_req, ok_sig)
                    self.assertEqual(reply['mode'], PRODUCTION)

                    # Local desktop production issuance uses INV series, v1.2-recipient-v1, and omits TEST watermark.
                    d1 = new_draft('37')
                    d1.update(
                        date=today,
                        transaction='ordinary-domestic-goods',
                        party={'name': 'Production Buyer', 'address': '10 Arena Way', 'mobile': '9876543210', 'gstin': ''},
                        items=[{'description': 'Pro Bat', 'hsn': '9506', 'quantity': '1', 'unit': 'Nos',
                                'list_price': '118', 'price': '118', 'rate': 18}],
                    )
                    store.save_draft(d1)
                    saved = store.get_draft(d1['id'])
                    saved['saved_revision'] = saved['revision']
                    res = link.issue_local(billing, saved)
                    self.assertEqual(res['record']['number'], '001')
                    full_num = store.db.execute('SELECT number FROM invoices WHERE id=?', (d1['id'],)).fetchone()[0]
                    self.assertTrue(full_num.startswith('INV/'))
                    inv_pdf = billing.archive(store.invoice(d1['id']))
                    pdf_text = self._pdf_text(inv_pdf)
                    self.assertNotIn('TEST DOCUMENT', pdf_text.upper())
                    self.assertIn('ORIGINAL FOR RECIPIENT', pdf_text.upper())

                    # Cross-environment sync (candidate -> production) is rejected.
                    bad_sync, bad_ssig = self._sign(phone_key, {
                        'epoch': epoch, 'cursor': 0, 'head': ZERO, 'ack': 0, 'ackDigest': ZERO,
                        'events': [], 'nonce': 'n1', 'billing': 2, 'authorityProtocol': 2,
                        'edition': 'private', 'mode': CANDIDATE,
                    })
                    with self.assertRaises(BillingError):
                        link.witness.accept(bad_sync, bad_ssig)

                    # Hand authority to phone, simulate phone issuing a production receipt and syncing.
                    with closing(link.witness.connect()) as db, db:
                        db.execute("UPDATE authority_state SET holder='phone', revision=2 WHERE id=1")
                    d2 = new_draft('37')
                    d2.update(
                        date=today,
                        transaction='ordinary-domestic-goods',
                        party={'name': 'Phone Prod Buyer', 'address': '22 Stadium Rd', 'mobile': '9876543211', 'gstin': ''},
                        items=[{'description': 'Pro Ball', 'hsn': '9506', 'quantity': '1', 'unit': 'Nos',
                                'list_price': '118', 'price': '118', 'rate': 18}],
                    )
                    with closing(link.witness.connect()) as db:
                        c1, h1 = link.witness.head(db)
                        ap = link.witness.profile_at(db, 1)
                    fd2, fprof2, fres2 = final_values(d2, ap)
                    rec2 = {
                        'cursor': c1 + 1,
                        'id': fd2['id'],
                        'previous': h1,
                        'year': int(today[:4]) - (int(today[5:7]) < 4),
                        'ordinal': 2,
                        'number': '002',
                        'date': today,
                        'issuedAt': datetime.now(timezone.utc).isoformat(),
                        'source': 'phone',
                        'billing': 2,
                        'originalSource': 'android-v1',
                        'draft': fd2,
                        'profile': fprof2,
                        'profileRevision': 1,
                        'calculationVersion': VERSION,
                        'templateVersion': PRODUCTION_TEMPLATE,
                        'result': wire_result(fres2),
                        'words': amount_words(fres2['totals']['gross']),
                        'grossPaise': str(fres2['totals']['gross']),
                        'taxPaise': str(fres2['totals']['tax']),
                        'synthetic': False,
                        'customer': 'Phone Prod Buyer',
                        'product': 'Pro Ball',
                    }
                    raw_rec2 = encode(rec2)
                    dig2 = sha256(raw_rec2).hexdigest()
                    sync_req, sync_sig = self._sign(phone_key, {
                        'epoch': epoch, 'cursor': c1 + 1, 'head': dig2, 'ack': c1, 'ackDigest': h1,
                        'events': [{'record': raw_rec2.decode('utf-8'), 'digest': dig2}],
                        'nonce': 'n2', 'billing': 2, 'authorityProtocol': 2,
                        'edition': 'private', 'mode': PRODUCTION,
                        'authority': {'holder': 'phone', 'revision': 2, 'grantId': 'g2', 'cursor': c1 + 1, 'head': dig2},
                    })
                    sync_rep = link.witness.accept(sync_req, sync_sig)
                    self.assertEqual(sync_rep['cursor'], c1 + 1)

                    # Store authentic Android-origin PDF bytes and drain into production archive.
                    sample_pdf = inv_pdf.read_bytes()
                    with closing(link.witness.connect()) as db, db:
                        db.execute('INSERT INTO mobile_documents(uuid, digest, size, received) VALUES(?,?,?,?)',
                                   (fd2['id'], sha256(sample_pdf).hexdigest(), len(sample_pdf), len(sample_pdf)))
                        db.execute('INSERT INTO mobile_document_blocks VALUES(?,?,?)', (fd2['id'], 0, sample_pdf))
                    link.drain(billing)
                    imported = store.invoice(fd2['id'])
                    self.assertIsNotNone(imported)
                    self.assertEqual(imported['document']['checksum'], sha256(sample_pdf).hexdigest())

                    # Peer-rollback test: if phone reconnects with rolled-back cursor (< peerCursor=2), detect & lock.
                    rb_req, rb_sig = self._sign(phone_key, {
                        'epoch': epoch, 'cursor': c1, 'head': h1, 'ack': c1, 'ackDigest': h1,
                        'events': [], 'nonce': 'n3', 'billing': 2, 'authorityProtocol': 2,
                        'edition': 'private', 'mode': PRODUCTION,
                        'authority': {'holder': 'phone', 'revision': 2, 'grantId': 'g2', 'cursor': c1, 'head': h1},
                    })
                    with self.assertRaises(BillingError):
                        link.witness.accept(rb_req, rb_sig)
                    self.assertGreater(link.authority_status()['conflictCount'], 0)


if __name__ == '__main__':
    unittest.main()
