"""Sales views and workbook downloads from persisted invoice snapshots."""

from calendar import month_name, monthrange
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from io import BytesIO
import json
from hashlib import sha256

from .domain import customer_type, require
from .branding import is_private
from .documents import day_label
from .invoice_book import gst_breakdown, invoice_rows, month_records, summary
from .operating import ENVIRONMENT, PRODUCTION


def report_window(store, data):
    scope = data.get('scope', 'month')
    if scope == 'invoice':
        invoice = store.invoice(data['id'])
        require(invoice, 'That issued invoice no longer exists.')
        day = date.fromisoformat(invoice['date'])
        return day, day, f"Invoice {invoice['number']} — Invoice Details"
    month = date(data['year'], data['month'], 1)
    filters = data.get('filters', {})
    low = date.fromisoformat(filters.get('from') or month.isoformat())
    high = date.fromisoformat(filters.get('to') or month.replace(day=monthrange(month.year, month.month)[1]).isoformat())
    if scope == 'daily':
        title = low.strftime('%d %B %Y') + ' — Daily Sales Report'
    elif scope == 'range':
        period = data.get('report_period')
        if period == 'calendar' and low == date(low.year, 1, 1) and high == date(low.year, 12, 31):
            title = f'{low.year} — Annual Sales Report'
        elif period == 'financial' and low == date(low.year, 4, 1) and high == date(low.year + 1, 3, 31):
            title = f'{low.year}–{high.year % 100:02d} — Financial Year Report'
        else:
            title = f'{low.isoformat()} to {high.isoformat()} — Sales Report'
    else:
        title = f'{month_name[month.month]} {month.year} — {"Filtered" if scope == "filtered" else "Monthly"} Sales Report'
    return low, high, title


