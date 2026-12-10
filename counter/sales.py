"""Sales views and workbook downloads from persisted invoice snapshots."""

from calendar import monthrange
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from io import BytesIO
import json

from .domain import customer_type, require
from .invoice_book import gst_breakdown, invoice_rows, month_records, summary


def periods(rows, size):
    groups = defaultdict(list)
    for row in rows:
        groups[row['date'][:size]].append(row)
    return [{'date': key, **summary(group)} for key, group in sorted(groups.items())]


def reports(store, data):
    chosen = date.fromisoformat(data['date'])
    require(2000 <= chosen.year <= 2099, 'Select a date from 2000 to 2099.')
    period = data['period']
    require(period in ('daily', 'monthly', 'calendar', 'financial', 'range'), 'Select a report period.')
    first = last = chosen
    if period == 'monthly':
        first = chosen.replace(day=1)
        last = chosen.replace(day=monthrange(chosen.year, chosen.month)[1])
    elif period == 'calendar':
        first, last = date(chosen.year, 1, 1), date(chosen.year, 12, 31)
    elif period == 'financial':
        year = chosen.year - (chosen.month < 4)
        first, last = date(year, 4, 1), date(year + 1, 3, 31)
    elif period == 'range':
        last = date.fromisoformat(data['to'])
        require(last.year <= 2099 and 0 <= (last - first).days < 366, 'Choose a date range of up to 366 days.')
    invoices = [row for row in invoice_rows(store, first.isoformat(), last.isoformat()) if row['status'] == 'issued']
    classifications = defaultdict(list)
    for row in invoices:
        classifications[customer_type(row['party']['gstin'])].append(row)
    products = Counter()
    for row in store.db.execute("""
        SELECT n.snapshot FROM invoices i JOIN invoice_items n ON n.invoice_id=i.id
        WHERE i.issue_date BETWEEN ? AND ? AND NOT EXISTS (
            SELECT 1 FROM invoice_voids v WHERE v.invoice_id=i.id)
    """, (first.isoformat(), last.isoformat())):
        item = json.loads(row[0])
        products[item['description']] += 1
    return {'from': first.isoformat(), 'to': last.isoformat(), 'totals': summary(invoices),
            'retail': summary(classifications['b2c']), 'business': summary(classifications['b2b']),
            'uin': summary(classifications['uin']), 'gst': gst_breakdown(invoices),
            'daily': periods(invoices, 10), 'monthly': periods(invoices, 7), 'products': products.most_common(12),
            'recent_invoices': [{'number': row['number'], 'date': row['date'], 'gross': str(row['gross'])}
                                for row in invoices[:10]]}


