"""Reconcile a deterministic synthetic year in disposable local storage."""

from collections import Counter
from contextlib import closing
from decimal import Decimal
from io import BytesIO
import json
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import UUID
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from PySide6.QtGui import QGuiApplication
from PySide6.QtPdf import QPdfDocument

from v06_evidence import PROFILE, product
from counter import catalog
from counter.domain import calculate, new_draft
from counter.fonts import load_fonts
from counter.invoice_book import month_records
from counter.sales import reports, workbook
from counter.storage import Store
from counter.web import Billing, open_test_store


def measure(samples, name, operation):
    start = perf_counter()
    result = operation()
    samples.setdefault(name, []).append((perf_counter() - start) * 1000)
    return result


def customer(index):
    identifiers = ('', f'33AAAAA{index:04d}A1Z0', f'37EXM{index:05d}AAAAA')
    return {'name': f'Example Customer {index:03d}', 'address': '10 Sample Street',
            'mobile': f'00000{index:05d}', 'gstin': identifiers[index % 3]}


def dataset(store, samples):
    store.save_profile(PROFILE)
    products = [product(18 if index % 2 else 5, 118 if index % 2 else 105, f'Example Product {index:03d}')
                for index in range(100)]
    for index, item in enumerate(products):
        store.save_product(item, str(UUID(int=3000 + index)))
    parties = [customer(index) for index in range(150)]
    for index, party in enumerate(parties):
        store.save_customer(party, str(UUID(int=4000 + index)))
    expected = dict(count=0, gross=0, taxable=0, tax=0, cgst=0, sgst=0, igst=0)
    classifications = Counter()
    months = [Counter() for _ in range(12)]
    numbers, documents = [], []
    for index in range(1000):
        month = index % 12 + 1
        units = index % 4 + 1
        pair = index % 50 * 2
        copies = 24 if index in (48, 53) else 1
        items = [{**item, 'quantity': str(units)} for item in products[pair:pair + 2]] * copies
        interstate = index % 5 in (2, 3)
        party = parties[index % len(parties)]
        draft = {**new_draft(), 'id': str(UUID(int=index + 1)), 'revision': 1,
                 'date': f'2026-{month:02d}-{index % 28 + 1:02d}', 'party': party,
                 'supply': '33' if interstate else '37', 'items': items}
        totals = {'gross': 22300 * units * copies, 'taxable': 20000 * units * copies,
                  'tax': 2300 * units * copies, 'cgst': 0 if interstate else 1150 * units * copies,
                  'sgst': 0 if interstate else 1150 * units * copies, 'igst': 2300 * units * copies if interstate else 0}
        result = measure(samples, 'GST calculation', lambda: calculate(items, interstate))
        assert {key: value or 0 for key, value in result['totals'].items()} == totals
        invoice = store.finalize(draft)
        assert {key: value or 0 for key, value in invoice['result']['totals'].items()} == totals
        numbers.append(invoice['number'])
        if index % 100 == 0:
            store.void_test_invoice(draft['id'], 'Synthetic benchmark void')
        else:
            classifications[index % len(parties) % 3] += 1
            for key, value in dict(count=1, **totals).items():
                expected[key] += value
                months[month - 1][key] += value
        if index in (1, 48, 53):
            documents.append(invoice)
    for month in range(1, 13):
        store.save_draft({**new_draft(), 'id': str(UUID(int=2000 + month)), 'date': f'2026-{month:02d}-15'})
    assert len(set(numbers)) == 1000
    assert {number.split('/')[1] for number in numbers} == {'25-26', '26-27'}
    assert len(store.products()) == 100 and len(store.customers()) == 150
    return expected, months, classifications, documents


