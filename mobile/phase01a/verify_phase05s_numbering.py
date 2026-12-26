"""Focused regression checks for protected, revisioned, synchronized linked numbering."""
from contextlib import closing
from mobile.phase01a import verify_phase02
from counter.domain import BillingError


class LinkedNumberingSync(verify_phase02.FinancialPipeline):
    def test_empty_year_allows_format_and_initial_preview_and_queue(self):
        self.assertEqual(self.enroll()[0], 200)
        self.link.start('127.0.0.1')
        year = int(self.witness.today()[:4]) - (int(self.witness.today()[5:7]) < 4)
        preview = self.link.preview_numbering({
            'year': year, 'revision': 1, 'initial': '10', 'padding': 4,
            'pad': True, 'use_prefix': True, 'prefix': 'INV', 'use_year': False, 'separator': '-',
        })
        self.assertEqual(preview['next'][:2], ['INV-0010', 'INV-0011'])
        self.assertFalse(preview['locked'])
        saved = self.link.save_numbering({
            'year': year, 'revision': 1, 'initial': '10', 'padding': 4,
            'pad': True, 'use_prefix': True, 'prefix': 'INV', 'use_year': False, 'separator': '-',
            'confirmed': True,
        })
        self.assertTrue(saved['queued'])
        self.assertEqual(saved['pendingChange']['initial'], 10)
        # Stale revision must be rejected.
        with self.assertRaises(BillingError):
            self.link.preview_numbering({'year': year, 'revision': 99, 'initial': '12'})
        # Sync reply includes the pending numberingRequest for Android validation.
        code, reply = self.signed('exchange', {**self.payload(), 'authorityNext': {'day': self.witness.today(), 'ordinal': 1}})
        self.assertEqual(code, 200)
        self.assertIn('numberingRequest', reply)
        self.assertEqual(reply['numberingRequest']['prefix'], 'INV')

    def test_active_year_locks_format_blocks_rewind_and_requires_reason_for_skip(self):
        self.assertEqual(self.enroll()[0], 200)
        self.link.start('127.0.0.1')
        date = self.witness.today()
        year = int(date[:4]) - (int(date[5:7]) < 4)
        for number in (1, 2, 3):
            self.append(self.invoice('phone', number, date))
        code, _ = self.signed('exchange', {**self.payload(0), 'events': self.events[:3],
                                           'authorityNext': {'day': date, 'ordinal': 4}})
        self.assertEqual(code, 200)
        # Format change on active FY must fail.
        with self.assertRaises(BillingError):
            self.link.preview_numbering({'year': year, 'revision': 1, 'initial': '4', 'padding': 4, 'pad': True})
        # Backward rewind below 004 must fail.
        with self.assertRaises(BillingError):
            self.link.preview_numbering({'year': year, 'revision': 1, 'initial': '3'})
        # Forward skip without reason must fail.
        with self.assertRaises(BillingError):
            self.link.preview_numbering({'year': year, 'revision': 1, 'initial': '10', 'reason': ''})
        # Forward skip with reason succeeds and must require confirmation on save.
        preview = self.link.preview_numbering({'year': year, 'revision': 1, 'initial': '10', 'reason': 'Paper bill reconciliation'})
        self.assertEqual(preview['next'][:2], ['010', '011'])
        self.assertTrue(preview['locked'])
        with self.assertRaises(BillingError):
            self.link.save_numbering({'year': year, 'revision': 1, 'initial': '10', 'reason': 'Paper bill reconciliation', 'confirmed': False})
        saved = self.link.save_numbering({'year': year, 'revision': 1, 'initial': '10', 'reason': 'Paper bill reconciliation', 'confirmed': True})
        self.assertTrue(saved['queued'])
        # Android confirming revision 2 clears the pending Windows request.
        code, reply = self.signed('exchange', {
            **self.payload(3),
            'authorityNext': {'day': date, 'ordinal': 10},
            'numberingConfig': {'year': year, 'revision': 2, 'initial': 10, 'padding': 3, 'pad': True,
                                'use_prefix': False, 'prefix': '', 'use_year': False, 'separator': '-', 'head': '',
                                'reason': 'Paper bill reconciliation'},
        })
        self.assertEqual(code, 200)
        self.assertNotIn('numberingRequest', reply)
        self.assertEqual(reply['numberingConfig']['revision'], 2)
        self.assertEqual(reply['numberingConfig']['initial'], 10)
        with closing(self.witness.connect()) as db:
            self.assertIsNone(db.execute('SELECT 1 FROM numbering_pending WHERE year=?', (year,)).fetchone())
