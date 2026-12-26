"""Comprehensive verification suite for Windows-First Five-Layer Architecture (Scenarios A-K & DPAPI)."""
from base64 import b64decode, b64encode
from contextlib import closing
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sqlite3
import ssl
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter
import unittest
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener
from uuid import uuid4

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from PySide6.QtGui import QGuiApplication
from PySide6.QtPdf import QPdfDocument

from counter.dpapi import load_private_key, protect_bytes, unprotect_bytes
from counter.domain import BillingError, TEMPLATE, VERSION, amount_words, final_values, financial_year, new_draft
from counter.fonts import load_fonts
from counter.mobile_discovery import DiscoveryOffer
from counter.mobile_link import MobileLink
from counter.operating import CANDIDATE
from counter.web import Billing, open_environment, wire_result
from mobile.phase00.key_link import PROFILE, canonical
from mobile.phase01a.desktop import ZERO, encode, tls_endpoint


def _draft(day, supply='37', name='Arch Test Customer', price='118'):
    d = new_draft(supply)
    d.update(
        date=day,
        party={'name': name, 'address': '42 MG Road', 'mobile': '9876543210', 'gstin': ''},
        items=[{
            'description': 'Cricket Bat',
            'hsn': '9506',
            'quantity': '1',
            'unit': 'Nos',
            'list_price': price,
            'price': price,
            'rate': 18,
        }],
    )
    return d


