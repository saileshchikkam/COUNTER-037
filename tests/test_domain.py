import random
import unittest

from counter.domain import (BillingError, amount_words, blank_profile, calculate, final_values, financial_year,
                            money, new_draft)


PROFILE = dict(name='Example Sporting Goods', gstin='37AAAAA0000A1Z0',
               phone='00000 00000', state='37', address='1 Sample Road, Example City', series='DEMO',
               bank='', terms='')


def item(rate=5, quantity='1', price='1000.00', **kw):
    return dict(description='Practice ball', hsn='9506', rate=rate, quantity=quantity,
                price=price, list_price='', unit='PCS', **kw)


class GSTTests(unittest.TestCase):
    def test_five_percent_reference(self):
        result = calculate([item(quantity='4', price='250')])
        self.assertEqual(result['lines'], [100000])
        self.assertEqual(result['groups'], [dict(rate=5, gross=100000, taxable=95238, tax=4762,
                                                  cgst=2381, sgst=2381, igst=None)])

    def test_eighteen_percent_reference(self):
        result = calculate([item(18)])
        self.assertEqual(result['totals'], dict(gross=100000, taxable=84746, tax=15254, cgst=7627, sgst=7627, igst=None))

    def test_mixed_rate_reference(self):
        result = calculate([item(5), item(18)])
        self.assertEqual(result['totals'], dict(gross=200000, taxable=179984, tax=20016, cgst=10008, sgst=10008, igst=None))

    def test_igst(self):
        totals = calculate([item(5)], interstate=True)['totals']
        self.assertEqual(totals, dict(gross=100000, taxable=95238, tax=4762, cgst=None, sgst=None, igst=4762))

    def test_odd_paise_and_grouping(self):
        a = item(5, price='0.10')
        self.assertEqual(calculate([a])['totals']['cgst'], 0)
        result = calculate([a, a])
        self.assertEqual(result['totals'], dict(gross=20, taxable=19, tax=1, cgst=1, sgst=0, igst=None))

    def test_fractional_quantity_and_price(self):
        self.assertEqual(calculate([item(quantity='0.125', price='12.3456')])['lines'], [154])
        self.assertEqual(calculate([item(quantity='1.5', price='1.01')])['lines'], [152])

    def test_zero_and_empty(self):
        result = calculate([item(price='0')])
        self.assertEqual(result['lines'], [0])
        self.assertEqual(result['groups'][0]['tax'], 0)
        self.assertEqual(calculate([])['groups'], [])

    def test_invalid_inputs(self):
        for record in (item(12), item(None), item(quantity='0'), item(quantity='-1'), item(price='-1'),
                       item(price='1e2'), item(price='1.00001'), item(quantity='1000000'), item(price='100000000')):
            with self.subTest(record=record), self.assertRaises(BillingError):
                calculate([record])

    def test_large_valid_amount(self):
        result = calculate([item(quantity='999999', price='99999999')])
        self.assertEqual(result['totals']['gross'], 9_999_989_900_000_100)

    def test_delete_and_rate_change(self):
        a, b = item(5), item(18)
        self.assertEqual([g['rate'] for g in calculate([b])['groups']], [18])
        self.assertEqual([g['rate'] for g in calculate([a, {**b, 'rate': 5}])['groups']], [5])

    def test_words_numbering_and_dates(self):
        self.assertEqual(money(12_345_678_901), '12,34,56,789.01')
        self.assertEqual(amount_words(1_00_00_001_01), 'One Crore One Rupees and One Paisa Only')
        self.assertEqual(financial_year('2027-03-31'), '26-27')
        self.assertEqual(financial_year('2027-04-01'), '27-28')

    def test_unsupported_transaction_types_and_configuration(self):
        draft = {**new_draft(), 'items': [item()]}
        with self.assertRaisesRegex(BillingError, 'supplier GSTIN'):
            final_values(draft, blank_profile())
        with self.assertRaisesRegex(BillingError, 'Reverse-charge'):
            final_values({**draft, 'reverse': True}, PROFILE)
        with self.assertRaisesRegex(BillingError, 'recipient'):
            final_values({**draft, 'supply': '29'}, PROFILE)
        with self.assertRaisesRegex(BillingError, 'UTGST'):
            final_values({**draft, 'supply': '04'}, {**PROFILE, 'state': '04', 'gstin': '04AAAAA0000A1Z0'})
        with self.assertRaisesRegex(BillingError, 'currently being entered'):
            final_values({**draft, 'entry': {'description': 'Pending'}}, PROFILE)

    def test_10000_random_invoices_against_integer_reference(self):
        rng = random.Random(37)
        for trial in range(10_000):
            chosen = []
            amounts = {5: [], 18: []}
            lines = []
            for _ in range(rng.randint(1, 9)):
                qty = rng.randint(1, 999_999_000)
                selling = rng.randint(0, 999_999_990_000)
                rate = rng.choice((5, 18))
                chosen.append(item(rate, f'{qty // 1000}.{qty % 1000:03d}', f'{selling // 10000}.{selling % 10000:04d}'))
                line = (qty * selling + 50_000) // 100_000
                amounts[rate].append(line)
                lines.append(line)
            result = calculate(chosen, interstate=bool(trial % 2))
            totals = result['totals']
            self.assertEqual(result['lines'], lines)
            self.assertEqual(totals['gross'], sum(lines))
            self.assertEqual(totals['gross'], totals['taxable'] + totals['tax'])
            self.assertEqual(totals['tax'], sum(totals[k] or 0 for k in ('cgst', 'sgst', 'igst')))
            for row in result['groups']:
                rate = row['rate']
                gross = sum(amounts[rate])
                taxable = (gross * 200 + 100 + rate) // (2 * (100 + rate))
                self.assertEqual((row['gross'], row['taxable'], row['tax']), (gross, taxable, gross - taxable))
            for key in totals:
                if totals[key] is not None:
                    self.assertEqual(totals[key], sum(row[key] or 0 for row in result['groups']))
