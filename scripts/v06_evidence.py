"""Generate isolated V0.6 reconciliation documents and a populated browser fixture."""

from argparse import ArgumentParser
from contextlib import closing
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from PySide6.QtGui import QGuiApplication
from PySide6.QtPdf import QPdfDocument

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from counter.domain import new_draft
from counter.fonts import load_fonts
from counter.sales import workbook
from counter.web import Billing, open_test_store


PROFILE = {'name': 'Example Acceptance Shop', 'address': '1 Sample Road', 'state': '37',
           'gstin': '37AAAAA0000A1Z0', 'series': 'TST'}
RETAIL = {'name': 'Example Retail Buyer', 'address': '4 Sample Road\nSector Two', 'mobile': '99999 00000'}
BUSINESS = {'name': 'Example Business Buyer', 'address': '2 Sample Avenue', 'gstin': '33BBBBB1111B1Z0'}


def product(rate, gross, description):
    return {'description': description, 'hsn': '9506', 'rate': rate, 'quantity': '1',
            'unit': 'piece', 'list_price': '', 'price': str(gross)}


def examples():
    return [
        {**new_draft(), 'date': '2026-12-08', 'party': RETAIL,
         'items': [product(5, 1000, 'Example Cricket Ball'), product(18, 1000, 'Example Training Kit')]},
        {**new_draft(), 'date': '2026-12-09', 'party': BUSINESS, 'supply': '33',
         'items': [product(18, 3000, 'Example Training Kit')]},
        {**new_draft(), 'date': '2026-12-10', 'party': RETAIL,
         'items': [product(5, 500, 'Example Cricket Ball')]},
    ]


def make_evidence(output):
    output.mkdir(parents=True)
    with TemporaryDirectory() as temp, closing(open_test_store(Path(temp), seed_private=False)) as store:
        store.save_profile(PROFILE)
        bridge = Billing(store)
        issued = [bridge.finalize(draft)['record'] for draft in examples()]
        for tag, invoice in zip(('a-mixed', 'b-interstate', 'c-intrastate'), issued):
            pdf, _ = bridge.export(invoice)
            destination = output / f'invoice-{tag}.pdf'
            destination.write_bytes(pdf)
            assert pdf == (store.root / invoice['document']['location']).read_bytes()
            document = QPdfDocument()
            assert document.load(str(destination)) == QPdfDocument.Error.None_ and document.pageCount() == 1
            body = document.getAllText(0).text()
            for expected in (invoice['number'], invoice['party']['name'], 'TEST DOCUMENT', 'Total',
                             *(item['description'] for item in invoice['items'])):
                assert expected in body, expected
            document.close()
        month = bridge.action('book-month', {'year': 2026, 'month': 12, 'filters': {'status': 'issued'}})
        report = bridge.action('reports', {'date': '2026-12-01', 'period': 'monthly'})
        assert month['monthly'] == report['totals'] == {'count': 3, 'gross': '550000', 'taxable': '481840', 'tax': '68160'}
        assert [report['gst'][-1][field] for field in ('cgst', 'sgst', 'igst')] == ['11199', '11198', '45763']
        db_totals = tuple(store.db.execute('SELECT sum(gross),sum(taxable),sum(tax),sum(cgst),sum(sgst),sum(igst) FROM invoices').fetchone())
        assert db_totals == (550000, 481840, 68160, 11199, 11198, 45763)
        params = {'year': 2026, 'month': 12}
        (output / 'monthly-december-2026.xlsx').write_bytes(workbook(store, params))
        (output / 'daily-2026-12-08.xlsx').write_bytes(workbook(store, {**params, 'scope': 'daily',
            'filters': {'from': '2026-12-08', 'to': '2026-12-08'}}))
        (output / 'individual-mixed-invoice.xlsx').write_bytes(workbook(store, {'scope': 'invoice', 'id': issued[0]['id']}))
        (output / 'reconciliation.json').write_text(json.dumps({'totals': report['totals'], 'gst': report['gst']}, indent=2))


def seed_browser(root):
    root.mkdir(parents=True)
    with closing(open_test_store(root, seed_private=False)) as store:
        store.save_profile(PROFILE)
        bridge = Billing(store)
        for index in range(52):
            store.finalize({**new_draft(), 'date': '2026-12-05', 'party': RETAIL,
                            'items': [product(5, 100 + index, 'Example Cricket Ball')]})
        for example in examples():
            bridge.finalize(example)
        bridge.finalize({**new_draft(), 'date': '2026-12-12',
                         'party': {**RETAIL, 'name': 'Example Multipage Buyer'},
                         'items': [product(18, 100, 'Example Training Kit')] * 30})
        voided = bridge.finalize({**new_draft(), 'date': '2026-12-11', 'party': RETAIL,
                                  'items': [product(5, 250, 'Example Cricket Ball')]})['record']
        store.void_test_invoice(voided['id'], 'Synthetic cancelled order')
        store.save_draft({**new_draft(), 'date': '2026-12-13', 'party': {**RETAIL, 'name': 'Disposable Synthetic Draft'}})


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--browser-root', type=Path)
    args = parser.parse_args()
    app = QGuiApplication([])
    load_fonts(app)
    make_evidence(args.output.resolve())
    if args.browser_root:
        seed_browser(args.browser_root.resolve())
    print('Verified reconciliation and generated isolated samples.')
