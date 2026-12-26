"""Focused synthetic acceptance with real process termination at SQLite boundaries."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from counter.domain import BillingError
from mobile.phase00.fiscal import BUSINESS_ZONE
from mobile.phase02c.authority import FixtureFence, Ledger, create_fixture


MARCH = '2027-03-31'
APRIL = '2027-04-01'
POINTS = ('before_prepare_commit', 'after_prepare_commit', 'after_fence_commit', 'after_journal_commit')


def instant(day):
    return datetime.fromisoformat(day + 'T12:00:00').replace(tzinfo=BUSINESS_ZONE)


def issue(device, day=MARCH, invoice_id=None, gross=11800):
    return device.issue(invoice_id or str(uuid4()), day, instant(day),
                        {'synthetic': True, 'grossPaise': gross})


def copy_db(source, destination):
    with closing(sqlite3.connect(source)) as current, closing(sqlite3.connect(destination)) as saved:
        current.backup(saved)


def reopen(folder, enrollment, role, interrupt=None):
    fences = {name: FixtureFence(folder / f'{name}-fence.sqlite3') for name in ('mobile', 'desktop')}
    keys = {name: fence.public_key() for name, fence in fences.items()}
    return Ledger(folder / f'{role}-journal.sqlite3', fences[role], role, keys, enrollment, interrupt)


def process_crash(args):
    folder, enrollment, role, action, point = args

    def terminate(at):
        if at == point:
            os._exit(75)

    device = reopen(Path(folder), enrollment, role, terminate)
    packet = tuple(json.load(sys.stdin))
    if action == 'transfer':
        device.transfer(packet)
    else:
        device.receive(packet)
    raise AssertionError('The process did not reach the requested durable boundary.')


class TransferAcceptance(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory(prefix='counter-authority-fixture-')
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.enrollment = str(uuid4())
        self.devices = create_fixture(self.root / 'pair', self.enrollment)
        self.mobile, self.desktop = self.devices['mobile'], self.devices['desktop']

    def handoff(self, source, recipient):
        ready = recipient.ready(str(uuid4()))
        grant = source.transfer(ready)
        self.assertEqual(source.transfer(ready), grant)
        self.assertEqual(recipient.receive(grant), grant)
        self.assertEqual(recipient.receive(grant), grant)
        return grant

    def test_two_way_offline_numbering_and_april_rollover(self):
        first = issue(self.mobile)
        self.desktop.receive(first)
        self.handoff(self.mobile, self.desktop)
        with self.assertRaisesRegex(BillingError, "save a draft"):
            issue(self.mobile)
        desktop_bill = issue(self.desktop)
        self.assertEqual(desktop_bill[0]['number'], '002')
        self.assertEqual(self.desktop.status()['ordinal'], 2)
        self.assertEqual(self.mobile.receive(desktop_bill), desktop_bill)
        self.handoff(self.desktop, self.mobile)
        with self.assertRaisesRegex(BillingError, "save a draft"):
            issue(self.desktop, APRIL)
        phone_bill = issue(self.mobile, APRIL)
        self.assertEqual(phone_bill[0]['number'], '001')
        self.desktop.receive(phone_bill)
        self.assertEqual(self.desktop.history(), self.mobile.history())
        self.assertEqual(self.desktop.status(), self.mobile.status())
        self.assertEqual((self.desktop.status()['revision'], self.desktop.status()['ordinal']), (2, 1))
        self.assertEqual(issue(self.desktop, MARCH, desktop_bill[0]['id']), desktop_bill)
        with self.assertRaisesRegex(BillingError, "different immutable snapshot"):
            issue(self.mobile, MARCH, desktop_bill[0]['id'], gross=999)
        with self.assertRaisesRegex(BillingError, "reopen a past date"):
            issue(self.mobile, MARCH)

    def test_old_and_forged_transfer_messages(self):
        offer = self.desktop.ready(str(uuid4()))
        bill = issue(self.mobile)
        with self.assertRaisesRegex(BillingError, "same ledger head"):
            self.mobile.transfer(offer)
        self.desktop.receive(bill)
        ready = self.desktop.ready(str(uuid4()))
        with self.assertRaisesRegex(BillingError, "Invalid device signature"):
            self.mobile.transfer((ready[0], 'aa'))
        with self.assertRaisesRegex(BillingError, "Invalid device signature"):
            self.desktop.receive((bill[0] | {'id': str(uuid4())}, bill[1]))
        grant = self.mobile.transfer(ready)
        self.assertEqual(self.mobile.transfer(self.desktop.ready(ready[0]['id'])), grant)
        self.desktop.receive(grant)
        self.handoff(self.desktop, self.mobile)
        self.assertEqual(self.desktop.receive(grant), grant)
        self.assertEqual(self.desktop.status()['holder'], 'mobile')

    def test_simultaneous_same_device_operations_do_not_allocate_twice(self):
        key = str(uuid4())
        with ThreadPoolExecutor(max_workers=2) as executor:
            attempts = [executor.submit(issue, self.mobile, MARCH, key) for _ in range(2)]
            for attempt in attempts:
                try:
                    self.assertEqual(attempt.result()[0]['number'], '001')
                except BillingError as error:
                    self.assertIn('prepared operation', str(error))
        self.mobile.recover()
        self.assertEqual(issue(self.mobile, MARCH, key)[0]['number'], '001')
        self.assertEqual(len(self.mobile.history()), 1)

    def test_application_crashes_before_and_after_surrender_and_acquisition(self):
        for direction in ('mobile', 'desktop'):
            for action in ('transfer', 'receive'):
                for point in POINTS:
                    with self.subTest(source=direction, operation=action, boundary=point):
                        self._crash_case(direction, action, point)

    def _crash_case(self, source_role, action, point):
        pair_path = self.root / f'{source_role}-{action}-{point}'
        pair = create_fixture(pair_path, self.enrollment)
        source = pair[source_role]
        recipient_role = 'desktop' if source_role == 'mobile' else 'mobile'
        recipient = pair[recipient_role]
        if source_role == 'desktop':
            self.handoff(recipient, source)
        invoice = issue(source)
        recipient.receive(invoice)
        ready = recipient.ready(str(uuid4()))
        if action == 'transfer':
            target_role, packet = source_role, ready
        else:
            target_role, packet = recipient_role, source.transfer(ready)
        result = subprocess.run(
            [sys.executable, '-m', 'mobile.phase02c.verify', '--crash', str(pair_path), self.enrollment,
             target_role, action, point],
            input=json.dumps(packet), text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 75, result.stderr)
        source = reopen(pair_path, self.enrollment, source_role)
        recipient = reopen(pair_path, self.enrollment, recipient_role)
        if action == 'transfer':
            with self.assertRaises(BillingError):
                issue(recipient)
            if point == 'before_prepare_commit':
                self.assertEqual(source.status()['holder'], source_role)
            elif point == 'after_journal_commit':
                self.assertEqual(source.status()['holder'], recipient_role)
            else:
                with self.assertRaisesRegex(BillingError, "prepared operation"):
                    source.status()
            source.recover()
            grant = source.transfer(ready)
            recipient.receive(grant)
        else:
            with self.assertRaises(BillingError):
                issue(source)
            if point != 'after_journal_commit':
                with self.assertRaises(BillingError):
                    issue(recipient)
            recipient.recover()
            recipient.receive(packet)
        with self.assertRaises(BillingError):
            issue(source)
        following = issue(recipient)
        self.assertEqual(following[0]['number'], '002')
        source.receive(following)
        self.assertEqual(source.history(), recipient.history())

    def test_old_database_wrong_device_and_missing_installation_state(self):
        old = self.root / 'old-journal.sqlite3'
        copy_db(self.mobile.path, old)
        invoice = issue(self.mobile)
        self.desktop.receive(invoice)
        self.handoff(self.mobile, self.desktop)
        copy_db(old, self.mobile.path)
        with self.assertRaisesRegex(BillingError, "protected checkpoint"):
            issue(self.mobile)
        other_fence = FixtureFence.create(self.root / 'new-fence.sqlite3', self.mobile.genesis)
        with self.assertRaisesRegex(BillingError, "does not match enrollment"):
            Ledger(old, other_fence, 'mobile', self.mobile.keys, self.enrollment)
        with self.assertRaisesRegex(BillingError, "Restore the original"):
            Ledger(self.root / 'missing.sqlite3', self.mobile.fence, 'mobile', self.mobile.keys, self.enrollment)
        with self.assertRaisesRegex(BillingError, "protected device state is missing"):
            Ledger(old, FixtureFence(self.root / 'missing-fence.sqlite3'), 'mobile', self.mobile.keys, self.enrollment)

    def test_full_offline_rollback_is_a_release_blocker(self):
        first = issue(self.mobile)
        self.desktop.receive(first)
        old_ledger, old_fence = self.root / 'old.sqlite3', self.root / 'old-fence.sqlite3'
        copy_db(self.mobile.path, old_ledger)
        copy_db(self.mobile.fence.path, old_fence)
        self.handoff(self.mobile, self.desktop)
        new_desktop = issue(self.desktop)
        copy_db(old_ledger, self.mobile.path)
        copy_db(old_fence, self.mobile.fence.path)
        new_mobile = issue(self.mobile)
        self.assertEqual(new_mobile[0]['number'], new_desktop[0]['number'])
        self.assertNotEqual(new_mobile[0]['id'], new_desktop[0]['id'])
        with self.assertRaises(BillingError):
            self.desktop.receive(new_mobile)
        with self.assertRaises(BillingError):
            self.mobile.receive(new_desktop)


if __name__ == '__main__':
    if sys.argv[1:2] == ['--crash']:
        process_crash(sys.argv[2:])
    else:
        unittest.main()