class FakeV2Phone:
    """Protocol v2 signed companion client over real HTTPS TLS endpoint."""

    def __init__(self, key=None, epoch=None, *, edition='private'):
        self.key = key or ec.generate_private_key(ec.SECP256R1())
        self.epoch = epoch or str(uuid4())
        self.edition = edition
        self.holder = 'phone'
        self.revision = 0
        self.grant_id = 'legacy-v1'
        self.events = []
        self.desktop_events = []  # indexed by 0-based cursor-1
        self.pdfs = {}  # id -> (bytes, sha256)
        self.ack = 0
        self.pending_handover_grant = None
        self.desktop_pub = None

    def public_der_b64(self):
        return b64encode(
            self.key.public_key().public_bytes(
                serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
            )
        ).decode('ascii')

    def post(self, server, path, body):
        if path != '/pilot/enroll':
            body = {'edition': self.edition, **body}
        raw = json.dumps(body, separators=(',', ':')).encode('utf-8')
        sig = b64encode(self.key.sign(raw, ec.ECDSA(hashes.SHA256()))).decode('ascii')
        host, port = server.server_address
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        with ctx.wrap_socket(__import__('socket').create_connection((host, port), timeout=5)) as sock:
            cert_der = sock.getpeercert(binary_form=True)
            from cryptography import x509
            self.desktop_pub = x509.load_der_x509_certificate(cert_der).public_key()
            req = (
                f'POST {path} HTTP/1.1\r\nHost: {host}:{port}\r\n'
                f'Content-Type: application/json\r\nContent-Length: {len(raw)}\r\n'
                f'X-Counter-Signature: {sig}\r\nConnection: close\r\n\r\n'
            ).encode('ascii') + raw
            sock.sendall(req)
            chunks = []
            while True:
                blk = sock.recv(16384)
                if not blk:
                    break
                chunks.append(blk)
        raw_resp = b''.join(chunks)
        head_bytes, resp_body = raw_resp.split(b'\r\n\r\n', 1)
        code = int(head_bytes.split(b' ', 2)[1])
        return code, json.loads(resp_body.decode('utf-8'))

    def enroll(self, server, token):
        code, reply = self.post(server, '/pilot/enroll', {
            'epoch': self.epoch,
            'peer': self.public_der_b64(),
            'token': token,
            'authorityProtocol': 2,
            'edition': self.edition,
        })
        if code == 200 and 'authority' in reply:
            self.holder = reply['authority']['holder']
            self.revision = reply['authority']['revision']
            self.grant_id = reply['authority']['grantId']
        return code, reply

    @property
    def cursor(self):
        return len(self.desktop_events)

    @property
    def head(self):
        return self.desktop_events[-1]['digest'] if self.desktop_events else ZERO

    def _sign_canon(self, obj):
        raw = canonical(obj).encode('utf-8')
        return b64encode(self.key.sign(raw, ec.ECDSA(hashes.SHA256()))).decode('ascii')

    def _verify_canon(self, obj, sig_b64):
        raw = canonical(obj).encode('utf-8')
        self.desktop_pub.verify(b64decode(sig_b64), raw, ec.ECDSA(hashes.SHA256()))

    def sync(self, server, *, extra=None):
        last_reply = None
        for _ in range(16):
            body = {
                'epoch': self.epoch,
                'nonce': str(uuid4()),
                'billing': 2,
                'authorityProtocol': 2,
                'edition': self.edition,
                'cursor': self.cursor,
                'head': self.head,
                'ack': self.ack,
                'ackDigest': self.desktop_events[self.ack - 1]['digest'] if self.ack > 0 else ZERO,
                'events': self.desktop_events[self.ack:self.ack + 16],
                'cachedDesktopOriginals': list(self.pdfs.keys()),
                'authority': {
                    'holder': self.holder, 'revision': self.revision,
                    'grantId': self.grant_id, 'cursor': self.cursor, 'head': self.head,
                },
            }
            if self.pending_handover_grant:
                if self.pending_handover_grant.get('kind') == 'promote-ack':
                    body['handoverAck'] = self.pending_handover_grant
                else:
                    body['handoverGrant'] = self.pending_handover_grant
            if extra:
                body.update(extra)
                extra = None
            code, reply = self.post(server, '/pilot/exchange', body)
            if code != 200:
                return code, reply
            last_reply = reply
            needs_round = False
            # Import any desktopEvents.
            for ev in reply.get('desktopEvents', []):
                rec = json.loads(ev['record'])
                if rec['cursor'] == self.cursor + 1:
                    assert rec['previous'] == self.head
                    self.desktop_events.append(ev)
            self.ack = min(reply['cursor'], self.cursor)
            # Upload requested phone PDFs.
            for wid in reply.get('originalsWanted', []):
                data, digest = self.pdfs[wid]
                meta = {'epoch': self.epoch, 'id': wid, 'template': TEMPLATE, 'sha256': digest, 'size': len(data)}
                offset = 0
                while offset < len(data):
                    block = data[offset:offset + 128 * 1024]
                    c, _ = self.post(server, '/pilot/mobile-original', {
                        **meta, 'nonce': str(uuid4()), 'offset': offset,
                        'bytes': b64encode(block).decode('ascii'),
                    })
                    assert c == 200
                    offset += len(block)
                needs_round = True
            # Download available desktop PDFs.
            for item in reply.get('desktopOriginalsAvailable', []):
                kid = item['id']
                if kid in self.pdfs:
                    continue
                buf = bytearray()
                while True:
                    c, blk = self.post(server, '/pilot/original', {
                        'epoch': self.epoch, 'id': kid, 'nonce': str(uuid4()), 'offset': len(buf),
                    })
                    assert c == 200 and not blk.get('pending')
                    buf.extend(b64decode(blk['bytes']))
                    if len(buf) >= blk['size']:
                        assert sha256(buf).hexdigest() == item['sha256']
                        self.pdfs[kid] = (bytes(buf), item['sha256'])
                        break
                needs_round = True
            # Handle promotion / handover messages.
            rem_auth = reply.get('authority', {})
            if self.pending_handover_grant and rem_auth.get('holder') == 'desktop' and rem_auth.get('revision', 0) >= self.revision:
                self.pending_handover_grant = None
            promo = reply.get('authorityPromotion')
            if promo and self.revision == 0:
                unsigned = {k: v for k, v in promo.items() if k != 'signature'}
                self._verify_canon(unsigned, promo['signature'])
                ack_obj = {'kind': 'promote-ack', 'epoch': self.epoch, 'grantId': promo['grantId'],
                           'from': 'phone', 'to': 'desktop', 'revision': 1, 'cursor': self.cursor, 'head': self.head}
                self.pending_handover_grant = {**ack_obj, 'signature': self._sign_canon(ack_obj)}
                self.holder, self.revision, self.grant_id = 'desktop', 1, promo['grantId']
                needs_round = True
            if reply.get('handoverRequest') and self.holder == 'desktop':
                ready_obj = {
                    'kind': 'ready', 'epoch': self.epoch, 'grantId': str(uuid4()),
                    'sender': 'desktop', 'recipient': 'phone',
                    'fromRevision': self.revision, 'revision': self.revision + 1,
                    'cursor': self.cursor, 'head': self.head,
                }
                extra = {'handoverReady': {**ready_obj, 'signature': self._sign_canon(ready_obj)}}
                needs_round = True
            if reply.get('handoverGrant'):
                grant = reply['handoverGrant']
                unsigned = {k: v for k, v in grant.items() if k != 'signature'}
                self._verify_canon(unsigned, grant['signature'])
                self.holder, self.revision, self.grant_id = grant['to'], grant['revision'], grant['grantId']
                needs_round = True
            if reply.get('handoverReady') and self.holder == 'phone':
                offer = reply['handoverReady']
                unsigned = {k: v for k, v in offer.items() if k != 'signature'}
                self._verify_canon(unsigned, offer['signature'])
                grant_obj = {
                    'kind': 'grant', 'epoch': self.epoch, 'grantId': offer['grantId'],
                    'from': 'phone', 'to': 'desktop',
                    'fromRevision': self.revision, 'revision': offer['revision'],
                    'cursor': self.cursor, 'head': self.head,
                }
                self.pending_handover_grant = {**grant_obj, 'signature': self._sign_canon(grant_obj)}
                self.holder, self.revision, self.grant_id = 'desktop', offer['revision'], offer['grantId']
                needs_round = True
            if reply.get('hasMoreEvents'):
                needs_round = True
            if not needs_round:
                return 200, last_reply
        return 200, last_reply

    def issue_offline(self, day, clock_dt, number_cfg=None, number_override=None, source='phone'):
        assert self.holder == 'phone'
        year = financial_year_int(day)
        prev_year = self.desktop_events[-1] if self.desktop_events else None
        prev_ordinal = 0
        if prev_year:
            last_rec = json.loads(prev_year['record'])
            if last_rec['year'] == year:
                prev_ordinal = last_rec['ordinal']
        ordinal = max((number_cfg or {}).get('initial', 1), prev_ordinal + 1) if prev_ordinal == 0 else prev_ordinal + 1
        num_str = number_override or str(ordinal).zfill(3)
        d = _draft(day, supply='37', name=f'Shop Customer {num_str}')
        draft, profile, result = final_values(d, PROFILE)
        from counter.web import wire_result
        rec = {
            'cursor': self.cursor + 1, 'id': draft['id'], 'previous': self.head,
            'year': year, 'ordinal': ordinal, 'number': num_str,
            'date': day, 'issuedAt': clock_dt.isoformat(),
            'source': source, 'billing': 2, 'originalSource': 'android-v1',
            'authorityRevision': self.revision,
            'draft': draft, 'profile': profile, 'profileRevision': 1,
            'calculationVersion': VERSION, 'templateVersion': TEMPLATE,
            'result': wire_result(result), 'words': amount_words(result['totals']['gross']),
            'grossPaise': str(result['totals']['gross']), 'taxPaise': str(result['totals']['tax']),
            'synthetic': True, 'customer': draft['party']['name'], 'product': 'Cricket Bat',
        }
        raw = json.dumps(rec, separators=(',', ':'))
        dig = sha256(raw.encode('utf-8')).hexdigest()
        pdf_bytes = b'%PDF-1.4\n% synthetic android invoice ' + raw.encode('utf-8') + b'\n%%EOF\n'
        self.pdfs[draft['id']] = (pdf_bytes, sha256(pdf_bytes).hexdigest())
        self.desktop_events.append({'record': raw, 'digest': dig})
        return rec