def report_brand():
    from PySide6.QtCore import QByteArray, QBuffer, QIODevice
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer
    from .branding import mark_path
    renderer = QSvgRenderer(str(mark_path()))
    require(renderer.isValid(), 'The report logo could not be loaded.')
    image = QImage(60, 60, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    renderer.render(painter)
    painter.end()
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    require(image.save(buffer, 'PNG'), 'The report logo could not be saved.')
    return bytes(buffer.data())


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
    low, high, title = report_window(store, data)
    business = (store.invoice(selected['id'])['profile']['name'] if selected else store.profile()['name']) or 'COUNTER-037'
    logo = report_brand()
    totals = summary(issued)
    stream = BytesIO()
    with xlsxwriter.Workbook(stream, {'in_memory': True, 'strings_to_formulas': False, 'strings_to_urls': False}) as book:
        header = book.add_format({'bold': True, 'bg_color': '#202630', 'font_color': '#FFFFFF',
                                  'align': 'center', 'valign': 'vcenter'})
        banner = book.add_format({'font_size': 16, 'bold': True, 'bg_color': '#EEEEEE', 'valign': 'vcenter'})
        subtitle = book.add_format({'bg_color': '#EEEEEE', 'font_color': '#333333', 'valign': 'vcenter'})
        formats = {}
        for shade in (False, True):
            base = {'bg_color': '#F3F3F3' if shade else '#FFFFFF', 'valign': 'vcenter', 'align': 'left', 'indent': 1}
            formats[shade] = {key: book.add_format({**base, **options}) for key, options in {
                'money': {'num_format': '"₹" #,##0.00'}, 'quantity': {'num_format': '#,##0.###'},
                'price': {'num_format': '"₹" #,##0.00##'}, 'day': {'num_format': 'dd mmm yyyy'},
                'plain': {}, 'wrap': {'text_wrap': True},
            }.items()}

        def amounts(row, *keys):
            return [Decimal(row[key]) / 100 if row.get(key) is not None else None for key in keys]

        def sheet(name, columns, values):
            tab = book.add_worksheet(name)
            tab.hide_gridlines(2)
            for row, value in enumerate((business, ('GST Invoice Register' if store.setting(ENVIRONMENT)==PRODUCTION else 'GST Invoice Register · Development records'), title)):
                tab.set_row(row, 22)
                tab.write_blank(row, 0, None, subtitle)
                tab.merge_range(row, 1, row, len(columns) - 1, value, banner if row == 0 else subtitle)
            mark_file, mark_desc = ('ganesha.png', 'Ganesha mark') if is_private() else ('counter-mark.png', 'COUNTER-037 mark')
            tab.insert_image(0, 0, mark_file, {'image_data': BytesIO(logo), 'x_offset': 10, 'y_offset': 8, 'object_position': 1,
                                                 'description': mark_desc})
            tab.write_row(4, 0, ['Issued invoices', 'Gross sales', 'Taxable value', 'Included GST'], header)
            tab.set_row(4, 22)
            tab.set_row(5, 22)
            tab.write_number(5, 0, totals['count'], formats[False]['plain'])
            for col, value in enumerate(amounts(totals, 'gross', 'taxable', 'tax'), 1):
                tab.write_number(5, col, float(value), formats[False]['money'])
            tab.set_row(7, 22)
            tab.write_row(7, 0, columns, header)
            tab.freeze_panes(8, 0)
            for col, label in enumerate(columns):
                tab.set_column(col, col, 34 if label in ('Party', 'Product') else max(17, len(label) + 3))
            size = 7
            for size, row in enumerate(values, 8):
                tab.set_row(size, 21)
                style = formats[size % 2 == 1]
                for col, value in enumerate(row):
                    label = columns[col]
                    if isinstance(value, Decimal):
                        tab.write_number(size, col, float(value), style[{'Quantity': 'quantity', 'Unit price incl. GST': 'price'}.get(label, 'money')])
                    elif isinstance(value, date):
                        tab.write_datetime(size, col, value, style['day'])
                    elif isinstance(value, str):
                        tab.write_string(size, col, value, style['wrap' if label in ('Party', 'Product') else 'plain'])
                        if label in ('Party', 'Product') and len(value) > 32:
                            tab.set_row(size, min(84, 15 * ((len(value) + 31) // 32)))
                    elif value is not None:
                        tab.write(size, col, value, style['plain'])
                    else:
                        tab.write_blank(size, col, None, style['plain'])
            tab.autofilter(7, 0, max(8, size), len(columns) - 1)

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
            split = gst_breakdown(issued)[-1]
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
    low, high, title = report_window(store, data)
    if scope == 'invoice':
        invoice = store.invoice(data['id'])
        require(invoice is not None, 'That issued invoice no longer exists.')
        return f"Invoice-{invoice['number'].replace('/', '_')} - {day_label(low)}.xlsx"
    if scope == 'daily':
        name = f'{day_label(low)} - Daily Sales'
    elif scope == 'range':
        if 'Annual' in title:
            name = f'{low.year} - Annual Sales'
        elif 'Financial Year' in title:
            name = f'{low.year}-{high.year % 100:02d} - Financial Year Sales'
        else:
            name = f'{low.isoformat()} to {high.isoformat()} - Sales'
    else:
        name = f'{month_name[low.month]} {low.year} - Monthly Sales'
    filters = {key: value for key, value in data.get('filters', {}).items() if value and key not in ('from', 'to')}
    if filters or scope == 'filtered':
        digest = sha256(json.dumps(data.get('filters', {}), sort_keys=True).encode()).hexdigest()[:8]
        name += f' - Filtered {digest}'
    return name + '.xlsx'


def workbook_folder(documents, store, data):
    scope = data.get('scope')
    first, last, title = report_window(store, data)
    if scope in ('daily', 'invoice'):
        return documents.calendar_folder(first.isoformat(), 'Sales Excel Sheets', day=True, create=True)
    if first.strftime('%Y-%m') == last.strftime('%Y-%m'):
        return documents.calendar_folder(first.isoformat(), 'Sales Excel Sheets', create=True)
    if 'Annual' in title:
        return documents.folder('Excel Reports', str(first.year), create=True)
    if 'Financial Year' in title:
        return documents.folder('Excel Reports', f'FY {first.year}-{last.year % 100:02d}', create=True)
    return documents.folder('Excel Reports', 'Date Ranges', create=True)
