"""Focused Windows acceptance for the synthetic April rollover."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta
import json
from pathlib import Path
from secrets import token_hex
import ssl
import subprocess
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest
from urllib.error import URLError
from urllib.request import Request, urlopen
from uuid import uuid4

from counter.domain import BillingError
from mobile.phase00.fiscal import ClockSample
from mobile.phase00.key_link import Desktop, Phone, link_server
from mobile.phase00.verify import clone, order, queries

MARCH = '2027-03-31'
APRIL = '2027-04-01'
MIDNIGHT = datetime.fromisoformat('2027-03-31T18:30:00+00:00')


class TestClock:
    def __init__(self):
        self.instant = MIDNIGHT - timedelta(seconds=1)
        self.elapsed_ms = 50_000
        self.boot_id = 'synthetic-boot'

    def __call__(self):
        return ClockSample(self.instant, self.elapsed_ms, self.boot_id)

    def advance(self):
        self.instant += timedelta(seconds=1)
        self.elapsed_ms += 1000


def draft(i, day=MARCH):
    return {**order(i), 'date': day}


@contextmanager
def online(phone, context, trusted, token):
    with link_server(phone, context, token) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        host = f'https://127.0.0.1:{server.server_port}'

        def post(endpoint, body):
            request = Request(host + endpoint, json.dumps(body).encode(),
                              {'Authorization': f'Bearer {token}', 'Content-Type': 'application/json'})
            with urlopen(request, context=trusted, timeout=10) as response:
                return json.load(response)

        try:
            yield post
        finally:
            server.shutdown()
            worker.join()


class Rollover(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix='counter-rollover-')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.clock = TestClock()
        self.epoch = str(uuid4())
        self.phone = Phone.create(self.root / 'phone', self.epoch, self.clock)
        self.desktop = Desktop.create(self.root / 'desktop.sqlite3', self.epoch)

    def reopen(self):
        self.phone = Phone(self.phone.ledger, self.phone.anchor, self.epoch, self.clock)

    def seq(self):
        return queries(self.phone.ledger, 'SELECT year_start,next_ordinal FROM year_sequences ORDER BY year_start')

    def sync(self, after=None):
        previous = self.desktop.checkpoint()[0] if after is None else after
        while rows := self.phone.events(previous):
            previous, checksum = self.desktop.receive(rows, lambda *_: self.fail('Unexpected PDF'))
            self.phone.acknowledge(previous, checksum)

    def test_499_500_offline_001_reconnect_002_and_rollback(self):
        token = token_hex(32)
        generator = Path(__file__).parents[1] / 'phase00' / 'test_certificate.ps1'
        subprocess.run(['pwsh', '-NoProfile', '-File', str(generator), '-OutputDirectory', str(self.root)], check=True)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        cert = self.root / 'tls-cert.pem'
        context.load_cert_chain(cert, self.root / 'tls-key.pem')
        trusted = ssl.create_default_context(cafile=str(cert))
        for n in range(498):
            self.phone.issue(draft(n), 'phone')
        march_order = draft(498)
        self.desktop.enqueue(march_order)
        with online(self.phone, context, trusted, token) as post:
            receipt = post('/issue', march_order)
            self.assertEqual(receipt['number'], '499')
            self.assertEqual(self.phone.issue(draft(499), 'phone')['number'], '500')
        self.sync()
        old_phone = self.root / 'old-ledger.sqlite3'
        old_replica = self.root / 'old-replica.sqlite3'
        clone(self.phone.ledger, old_phone)
        clone(self.desktop.path, old_replica)
        original_march = queries(self.phone.ledger, 'SELECT snapshot FROM invoices ORDER BY rowid')
        self.clock.advance()
        with self.assertRaises(URLError):
            post('/issue', march_order)
        self.assertEqual(self.phone.issue(draft(500, APRIL), 'phone')['number'], '001')
        for _ in range(3):
            self.reopen()
            self.assertEqual(self.phone.issue(draft(500, APRIL), 'phone')['number'], '001')
            self.assertEqual(self.seq(), [(2026, 501), (2027, 2)])
        self.assertEqual(self.phone.issue(march_order, 'desktop'), receipt)
        self.assertRaises(BillingError, self.phone.issue, {**march_order, 'revision': 2}, 'desktop')
        self.assertRaises(BillingError, self.phone.issue, draft(501), 'phone')
        next_order = draft(501, APRIL)
        self.desktop.enqueue(next_order)
        with online(self.phone, context, trusted, token) as reconnect:
            self.assertEqual(reconnect('/issue', next_order)['number'], '002')
            unread = reconnect('/events', {'after': self.desktop.checkpoint()[0]})
            self.assertEqual([row['payload']['snapshot']['number'] for row in unread], ['001', '002'])
            # Apply the page but drop the reply; a reconnect may replay it byte-for-byte.
            checkpoint = self.desktop.receive(unread, lambda *_: self.fail('Unexpected PDF'))
            self.assertEqual(self.desktop.receive(unread, lambda *_: self.fail('Unexpected PDF')), checkpoint)
            reconnect('/ack', {'seq': checkpoint[0], 'digest': checkpoint[1]})
        sql = 'SELECT year_start, number FROM invoices ORDER BY rowid'
        self.assertEqual(queries(self.phone.ledger, sql), queries(self.desktop.path, sql))
        self.assertEqual(queries(self.phone.ledger, sql),
                         [(2026, f'{i:03}') for i in range(1, 501)] + [(2027, '001'), (2027, '002')])
        self.assertEqual(queries(self.phone.ledger, 'SELECT snapshot FROM invoices ORDER BY rowid')[:500],
                         original_march)
        self.assertEqual(self.seq(), [(2026, 501), (2027, 3)])
        stale = Phone(old_phone, self.phone.anchor, self.epoch, self.clock)
        self.assertRaises(BillingError, stale.issue, draft(502, APRIL), 'phone')
        old = Desktop(old_replica, self.epoch)
        self.desktop = old
        self.sync()
        self.assertEqual(queries(self.phone.ledger, sql), queries(self.desktop.path, sql))

    def test_simultaneous_boundary_requests_commit_once_in_authority_order(self):
        armed, release = Event(), Event()

        def pause(step):
            if step == 'after-anchor':
                armed.set()
                self.assertTrue(release.wait(10))

        with ThreadPoolExecutor(4) as pool:
            march = pool.submit(self.phone.issue, draft(0), 'desktop', pause)
            self.assertTrue(armed.wait(10))
            self.clock.advance()
            april = pool.submit(self.phone.issue, draft(1, APRIL), 'phone')
            repeat = pool.submit(self.phone.issue, draft(1, APRIL), 'phone')
            from_desktop = pool.submit(self.phone.issue, draft(2, APRIL), 'desktop')
            release.set()
            self.assertEqual(march.result()['year_start'], 2026)
            self.assertEqual(april.result(), repeat.result())
            self.assertEqual({april.result()['number'], from_desktop.result()['number']}, {'001', '002'})
        self.assertEqual(self.seq(), [(2026, 2), (2027, 3)])
        self.assertRaises(BillingError, self.phone.issue, draft(3), 'desktop')

    def test_clock_spoofs_timezone_and_reboot(self):
        self.phone.issue(draft(0), 'phone')
        self.clock.instant -= timedelta(days=1)
        self.reopen()
        self.assertRaises(BillingError, self.phone.issue, draft(1, '2027-03-30'), 'phone')
        self.clock.instant += timedelta(days=2)
        self.assertRaises(BillingError, self.phone.issue, draft(1, APRIL), 'phone')
        self.clock.instant = MIDNIGHT
        self.clock.elapsed_ms += 1000
        # Same instant expressed in an overseas device timezone still increments India's April series.
        self.clock.instant = self.clock.instant.astimezone(datetime.fromisoformat('2027-04-01T00:00:00-07:00').tzinfo)
        self.assertEqual(self.clock.instant.date().isoformat(), MARCH)
        self.assertRaises(BillingError, self.phone.issue, draft(1), 'phone')
        self.assertEqual(self.phone.issue(draft(1, APRIL), 'phone')['number'], '001')
        self.clock.boot_id = 'new-boot'
        self.reopen()
        self.assertRaises(BillingError, self.phone.issue, draft(2, APRIL), 'phone')
        self.assertEqual(self.seq(), [(2026, 2), (2027, 2)])

    def test_contiguous_999_to_1000(self):
        for i in range(1000):
            result = self.phone.issue(draft(i), 'phone')
            if i >= 998:
                self.assertEqual(result['number'], str(i + 1))
        self.assertEqual(queries(self.phone.ledger, 'SELECT COUNT(DISTINCT number),COUNT(*) FROM invoices'), [(1000, 1000)])
        self.sync()
        self.assertEqual(queries(self.desktop.path, 'SELECT COUNT(*) FROM invoices'), [(1000,)])

    def test_failed_first_april_write_does_not_consume_001(self):
        self.phone.issue(draft(0), 'phone')
        self.clock.advance()

        def fail(step):
            if step == 'before-anchor':
                raise OSError('Synthetic transaction interruption')

        self.assertRaises(OSError, self.phone.issue, draft(1, APRIL), 'phone', fail)
        self.assertEqual(self.seq(), [(2026, 2)])
        self.reopen()
        self.assertEqual(self.phone.issue(draft(1, APRIL), 'phone')['number'], '001')


if __name__ == '__main__':
    unittest.main(verbosity=2)
