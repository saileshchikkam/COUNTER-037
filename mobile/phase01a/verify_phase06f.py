"""Verify Phase 06F seamless connected coordination, safety guards, and 1.0.0-rc7 release parity."""
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from PySide6.QtGui import QGuiApplication

from counter import edition
from counter.domain import BillingError
from counter.fonts import load_fonts
from counter.mobile_link import MobileLink
from counter.operating import CANDIDATE, PRODUCTION_POLICY
from counter.web import Billing, open_environment
from mobile.phase00.key_link import PROFILE
from mobile.phase01a.verify_phase05s_arch import FakeV2Phone, _draft


def _enroll_and_switch_to_phone(link, phone):
    code = link.action('link-code', {})['code']
    token = parse_qs(urlsplit(code).query)['token'][0]
    status, _ = phone.enroll(link.server, token)
    assert status == 200
    status, _ = phone.sync(link.server)
    assert status == 200 and phone.holder == 'desktop'
    link.action('link-handover-to-phone', {})
    status, _ = phone.sync(link.server)
    assert status == 200 and phone.holder == 'phone'
    return phone


class Phase06FTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])
        load_fonts(cls.app)

    def test_seamless_windows_finalize_while_phone_holds_authority(self):
        with TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            with closing(open_environment(root / 'store', CANDIDATE, create=True)) as store:
                store.save_profile(PROFILE)
                link = MobileLink(root / 'witness', lab=True)
                try:
                    link.start('127.0.0.1')
                    billing = Billing(store, root / 'docs', mobile_link=link)
                    phone = _enroll_and_switch_to_phone(link, FakeV2Phone())

                    # Phone issues offline first (001), then stays foreground-listening on wake
                    link.witness.today = lambda: '2026-12-28'
                    link.witness.clock = lambda: datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
                    phone.issue_offline('2026-12-28', datetime(2026, 12, 28, 11, 55, tzinfo=timezone.utc))

                    stop = Event()
                    sync_errors = []

                    def phone_foreground():
                        try:
                            code, rep = phone.sync(link.server)
                            if code != 200:
                                sync_errors.append((code, rep))
                                return
                            after = rep.get('wakeRevision')
                            while not stop.is_set():
                                wc, wr = phone.post(link.server, '/pilot/wake', {
                                    'epoch': phone.epoch, 'nonce': str(uuid4()), 'after': after or str(uuid4()),
                                })
                                if stop.is_set():
                                    break
                                if wc == 200:
                                    sc, srep = phone.sync(link.server)
                                    if sc == 200:
                                        after = srep.get('wakeRevision') or wr.get('revision')
                                    else:
                                        sync_errors.append((sc, srep))
                                        break
                        except Exception as exc:
                            sync_errors.append(repr(exc))

                    worker = Thread(target=phone_foreground, daemon=True)
                    worker.start()
                    try:
                        # Give phone a brief moment to sync 001 and enter /pilot/wake
                        import time
                        deadline = time.monotonic() + 3.0
                        while time.monotonic() < deadline:
                            with closing(link.witness.connect()) as wdb:
                                if link.witness.head(wdb)[0] >= 1:
                                    break
                            time.sleep(0.05)

                        draft = _draft('2026-12-28', name='Seamless Buyer')
                        store.save_draft(draft)
                        draft['saved_revision'] = draft['revision']

                        try:
                            res = billing.finalize(draft)
                        finally:
                            if sync_errors:
                                print("PHONE_FOREGROUND_ERRORS:", sync_errors, flush=True)
                        self.assertFalse(res.get('pending'))
                        self.assertEqual(res['record']['number'], '002')
                        self.assertEqual(res['record']['document']['status'], 'ready')
                        self.assertEqual(link.authority_status()['holder'], 'desktop')

                        # Phone receives 002 back automatically via wake
                        wait_end = time.monotonic() + 3.0
                        while time.monotonic() < wait_end and phone.cursor < 2:
                            time.sleep(0.05)
                        self.assertEqual(phone.cursor, 2)
                        self.assertEqual(sync_errors, [])
                    finally:
                        stop.set()
                        link.witness.notify_phone()
                        worker.join(timeout=3)
                finally:
                    link.close()

    def test_windows_finalize_unreachable_phone_reverts_transient_target_and_validates_first(self):
        with TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            with closing(open_environment(root / 'store', CANDIDATE, create=True)) as store:
                store.save_profile(PROFILE)
                link = MobileLink(root / 'witness', lab=True)
                try:
                    link.start('127.0.0.1')
                    billing = Billing(store, root / 'docs', mobile_link=link)
                    _enroll_and_switch_to_phone(link, FakeV2Phone())

                    # Invalid draft fails immediately before touching handover or timeout
                    bad = _draft('2026-12-28', name='Missing Items')
                    bad['items'] = []
                    with self.assertRaises(BillingError):
                        billing.finalize(bad)

                    # Valid draft when phone is unreachable raises actionable error and clears transient pendingTarget
                    good = _draft('2026-12-28', name='Offline Hold Buyer')
                    store.save_draft(good)
                    good['saved_revision'] = good['revision']
                    with self.assertRaises(BillingError) as ctx:
                        billing.finalize(good)
                    self.assertIn('unreachable', str(ctx.exception))
                    auth = link.authority_status()
                    self.assertEqual(auth['holder'], 'phone')
                    self.assertEqual(auth['pendingTarget'], '')
                    self.assertEqual(len(store.recent_invoices()), 0)
                finally:
                    link.close()

    def test_version_and_production_gate_honesty(self):
        self.assertIsNone(PRODUCTION_POLICY)
        self.assertEqual(edition.edition_config('public')['version'], '1.0.0-rc9')
        self.assertEqual(edition.edition_config('public')['android']['versionCode'], 10)
        self.assertEqual(edition.edition_config('private')['version'], '1.0.0-rc9')
        self.assertEqual(edition.edition_config('private')['android']['versionCode'], 22)


if __name__ == '__main__':
    unittest.main(verbosity=2)