def workbook(store, data):
    import xlsxwriter
    selected = None
    if data.get('scope') == 'invoice':
        invoice = store.invoice(data['id'])
        require(invoice is not None, 'That issued invoice no longer exists.')
        selected = next(row for row in invoice_rows(store, invoice['date'], invoice['date']) if row['id'] == invoice['id'])
        selected['customer'] = customer_type(selected['party']['gstin'])
        rows = [selected]
    else:
        rows = month_records(store, data, export=True)
    issued = [row for row in rows if row['status'] == 'issued']
    stream = BytesIO()
    with xlsxwriter.Workbook(stream, {'in_memory': True, 'strings_to_formulas': False, 'strings_to_urls': False}) as book:
        header = book.add_format({'bold': True, 'bg_color': '#202630', 'font_color': '#FFFFFF'})
        money = book.add_format({'num_format': '#,##0.00'})
        quantity = book.add_format({'num_format': '#,##0.###'})
        price = book.add_format({'num_format': '#,##0.00##'})
        day = book.add_format({'num_format': 'dd mmm yyyy'})

        def amounts(row, *keys):
            return [Decimal(row[key]) / 100 if row.get(key) is not None else None for key in keys]

        def sheet(name, columns, values):
            tab = book.add_worksheet(name)
            tab.write_row(0, 0, columns, header)
            tab.freeze_panes(1, 0)
            for col, label in enumerate(columns):
                tab.set_column(col, col, max(16, min(32, len(label) + 5)))
            size = 0
            for size, row in enumerate(values, 1):
                for col, value in enumerate(row):
                    if isinstance(value, Decimal):
                        tab.write_number(size, col, float(value), {'Quantity': quantity, 'Unit price incl. GST': price}.get(columns[col], money))
                    elif isinstance(value, date):
                        tab.write_datetime(size, col, value, day)
                    elif isinstance(value, str):
                        tab.write_string(size, col, value)
                    elif value is not None:
                        tab.write(size, col, value)
            tab.autofilter(0, 0, max(1, size), len(columns) - 1)

        def details(row):
            party = row['party']
            return [date.fromisoformat(row['date']), row.get('number', ''), party['name'], party['gstin'], party['mobile'],
                    row['customer'].upper(), row['tax_type'], row['status'], *amounts(row, 'gross', 'taxable', 'tax')]

        columns = ['Date', 'Invoice', 'Party', 'GSTIN / UIN', 'Mobile', 'Customer class', 'Tax type', 'Status',
                   'Gross sales', 'Taxable value', 'Included GST']
        def products():
            for row in ([selected] if selected else issued):
                invoice = store.invoice(row['id'])
                for line, amount in zip(invoice['items'], invoice['result']['lines']):
                    yield [date.fromisoformat(row['date']), row['number'], line['description'], line['hsn'], line['rate'],
                           Decimal(line['quantity']), line['unit'], Decimal(line['price']), Decimal(amount) / 100]

        product_columns = ['Date', 'Invoice', 'Product', 'HSN / SAC', 'GST rate', 'Quantity', 'Unit',
                           'Unit price incl. GST', 'Line gross']
        tax_columns = ['Date', 'Invoice', 'GST rate', 'Gross sales', 'Taxable value', 'CGST', 'SGST', 'IGST', 'Included GST']

        def taxes(rate=None, kind=None):
            for row in ([selected] if selected else issued):
                if kind and row['tax_type'] != kind:
                    continue
                for group in row['tax_snapshot'].values():
                    if rate is None or group['rate'] == rate:
                        yield [date.fromisoformat(row['date']), row['number'], group['rate'],
                               *amounts(group, 'gross', 'taxable', 'cgst', 'sgst', 'igst', 'tax')]

        if selected:
            sheet('Invoice', columns, [details(selected)])
            sheet('Product Details', product_columns, products())
            sheet('GST Breakdown', tax_columns, taxes())
        else:
            totals = summary(issued)
            split = gst_breakdown(issued)[-1]
            filters = data.get('filters', {})
            period = f"{data['year']}-{data['month']:02}"
            low, high = filters.get('from') or period, filters.get('to') or period
            sheet('Monthly Summary', ['From', 'To', 'Issued invoices', 'Exported records', 'Gross sales',
                                      'Taxable value', 'Included GST', 'CGST', 'SGST', 'IGST'],
                  [[low, high, totals['count'], len(rows), *amounts(totals, 'gross', 'taxable', 'tax'),
                    *amounts(split, 'cgst', 'sgst', 'igst')]])
            sheet('All Invoices', columns, map(details, rows))
            book.get_worksheet_by_name('All Invoices').activate()
            sheet('Product Details', product_columns, products())
            sheet('Customer Sales', columns, (details(row) for row in issued if row['customer'] == 'b2c'))
            sheet('Business Sales', columns, (details(row) for row in issued if row['customer'] == 'b2b'))
            for rate in (5, 18):
                sheet(f'GST {rate}%', tax_columns, taxes(rate=rate))
            sheet('CGST and SGST', tax_columns, taxes(kind='intrastate'))
            sheet('IGST', tax_columns, taxes(kind='interstate'))
            sheet('Daily Summary', ['Date', 'Issued invoices', 'Gross sales', 'Taxable value', 'Included GST'],
                  ([date.fromisoformat(row['date']), row['count'], *amounts(row, 'gross', 'taxable', 'tax')]
                   for row in periods(issued, 10)))
    return stream.getvalue()


def workbook_filename(store, data):
    scope = data.get('scope')
    if scope == 'invoice':
        invoice = store.invoice(data['id'])
        require(invoice is not None, 'That issued invoice no longer exists.')
        return f"Invoice-{invoice['number'].replace('/', '_')}.xlsx"
    if scope == 'daily':
        return f"Daily-Sales-{data['filters']['from']}.xlsx"
    if scope == 'range':
        return f"Sales-{data['filters']['from']}-to-{data['filters']['to']}.xlsx"
    suffix = '-Filtered' if scope == 'filtered' else ''
    return f"Invoice-Book-{data['year']}-{data['month']:02}{suffix}.xlsx"