def verify_workbook(content, expected):
    ns = {'x': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
    with ZipFile(BytesIO(content)) as archive:
        index = ET.fromstring(archive.read('xl/workbook.xml'))
        assert [sheet.attrib['name'] for sheet in index.findall('x:sheets/x:sheet', ns)][1] == 'All Invoices'
        rows = [row for row in ET.fromstring(archive.read('xl/worksheets/sheet2.xml')).findall('x:sheetData/x:row', ns)
                if int(row.attrib['r']) >= 9]
        assert len(rows) == expected['count']
        for column, key in zip('IJK', ('gross', 'taxable', 'tax')):
            assert sum(Decimal(cell.findtext('x:v', namespaces=ns)) * 100 for row in rows
                       for cell in row.findall('x:c', ns) if cell.attrib['r'].startswith(column)) == expected[key]


def workload(root):
    samples = {}
    with closing(open_test_store(root / 'live', seed_private=False)) as store:
        expected, monthly, classes, selected = dataset(store, samples)
        for index in range(20):
            products = measure(samples, 'Product suggestions', lambda: catalog.suggestions(
                store, 'products', f'Example Product {index:03d}', 'description'))
            customers = measure(samples, 'Customer search', lambda: catalog.suggestions(
                store, 'customers', f'Example Customer {index:03d}', 'name'))
            assert len(products) == len(customers) == 1
        for month, baseline in enumerate(monthly, 1):
            params = {'year': 2026, 'month': month, 'page': 2}
            data = measure(samples, 'Invoice Book month', lambda: month_records(store, params))
            assert data['page'] == 2 and data['page_count'] == 2
            assert {key: int(value) for key, value in data['monthly'].items()} == {
                key: baseline[key] for key in ('count', 'gross', 'taxable', 'tax')}
        args = {'period': 'calendar', 'date': '2026-12-10'}
        report = measure(samples, 'Annual Business Report', lambda: reports(store, args))
        assert dict(report['totals']) == {'count': expected['count'], **{
            key: str(expected[key]) for key in ('gross', 'taxable', 'tax')}}
        assert [report[key]['count'] for key in ('retail', 'business', 'uin')] == [classes[i] for i in range(3)]
        assert all(int(report['gst'][-1][key]) == expected[key] for key in expected if key != 'count')
        scope = {'scope': 'range', 'year': 2026, 'month': 1, 'filters': {'from': '2026-01-01', 'to': '2026-12-31'}}
        content = measure(samples, 'Annual XLSX export', lambda: workbook(store, scope))
        verify_workbook(content, expected)
        billing = Billing(store)
        pages = []
        for invoice in selected:
            path = measure(samples, 'PDF archive', lambda: billing.archive(invoice))
            pdf = QPdfDocument()
            try:
                assert pdf.load(str(path)) == QPdfDocument.Error.None_
                pages.append(pdf.pageCount())
            finally:
                pdf.close()
        assert pages[0] == 1 and min(pages[1:]) > 1
        backup = measure(samples, 'Primary backup', lambda: store.backup(root / 'backups'))
        assert len(Store.validate_backup(backup)['files']) == 4
        with closing(open_test_store(root / 'restored', seed_private=False)) as destination:
            safety = measure(samples, 'Restore', lambda: destination.restore(backup, root / 'safety'))
            assert Store.validate_backup(safety)['files']
            assert reports(destination, args) == report
            assert len(destination.recent_drafts()) == 12
            for invoice in selected:
                assert destination.archived_document(destination.invoice(invoice['id'])).is_file()
    return {'invoices': 1000, 'products': 100, 'customers': 150, 'voids': 10, 'drafts': 12,
            'pdf_pages': pages, 'issued_totals_paise': expected,
            'customer_classes': dict(zip(('b2c', 'b2b', 'uin'), (classes[i] for i in range(3)))),
            'milliseconds': {name: {'samples': len(values), 'median': round(median(values), 2),
                                    'max': round(max(values), 2)} for name, values in samples.items()}}


if __name__ == '__main__':
    app = QGuiApplication([sys.argv[0]])
    load_fonts(app)
    with TemporaryDirectory(prefix='counter037-workload-') as temporary:
        print(json.dumps(workload(Path(temporary)), indent=2))