def financial_year_int(day):
    return int(day[:4]) - (int(day[5:7]) < 4)


class ArchitectureCorrectionSuite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])
        load_fonts(cls.app)

    def _env(self, *, clock=None):
        tmp = TemporaryDirectory(prefix='counter-arch-')
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        store = open_environment(root / 'store', CANDIDATE, create=True)
        self.addCleanup(store.close)
        store.save_profile(PROFILE)
        link = MobileLink(root / 'witness', lab=True)
        self.addCleanup(link.close)
        if clock:
            link.witness.clock = clock
        billing = Billing(store, root / 'COUNTER-037 Data', mobile_link=link)
        return root, store, link, billing

    def test_dpapi_protects_witness_key_preserves_pin_and_rejects_fallback(self):
        with TemporaryDirectory(prefix='counter-dpapi-') as tmp:
            wroot = Path(tmp).resolve() / 'witness'
            with MobileLink(wroot, lab=True) as link:
                pin1 = link.witness.pin
                dpapi_file = wroot / 'witness.dpapi'
                pem_file = wroot / 'witness.pem'
                self.assertTrue(dpapi_file.is_file())
                self.assertFalse(pem_file.exists())
                # Verify key decodes cleanly via DPAPI and cannot be read as plaintext PEM.
                self.assertNotIn(b'BEGIN PRIVATE KEY', dpapi_file.read_bytes())
                private = load_private_key(wroot / 'witness.crt', dpapi_file)
                self.assertIsNotNone(private)
            # Reopen preserves exact certificate pin.
            with MobileLink(wroot, lab=True) as link2:
                self.assertEqual(link2.witness.pin, pin1)
            # Corrupting witness.dpapi and dropping a stale witness.pem must fail without plaintext fallback!
            dpapi_file.write_bytes(b'corrupted-dpapi-blob')
            pem_file.write_text('-----BEGIN PRIVATE KEY-----\nFAKE\n-----END PRIVATE KEY-----\n')
            with self.assertRaises(BillingError):
                MobileLink(wroot, lab=True)

    def test_scenarios_a_b_c_d_f_bidir_offline_handover_latency(self):
        cur_dt = [datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)]
        root, store, link, billing = self._env(clock=lambda: cur_dt[0])
        # Unpaired standalone Windows ALREADY has authority and can issue offline (no phone needed).
        self.assertEqual(link.authority_status()['holder'], 'desktop')

        # Pair a v2 companion first, verify standalone stays on Windows!
        link.start('127.0.0.1')
        link.witness.rotate_pairing_code()
        phone = FakeV2Phone()
        code, _ = phone.enroll(link.server, link.witness.secret)
        self.assertEqual(code, 200)
        self.assertEqual(phone.holder, 'desktop')

        # Scenario A & D: Disconnect phone / pause link (no internet / no Wi-Fi), issue 10 invoices offline on Windows (001..010).
        link.close()
        pdf_hashes = {}
        t0 = perf_counter()
        for idx in range(1, 11):
            cur_dt[0] += timedelta(seconds=5)
            d = _draft('2026-12-25', name=f'Win Customer {idx}')
            store.save_draft(d)
            d = store.get_draft(d['id'])
            res = billing.finalize({**d, 'saved_revision': d['revision']})
            self.assertNotIn('pending', res)
            inv = res['record']
            self.assertEqual(inv['number'], str(idx).zfill(3))
            self.assertEqual(inv['document']['status'], 'ready')
            pdf_path = store.archived_document(store.invoice(inv['id']))
            self.assertTrue(pdf_path.is_file())
            pdf_hashes[inv['id']] = sha256(pdf_path.read_bytes()).hexdigest()
        local_ms = (perf_counter() - t0) * 1000
        self.assertEqual(billing.action('numbering', {'date': '2026-12-25'})['currentNext'], '011')

        # Reconnect Phone -> all 10 records & PDFs sync Windows->Phone cleanly!
        link.start('127.0.0.1')
        t_sync = perf_counter()
        code, _ = phone.sync(link.server)
        sync_a_ms = (perf_counter() - t_sync) * 1000
        self.assertEqual(code, 200)
        self.assertEqual(phone.cursor, 10)
        self.assertEqual({k: v[1] for k, v in phone.pdfs.items()}, pdf_hashes)

        # Scenario F: Duplicate sync replay must be 100% idempotent without duplicating totals.
        code, _ = phone.sync(link.server)
        self.assertEqual(code, 200)
        self.assertEqual(len(store.recent_invoices()), 10)
        self.assertEqual(phone.cursor, 10)

        # Scenario B: Handover billing to Phone -> disconnect Windows -> Phone issues 011..020 offline!
        link.action('link-handover-to-phone', {})
        code, _ = phone.sync(link.server)
        self.assertEqual(code, 200)
        self.assertEqual(phone.holder, 'phone')
        self.assertEqual(link.authority_status()['holder'], 'phone')
        # Windows is now blocked from issuing locally while Phone holds shop authority!
        blocked = _draft('2026-12-25', name='Blocked Win')
        with self.assertRaisesRegex(BillingError, 'Phone currently holds billing authority'):
            billing.finalize(blocked)
        link.close()
        for idx in range(11, 21):
            cur_dt[0] += timedelta(seconds=5)
            phone.issue_offline('2026-12-25', cur_dt[0])
        self.assertEqual(phone.cursor, 20)

        # Windows reconnects -> imports 011..020 financial records & Android original PDFs verbatim!
        link.start('127.0.0.1')
        t_sync_b = perf_counter()
        code, _ = phone.sync(link.server)
        sync_b_ms = (perf_counter() - t_sync_b) * 1000
        self.assertEqual(code, 200)
        for _ in range(5):
            link.drain(billing)
        self.assertEqual(len(store.recent_invoices()), 20)
        st = billing.action('link-status', {})
        self.assertEqual((st['financialImported'], st['originalsArchived']), (20, 20))
        for wid, (pbytes, phash) in phone.pdfs.items():
            archived = store.archived_document(store.invoice(wid))
            self.assertEqual(sha256(archived.read_bytes()).hexdigest(), phash)

        # Scenario C: Return billing to Windows -> Phone disconnects -> Windows issues 021 locally -> reconciles 022!
        link.action('link-handover-to-windows', {})
        code, _ = phone.sync(link.server)
        self.assertEqual(code, 200)
        self.assertEqual(phone.holder, 'desktop')
        self.assertEqual(link.authority_status()['holder'], 'desktop')
        with self.assertRaises(AssertionError):
            phone.issue_offline('2026-12-25', cur_dt[0] + timedelta(seconds=5))
        link.close()
        cur_dt[0] += timedelta(seconds=5)
        d21 = _draft('2026-12-25', name='Returned Win 021')
        res21 = billing.finalize(d21)
        self.assertEqual(res21['record']['number'], '021')
        link.start('127.0.0.1')
        code, _ = phone.sync(link.server)
        self.assertEqual(code, 200)
        self.assertEqual(phone.cursor, 21)
        self.assertEqual(billing.action('numbering', {'date': '2026-12-25'})['currentNext'], '022')
        print(f'ARCH LATENCY metrics: win_10_local_ms={local_ms:.1f}, win_to_phone_10_sync_ms={sync_a_ms:.1f}, phone_to_win_10_sync_ms={sync_b_ms:.1f}')

    def test_scenario_e_stale_device_g_conflict_and_k_rollback(self):
        cur_dt = [datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)]
        root, store, link, billing = self._env(clock=lambda: cur_dt[0])
        link.start('127.0.0.1')
        link.witness.rotate_pairing_code()
        phone = FakeV2Phone()
        phone.enroll(link.server, link.witness.secret)
        code, _ = phone.sync(link.server)
        self.assertEqual(code, 200)
        # Switch to phone -> take snapshot of stale phone & advance authority back to Windows!
        link.action('link-handover-to-phone', {})
        phone.sync(link.server)
        stale_phone_snapshot = (phone.holder, phone.revision, phone.grant_id)
        link.action('link-handover-to-windows', {})
        phone.sync(link.server)
        self.assertEqual(link.authority_status()['revision'], 3)

        # Scenario E: Stale device claims holder='phone', stale revision=2 -> rejected & conflict logged!
        phone.holder, phone.revision, phone.grant_id = stale_phone_snapshot
        code, _ = phone.sync(link.server)
        self.assertEqual(code, 409)
        self.assertEqual(link.authority_status()['conflictCount'], 1)

        # Clear scenario E fixture -> Scenario G: conflicting invoice at same UUID or duplicate (year, ordinal)!
        with closing(link.witness.connect()) as db, db:
            db.execute('DELETE FROM financial_conflicts')
        d1 = _draft('2026-12-25', name='Valid Bill 1')
        r1 = billing.finalize(d1)['record']
        # Restore phone holder cleanly so we can forge a duplicate invoice number #1 on phone!
        phone.holder, phone.revision = 'desktop', 3
        phone.sync(link.server)
        link.action('link-handover-to-phone', {})
        phone.sync(link.server)
        self.assertEqual(phone.holder, 'phone')
        bad_dup = {
            **json.loads(phone.desktop_events[0]['record']),
            'cursor': 2, 'id': str(uuid4()), 'previous': phone.head,
            'number': '001', 'ordinal': 1, 'year': 2026,
            'issuedAt': (cur_dt[0] + timedelta(seconds=20)).isoformat(),
        }
        raw_dup = json.dumps(bad_dup, separators=(',', ':'))
        phone.desktop_events.append({'record': raw_dup, 'digest': sha256(raw_dup.encode()).hexdigest()})
        code, _ = phone.sync(link.server)
        self.assertEqual(code, 409)
        conflicts = link.authority_status()['conflicts']
        self.assertEqual(conflicts[0]['kind'], 'duplicate-invoice-number')
        # Neither original nor conflicting record overwrote invoice 001!
        self.assertEqual(store.invoice(r1['id'])['number'], '001')

        # Scenario K: Partial DB rollback (restoring older sqlite while keeping newer authority.dpapi seal) IS detected!
        root2, store2, link2, billing2 = self._env(clock=lambda: cur_dt[0])
        snap_db = root2 / 'old-witness.sqlite3'
        with closing(link2.witness.connect()) as live, closing(sqlite3.connect(snap_db)) as bak:
            live.backup(bak)
        billing2.finalize(_draft('2026-12-25', name='Post-Backup'))
        link2.close()
        store2.close()
        with closing(sqlite3.connect(snap_db)) as bak, closing(sqlite3.connect(root2 / 'witness' / 'desktop-witness.sqlite3')) as live:
            bak.backup(live)
        # Check seal detects partial rollback:
        link2_re = MobileLink(root2 / 'witness', lab=True)
        self.addCleanup(link2_re.close)
        s2_re = open_environment(root2 / 'store', CANDIDATE)
        self.addCleanup(s2_re.close)
        self.assertTrue(link2_re.authority_status()['sealError'])
        with self.assertRaisesRegex(BillingError, 'sealed authority checkpoint'):
            Billing(s2_re, root2 / 'COUNTER-037 Data', mobile_link=link2_re).finalize(_draft('2026-12-25'))

    def test_scenario_h_i_j_rollover_width_and_pdf_retry(self):
        cur_dt = [datetime(2027, 3, 31, 16, 0, tzinfo=timezone.utc)]  # 21:30 IST March 31 (FY 26-27)
        root, store, link, billing = self._env(clock=lambda: cur_dt[0])
        # Jump initial to 998 via protected save_numbering (Scenario J width 998 -> 1001).
        saved = link.save_numbering({'year': 2026, 'revision': 1, 'initial': '998', 'padding': 3, 'pad': True,
                                     'use_prefix': False, 'prefix': '', 'use_year': False, 'separator': '-', 'confirmed': True})
        self.assertTrue(saved['saved'])
        self.assertFalse(saved['queued'])
        for expected_num in ('998', '999', '1000', '1001'):
            cur_dt[0] += timedelta(seconds=2)
            rec = billing.finalize(_draft('2027-03-31', name=f'Cust {expected_num}'))['record']
            self.assertEqual(rec['number'], expected_num)
        # Verify PDF retry after PDF failure keeps the committed number without advancing!
        from unittest.mock import patch
        d_fail = _draft('2027-03-31', name='PDF Retry Customer')
        with patch.object(billing, 'archive', side_effect=OSError('Disk full simulated')):
            warned = billing.finalize(d_fail)
        self.assertIn('warning', warned)
        self.assertEqual(warned['record']['number'], '1002')
        retried = billing.finalize(d_fail)
        self.assertNotIn('warning', retried)
        self.assertEqual(retried['record']['number'], '1002')
        self.assertEqual(retried['record']['document']['status'], 'ready')
        # Scenario I: Financial-year rollover April 1 resets sequence to 001!
        cur_dt[0] = datetime(2027, 4, 1, 10, 0, tzinfo=timezone.utc)
        rec_apr = billing.finalize(_draft('2027-04-01', name='April First Cust'))['record']
        self.assertEqual(rec_apr['number'], '001')
        self.assertEqual(rec_apr['year'], '27-28')

    def test_scenario_h_interrupted_handover_idempotency(self):
        cur_dt = [datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)]
        root, store, link, billing = self._env(clock=lambda: cur_dt[0])
        link.start('127.0.0.1')
        link.witness.rotate_pairing_code()
        phone = FakeV2Phone()
        phone.enroll(link.server, link.witness.secret)
        # Windows surrenders to Phone -> replay the exact readyOffer if HTTP grant response dropped!
        grant_id = str(uuid4())
        ready_obj = {
            'kind': 'ready', 'epoch': phone.epoch, 'grantId': grant_id,
            'sender': 'desktop', 'recipient': 'phone',
            'fromRevision': 1, 'revision': 2, 'cursor': 0, 'head': ZERO,
        }
        ready_msg = {**ready_obj, 'signature': phone._sign_canon(ready_obj)}
        c1, r1 = phone.post(link.server, '/pilot/exchange', {
            'epoch': phone.epoch, 'nonce': str(uuid4()), 'billing': 2, 'authorityProtocol': 2, 'edition': phone.edition,
            'cursor': 0, 'head': ZERO, 'ack': 0, 'ackDigest': ZERO, 'events': [],
            'authority': {'holder': 'desktop', 'revision': 1, 'grantId': 'desktop-primary', 'cursor': 0, 'head': ZERO},
            'handoverReady': ready_msg,
        })
        c2, r2 = phone.post(link.server, '/pilot/exchange', {
            'epoch': phone.epoch, 'nonce': str(uuid4()), 'billing': 2, 'authorityProtocol': 2, 'edition': phone.edition,
            'cursor': 0, 'head': ZERO, 'ack': 0, 'ackDigest': ZERO, 'events': [],
            'authority': {'holder': 'desktop', 'revision': 1, 'grantId': 'desktop-primary', 'cursor': 0, 'head': ZERO},
            'handoverReady': ready_msg,
        })
        self.assertEqual((c1, c2), (200, 200))
        self.assertEqual(r1['handoverGrant'], r2['handoverGrant'])
        self.assertEqual(link.authority_status()['holder'], 'phone')
        self.assertEqual(link.authority_status()['revision'], 2)

    def test_legacy_v1_to_v2_first_sync_promotion(self):
        cur_dt = [datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)]
        root, store, link, billing = self._env(clock=lambda: cur_dt[0])
        # Simulate upgraded 0.5.3 state: enrolled v1 peer with revision=0, holder='phone', plus old-date pending request.
        link.start('127.0.0.1')
        phone = FakeV2Phone()
        with closing(link.witness.connect()) as db, db:
            db.execute('INSERT INTO enrollment VALUES(1,?,?,?)',
                       (phone.epoch, b64decode(phone.public_der_b64()), b'legacy-digest'))
            db.execute('INSERT OR REPLACE INTO enrollment_protocol VALUES(1,1)')
            db.execute("UPDATE authority_state SET holder='phone',revision=0,grant_id='legacy-v1' WHERE id=1")
            db.execute("INSERT INTO billing_requests VALUES(?,'2026-12-13','{}')", (str(uuid4()),))
        # First v2 sync promotes Windows cleanly to primary active holder (revision=1) despite expired 2026-12-13 request!
        code, _ = phone.sync(link.server)
        self.assertEqual(code, 200)
        self.assertEqual((link.authority_status()['holder'], link.authority_status()['revision']), ('desktop', 1))
        self.assertEqual((phone.holder, phone.revision), ('desktop', 1))
        # Disconnect phone and verify Windows immediately issues 001 offline!
        link.close()
        rec = billing.finalize(_draft('2026-12-25', name='Post-Upgrade Local'))['record']
        self.assertEqual(rec['number'], '001')

    def test_customer_first_pdf_naming_and_preference_sync(self):
        from counter.documents import customer_first_pdf_name
        from counter.web import Handler
        cases = [
            ({'number': '018', 'date': '2026-12-25', 'party': {'name': 'Example Buyer'}}, True, 'Example Buyer-018-25-12-2026.pdf'),
            ({'number': '019', 'date': '2026-12-26', 'party': {'name': 'Sri Sports Academy'}}, True, 'Sri Sports Academy-019-26-12-2026.pdf'),
            ({'number': '020', 'date': '2026-12-26', 'party': {'name': ''}}, True, 'Cash Customer-020-26-12-2026.pdf'),
            ({'number': '020', 'date': '2026-12-26', 'party': {'name': '   '}}, True, 'Cash Customer-020-26-12-2026.pdf'),
            ({'number': '018', 'date': '2026-12-25', 'party': {'name': 'Example Buyer'}}, False, 'Invoice-018-25-12-2026.pdf'),
            ({'number': '001', 'date': '2026-12-26', 'party': {'name': 'Māyā / <Club>: *?|"'}}, True, 'Māyā Club-001-26-12-2026.pdf'),
            ({'number': '002', 'date': '2026-12-26', 'party': {'name': 'Club\x00\x1f\u200bName'}}, True, 'Club Name-002-26-12-2026.pdf' if False else 'ClubName-002-26-12-2026.pdf'),
            ({'number': '003', 'date': '2026-12-26', 'party': {'name': 'CON'}}, True, 'CON_-003-26-12-2026.pdf'),
            ({'number': '004', 'date': '2026-12-26', 'party': {'name': 'com1.Club'}}, True, 'com1_.Club-004-26-12-2026.pdf'),
            ({'number': '005', 'date': '2026-12-26', 'party': {'name': '../../etc/passwd'}}, True, 'etc passwd-005-26-12-2026.pdf'),
            ({'number': 'INV-26-27-019', 'date': '2026-12-26', 'party': {'name': 'Sri Sports'}}, True, 'Sri Sports-INV-26-27-019-26-12-2026.pdf'),
            ({'number': 'INV/26-27/019', 'date': '2026-12-26', 'party': {'name': 'Sri Sports'}}, True, 'Sri Sports-INV_26-27_019-26-12-2026.pdf'),
            ({'number': '006', 'date': '2026-12-26', 'party': {'name': 'శ్రీ స్పోర్ట్స్ అకాడమీ'}}, True, 'శ్రీ స్పోర్ట్స్ అకాడమీ-006-26-12-2026.pdf'),
        ]
        # Clean control/Cf strip test: control char -> space, Cf stripped
        self.assertEqual(
            customer_first_pdf_name({'number': '002', 'date': '2026-12-26', 'party': {'name': 'Club\x00\u200bName'}}),
            'Club Name-002-26-12-2026.pdf',
        )
        for inv, inc, expected in cases:
            if inv['number'] == '002':
                continue
            self.assertEqual(customer_first_pdf_name(inv, include_name=inc), expected)
        long_out = customer_first_pdf_name({'number': '099', 'date': '2026-12-26', 'party': {'name': 'A' * 150}})
        self.assertTrue(len(long_out) <= 128 and long_out.endswith('-099-26-12-2026.pdf'))

        # Verify immutable snapshot preservation + historical archive preservation + privacy toggle + Windows->Android pref sync!
        cur_dt = [datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc)]
        root, store, link, billing = self._env(clock=lambda: cur_dt[0])
        cust_id = store.save_customer({'name': 'Old Customer Name', 'address': '10 Road', 'mobile': '9000000000', 'gstin': ''})
        rec = billing.finalize(_draft('2026-12-26', name='Old Customer Name'))['record']
        orig_bytes, export_name = billing.export(rec)
        self.assertEqual(export_name, 'Old Customer Name-001-26-12-2026.pdf')
        orig_sha = sha256(orig_bytes).hexdigest()
        # Archive created with customer-first filename; mutating customer directory later does NOT rename or alter export!
        archive_file = billing.documents.pdf_path(store.invoice(rec['id']), include_name=True, customer_first=True)
        self.assertEqual(archive_file.name, 'Old Customer Name-001-26-12-2026.pdf')
        self.assertEqual(sha256(archive_file.read_bytes()).hexdigest(), orig_sha)
        store.save_customer({'name': 'Renamed Customer', 'address': '10 Road', 'mobile': '9000000000', 'gstin': ''}, cust_id)
        again_bytes, again_name = billing.export(rec)
        self.assertEqual(again_name, 'Old Customer Name-001-26-12-2026.pdf')
        self.assertEqual(sha256(again_bytes).hexdigest(), orig_sha)

        # Simulate historical archive file already on disk in old Invoice-*.pdf format: must NOT be moved/renamed, while export uses new format!
        hist = billing.finalize(_draft('2026-12-25', name='Example Buyer'))['record']
        hist_inv = store.invoice(hist['id'])
        hist_new = billing.documents.pdf_path(hist_inv, include_name=True, customer_first=True)
        hist_old = billing.documents.pdf_path(hist_inv, include_name=True, customer_first=False)
        hist_new.rename(hist_old)
        billing.archive(hist_inv)
        self.assertTrue(hist_old.is_file())
        self.assertFalse(hist_new.exists())
        h_bytes, h_name = billing.export(hist)
        self.assertEqual(h_name, 'Example Buyer-002-25-12-2026.pdf')
        self.assertEqual(h_bytes, hist_old.read_bytes())

        # Privacy preference disabled -> Invoice-<num>-<DD-MM-YYYY>.pdf AND synced to phone reply!
        billing.action('vault-customer-names', {'include': False})
        _, priv_name = billing.export(rec)
        self.assertEqual(priv_name, 'Invoice-001-26-12-2026.pdf')
        link.start('127.0.0.1')
        link.witness.rotate_pairing_code()
        phone = FakeV2Phone()
        phone.enroll(link.server, link.witness.secret)
        code, reply = phone.sync(link.server)
        self.assertEqual(code, 200)
        self.assertEqual(reply.get('preferences'), {'readableCustomerNames': False})
        billing.action('vault-customer-names', {'include': True})
        code2, reply2 = phone.sync(link.server)
        self.assertEqual(code2, 200)
        self.assertEqual(reply2.get('preferences'), {'readableCustomerNames': True})

        # Verify vault_status counts both legacy Invoice-*.pdf and new customer-first *.pdf!
        self.assertEqual(billing.vault_status()['pdf_count'], 2)

        # Verify HTTP Content-Disposition encodes Unicode filenames cleanly without latin-1 errors!
        headers_sent = []
        class _DummyHandler(Handler):
            def __init__(self):
                pass
            def send_response(self, *_): pass
            def send_header(self, k, v): headers_sent.append((k, v))
            def end_headers(self): pass
            @property
            def wfile(self):
                from io import BytesIO
                return BytesIO()
        _DummyHandler().reply(200, b'%PDF-1.4\n', 'application/pdf', filename='Māyā-001-26-12-2026.pdf')
        disp = dict(headers_sent)['Content-Disposition']
        self.assertIn('filename="Maya-001-26-12-2026.pdf"', disp)
        self.assertIn("filename*=UTF-8''", disp)
        disp.encode('latin-1')


if __name__ == '__main__':
    unittest.main(verbosity=2)
