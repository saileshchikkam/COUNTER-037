"""Isolated Phase 05S wake, sequence and financial recovery checks."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Event
from time import monotonic, sleep
from uuid import uuid4
from cryptography.hazmat.primitives.asymmetric import ec
from contextlib import closing

from counter.domain import new_draft
from mobile.phase01a import verify_phase02


class Phase05S(verify_phase02.FinancialPipeline):
    def test_authenticated_wake_on_queued_draft(self):
        self.assertEqual(self.enroll()[0], 200)
        self.link.start('127.0.0.1')
        date = self.witness.today()
        code, reply = self.signed('exchange', {**self.payload(), 'authorityNext': {'day': date, 'ordinal': 1}})
        self.assertEqual(code, 200)
        request = {'epoch': self.epoch, 'nonce': str(uuid4()), 'after': reply['wakeRevision']}
        self.assertEqual(self.signed('wake', request, key=ec.generate_private_key(ec.SECP256R1()))[0], 409)
        self.assertEqual(self.signed('wake', {**request, 'after': 'malformed'})[0], 409)
        draft = new_draft('37')
        draft.update(date=date, party={'name':'Example customer','address':'Example address'}, items=[
            dict(description='Example ball',hsn='9506',quantity='1',unit='Nos',price='118',list_price='118',rate=18)])
        self.store.save_draft(draft)
        draft = self.store.get_draft(draft['id'])
        with ThreadPoolExecutor(max_workers=1) as pool:
            waiting = pool.submit(self.signed, 'wake', request)
            deadline = monotonic()+1
            while not self.witness.wait_slot.locked() and monotonic()<deadline:
                sleep(.01)
            self.assertTrue(self.witness.wait_slot.locked())
            start = monotonic()
            self.assertTrue(self.billing.finalize({**draft,'saved_revision':draft['revision']})['pending'])
            code, response = waiting.result(timeout=2)
            latency = monotonic()-start
            self.assertEqual(code,200)
            self.assertEqual(response['nonce'],request['nonce'])
            self.assertNotEqual(response['revision'],request['after'])
            self.assertLess(latency,2)
            print('PHASE05S authenticated queue wake milliseconds:',round(latency*1000,2))
        self.assertEqual(self.billing.action('numbering',{'date':date})['next'],[])
        self.assertEqual(self.signed('wake',request)[0],200)  # wake replay makes no allocation
        self.link.action('link-revoke',{'confirmed':True})
        self.assertEqual(self.signed('wake',request)[0],409)
        with closing(self.witness.connect()) as db:
            self.assertEqual(self.witness.head(db)[0],0)

    def test_current_date_and_last_known_number(self):
        self.assertEqual(self.enroll()[0], 200)
        self.link.start('127.0.0.1')
        date = self.witness.today()
        self.assertEqual(self.billing.new()['date'],date)
        self.assertEqual(self.signed('exchange',{**self.payload(),'authorityNext':{'day':date,'ordinal':1}})[0],200)
        current=self.billing.action('numbering',{'date':date})
        self.assertEqual(current['currentNext'],'001')
        old=self.billing.action('numbering',{'date':'2027-03-30'})
        self.assertTrue(old['dateMismatch'])
        self.assertEqual(old['next'],[])
        self.assertEqual(old['currentNext'],'001')
        self.link.close()
        stale=self.billing.action('numbering',{'date':date})
        self.assertIsNone(stale['currentNext'])
        self.assertEqual(stale['lastKnown'],'001')
        self.clock=datetime(2027,3,31,18,31,tzinfo=timezone.utc)
        self.assertEqual(self.billing.new()['date'],'2027-04-01')
        self.assertIsNone(self.billing.action('numbering',{'date':'2027-04-01'})['lastKnown'])

    def test_ten_offline_receipts_incrementally_reconciled(self):
        self.assertEqual(self.enroll()[0],200)
        self.link.start('127.0.0.1')
        date=self.witness.today()
        for number in range(1,11):
            self.append(self.invoice('phone',number,date))
        for start in (0,4,8):
            body={**self.payload(start),'events':self.events[start:start+4],
                  'authorityNext':{'day':date,'ordinal':11}}
            code,reply=self.signed('exchange',body)
            self.assertEqual(code,200)
            self.assertEqual(reply['cursor'],min(start+4,10))
            self.link.drain(self.billing)
        self.assertEqual(self.billing.action('numbering',{'date':date})['currentNext'],'011')
        self.link.drain(self.billing)
        result=self.link.financial_status(self.store)
        self.assertEqual(result['financialImported'],10)
        self.assertEqual(result['originalsArchived'],10)
        self.assertEqual(self.signed('exchange',{**self.payload(10),'authorityNext':{'day':date,'ordinal':11}})[0],200)
        self.assertEqual(self.link.financial_status(self.store)['financialImported'],10)

    def test_expired_pairing_credential(self):
        self.witness.deadline=monotonic()-1
        self.assertEqual(self.enroll()[0],409)
