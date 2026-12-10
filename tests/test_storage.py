from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
from subprocess import run
import sys
from tempfile import TemporaryDirectory
import unittest

from counter.domain import BillingError, new_draft
from counter.storage import SCHEMA, Store
from test_domain import PROFILE, item


def draft():
    return dict(new_draft(), revision=1, date='2026-12-02', items=[item()])


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.scratch = TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)
        self.store = Store(self.root / 'live')
        self.addCleanup(self.store.close)
        self.store.save_profile(PROFILE)

    def test_schema_and_foreign_key_enforcement(self):
        self.assertEqual(self.store.db.execute('PRAGMA user_version').fetchone()[0], SCHEMA)
        self.assertEqual(self.store.db.execute('PRAGMA journal_mode').fetchone()[0], 'wal')
        self.assertEqual(self.store.db.execute('PRAGMA foreign_keys').fetchone()[0], 1)

    def test_latest_draft_and_stale_retry(self):
        doc = draft()
        self.store.save_draft(doc)
        self.store.save_draft(doc)
        self.store.save_draft({**doc, 'revision': 2, 'entry': {'description': 'Unfinished edit'}})
        with self.assertRaises(BillingError):
            self.store.save_draft(doc)
        with self.assertRaises(BillingError):
            self.store.finalize(doc)
        other = Store(self.store.root)
        try:
            self.assertEqual(other.initial_draft()['entry']['description'], 'Unfinished edit')
        finally:
            other.close()

    def test_customer_and_product_persistence(self):
        customer = self.store.save_customer({'name': 'Example Customer'})
        product = self.store.save_product(item())
        other = Store(self.store.root)
        try:
            self.assertEqual(other.customers()[0][0], customer)
            self.assertEqual(other.products()[0][0], product)
            self.assertEqual(other.products()[0][1]['hsn'], '9506')
        finally:
            other.close()

    def test_duplicate_and_concurrent_finalization(self):
        self.store.configure_numbering('26-27', 'DEMO', dict(initial=350, prefix='AB', padding=5,
                                                             revision=0, confirmed=True))
        doc = draft()
        entries = [doc] * 4 + [draft() for _ in range(12)]

        def issue(record):
            db = Store(self.store.root)
            try:
                return db.finalize(record)['number']
            finally:
                db.close()

        with ThreadPoolExecutor(max_workers=4) as pool:
            issued = list(pool.map(issue, entries))
        self.assertEqual(len(set(issued[:4])), 1)
        self.assertEqual({int(n[-5:]) for n in issued}, set(range(350, 363)))
        self.assertEqual(len(self.store.recent_invoices()), 13)

    def test_concurrent_custom_numbering_reuses_duplicate_and_advances_once(self):
        with self.store.transaction():
            self.store.numbering_style('26-27', 'DEMO', dict(initial='998', style_revision=0, confirmed=True,
                                       prefix='', separator='', padding=3, pad=True, use_prefix=False, use_year=False), save=True)
        first = draft()
        requests = [first, first, first, draft(), draft()]

        def issue(record):
            other = Store(self.store.root)
            try:
                return other.finalize(record)['number']
            finally:
                other.close()

        with ThreadPoolExecutor(max_workers=5) as pool:
            results = list(pool.map(issue, requests))
        self.assertEqual(len(set(results[:3])), 1)
        self.assertEqual(set(results), {'998', '999', '1000'})
        self.assertEqual(self.store.numbering_style('26-27', 'DEMO')['next'][0], '1001')

    def test_rollback_after_sequence_allocation(self):
        doc = draft()
        self.store.save_draft(doc)
        self.store.db.execute("CREATE TRIGGER broken BEFORE INSERT ON invoice_items BEGIN SELECT RAISE(ABORT,'disk test'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.finalize(doc)
        self.assertEqual(self.store.recent_invoices(), [])
        self.assertIsNotNone(self.store.get_draft(doc['id']))
        self.store.db.execute('DROP TRIGGER broken')
        self.assertEqual(self.store.finalize(doc)['number'], 'DEMO/26-27/00001')

    def test_archive_recovers_published_bytes_after_interruption(self):
        from unittest.mock import patch
        doc = self.store.finalize(draft())
        with patch.object(self.store, 'mark_archived', side_effect=OSError('interrupted publication')):
            with self.assertRaises(OSError):
                self.store.archive(doc, lambda path: path.write_bytes(b'%PDF-' + b'x' * 150))
        interrupted = self.store.invoice(doc['id'])
        self.assertEqual(interrupted['document']['status'], 'failed')
        path = self.store.archive(interrupted, lambda _: self.fail('The published original must be reused.'))
        self.assertEqual(path.read_bytes(), b'%PDF-' + b'x' * 150)
        self.assertEqual(self.store.invoice(doc['id'])['document']['checksum'], interrupted['document']['checksum'])

    def test_process_exit_after_sequence_allocation_preserves_other_draft(self):
        doc, other = draft(), draft()
        self.store.save_draft(doc)
        self.store.save_draft(other)
        child = """
import os, sys
from pathlib import Path
from counter.storage import Store
store = Store(Path(sys.argv[1]))
store.db.create_function('interrupt', 0, lambda: os._exit(37))
store.db.execute('CREATE TEMP TRIGGER interrupted BEFORE INSERT ON invoice_items BEGIN SELECT interrupt(); END')
store.finalize(store.get_draft(sys.argv[2]), saved_revision=1)
"""
        self.assertEqual(run([sys.executable, '-B', '-c', child, str(self.store.root), doc['id']]).returncode, 37)
        self.assertIsNone(self.store.invoice(doc['id']))
        self.assertEqual(self.store.get_draft(doc['id'])['revision'], 1)
        self.assertEqual(self.store.finalize(doc, saved_revision=1)['number'], 'DEMO/26-27/00001')
        self.assertEqual(self.store.initial_draft()['id'], other['id'])

    def test_issued_snapshot_survives_profile_directory_edits_and_reopen(self):
        doc = draft()
        key = self.store.save_customer({'name': 'Before'})
        value = self.store.save_product(item())
        doc['party']['name'] = 'Before'
        self.store.finalize(doc)
        self.store.save_profile({**PROFILE, 'name': 'After'})
        self.store.save_customer({'name': 'After'}, key)
        self.store.save_product({**item(), 'price': '1'}, value)
        saved = self.store.invoice(doc['id'])
        self.assertEqual(saved['profile']['name'], PROFILE['name'])
        self.assertEqual(saved['party']['name'], 'Before')
        self.assertEqual(saved['result']['totals']['gross'], 100000)
        self.assertEqual(self.store.products(recent=True)[0][1]['price'], '1000.00')
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.db.execute('UPDATE invoice_items SET gross=0')

    def test_archive_failure_and_regeneration(self):
        doc = self.store.finalize(draft())

        def fail(_):
            raise OSError('test disk failure')

        with self.assertRaises(OSError):
            self.store.archive(doc, fail)
        self.assertEqual(self.store.invoice(doc['id'])['document']['status'], 'failed')
        self.assertEqual(self.store.finalize(doc)['number'], doc['number'])
        path = self.store.archive(doc, lambda p: p.write_bytes(b'%PDF-' + b'x' * 150))
        self.assertEqual(path, self.store.archive(doc, fail))
        self.assertEqual(self.store.invoice(doc['id'])['document']['status'], 'ready')

    def test_backup_restore_and_tamper_detection(self):
        doc = self.store.finalize(draft())
        self.store.archive(doc, lambda p: p.write_bytes(b'%PDF-' + b'x' * 150))
        backup = self.store.backup(self.root / 'external')
        manifest = self.store.validate_backup(backup)
        self.assertEqual(len(manifest['files']), 2)
        self.store.save_profile({**PROFILE, 'name': 'Updated'})
        recovered = self.store.restore(backup, self.root / 'recovery')
        self.assertTrue(recovered.is_dir())
        self.assertEqual(self.store.profile()['name'], PROFILE['name'])
        self.assertEqual(self.store.invoice(doc['id'])['number'], doc['number'])
        archived = next(backup.rglob('*.pdf'))
        archived.write_bytes(b'tampered')
        with self.assertRaisesRegex(BillingError, 'checksum'):
            self.store.validate_backup(backup)

    def test_restore_refuses_older_issue_sequence(self):
        backup = self.store.backup(self.root / 'external')
        issued = self.store.finalize(draft())
        with self.assertRaisesRegex(BillingError, 'issued invoices'):
            self.store.restore(backup, self.root / 'recovery')
        self.assertEqual(self.store.invoice(issued['id'])['number'], 'DEMO/26-27/00001')

    def test_orphan_original_blocks_blank_store_issuance_and_older_restore(self):
        snapshot = self.store.backup(self.root / 'backups')
        orphan = self.store.root / 'invoices' / '26-27' / '2026-12' / 'DEMO_26-27_00002.pdf'
        orphan.parent.mkdir(parents=True)
        orphan.write_bytes(b'%PDF-synthetic original')
        with self.assertRaisesRegex(BillingError, 'survive without invoice records'):
            self.store.finalize(draft())
        with self.assertRaisesRegex(BillingError, 'omits original PDFs'):
            self.store.restore(snapshot, self.root / 'recovery')
        self.assertEqual(orphan.read_bytes(), b'%PDF-synthetic original')

    def test_invalid_backup_manifest_is_reported(self):
        (self.root / 'manifest.json').write_text('[]', encoding='utf-8')
        with self.assertRaisesRegex(BillingError, 'Unsupported backup schema'):
            self.store.validate_backup(self.root)

    def test_committed_draft_survives_unexpected_process_exit(self):
        code = '''import os,sys
from counter.storage import Store
from counter.domain import new_draft
s = Store(sys.argv[1]); d = new_draft(); d['entry'] = {'description': 'Recovered'}; s.save_draft(d)
os._exit(37)
'''
        child = run([sys.executable, '-c', code, str(self.store.root)], check=False)
        self.assertEqual(child.returncode, 37)
        other = Store(self.store.root)
        try:
            self.assertEqual(other.initial_draft()['entry']['description'], 'Recovered')
        finally:
            other.close()
