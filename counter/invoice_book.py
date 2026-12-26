"""Calendar views over saved drafts and immutable invoice snapshots."""

from calendar import monthrange
from datetime import date
import json

from .domain import RATES, calculate, clean, customer_type, mobile_key, require, tax_type


AMOUNTS = ('gross', 'taxable', 'tax', 'cgst', 'sgst', 'igst')
PAGE_SIZE = 50


def months(store, year):
    require(type(year) is int and 2000 <= year <= 2099, 'Select a year from 2000 to 2099.')
    years = store.db.execute("""
        SELECT substr(issue_date,1,4) AS year FROM invoices
        UNION SELECT substr(json_extract(snapshot,'$.date'),1,4) FROM drafts
        ORDER BY year DESC
    """)
    available = [int(row['year']) for row in years]
    summary = [dict(month=month, count=0, gross=0) for month in range(1, 13)]
    rows = store.db.execute("""
        SELECT i.issue_date,i.gross FROM invoices i
        LEFT JOIN invoice_voids v ON v.invoice_id=i.id
        WHERE i.issue_date BETWEEN ? AND ? AND v.invoice_id IS NULL
    """, (f'{year}-01-01', f'{year}-12-31'))
    for row in rows:
        month = summary[int(row['issue_date'][5:7]) - 1]
        month['count'] += 1
        month['gross'] += row['gross']
    return {'years': available, 'months': [money_fields(month) for month in summary]}


def money_fields(row):
    return {key: str(value) if key in AMOUNTS and value is not None else value
            for key, value in row.items()}


def summary(rows):
    issued = [row for row in rows if row['status'] == 'issued']
    return money_fields({'count': len(issued), **{
        key: sum(row[key] for row in issued) for key in ('gross', 'taxable', 'tax')
    }})


def invoice_rows(store, first, last):
    rate_rows = store.db.execute("""
        SELECT t.* FROM invoices i JOIN invoice_tax t ON t.invoice_id=i.id
        WHERE i.issue_date BETWEEN ? AND ?
    """, (first, last))
    taxes = {}
    for row in rate_rows:
        taxes.setdefault(row['invoice_id'], {})[row['rate']] = dict(row)
    counts = store.db.execute("""
        SELECT n.invoice_id, json_extract(n.snapshot,'$.rate') AS rate, count(*) AS lines
        FROM invoices i JOIN invoice_items n ON n.invoice_id=i.id
        WHERE i.issue_date BETWEEN ? AND ? GROUP BY n.invoice_id,rate
    """, (first, last))
    item_rates = {}
    for row in counts:
        item_rates.setdefault(row['invoice_id'], []).append(row['rate'])
        taxes[row['invoice_id']][row['rate']]['lines'] = row['lines']
    rows = store.db.execute("""
        SELECT i.id,coalesce(i.display_number,i.number) AS number,i.issue_date,i.party,i.gross,i.taxable,i.tax,i.igst,
               v.reason,v.at,coalesce(original.display_number,original.number) AS original_number
        FROM invoices i LEFT JOIN invoice_voids v ON v.invoice_id=i.id
        LEFT JOIN invoice_corrections c ON c.invoice_id=i.id
        LEFT JOIN invoices original ON original.id=c.original_id
        WHERE i.issue_date BETWEEN ? AND ? ORDER BY i.issue_date DESC,i.finalized DESC,i.id
    """, (first, last))
    for row in rows:
        rates = taxes.get(row['id'], {})
        yield dict(id=row['id'], number=row['number'], date=row['issue_date'], party=json.loads(row['party']),
                   gross=row['gross'], taxable=row['taxable'], tax=row['tax'], rates=sorted(set(item_rates.get(row['id'], []))),
                   tax_type='interstate' if row['igst'] is not None else 'intrastate',
                   status='voided' if row['at'] else 'issued', void_reason=row['reason'], void_at=row['at'],
                   original_number=row['original_number'], tax_snapshot=rates)


def draft_rows(store, first, last):
    profile = store.profile()
    rows = store.db.execute("""
        SELECT snapshot FROM drafts WHERE json_extract(snapshot,'$.date') BETWEEN ? AND ?
        ORDER BY json_extract(snapshot,'$.date') DESC,updated DESC,id
    """, (first, last))
    for row in rows:
        draft = json.loads(row['snapshot'])
        kind = tax_type(draft, profile)
        yield dict(id=draft['id'], revision=draft['revision'], date=draft['date'], party=draft['party'],
                   gross=calculate(draft['items'], kind == 'interstate')['totals']['gross'],
                   status='draft', tax_type=kind, rates=sorted({item['rate'] for item in draft['items']}))


def gst_breakdown(issued):
    rows = [dict(rate=rate, lines=0, **dict.fromkeys(AMOUNTS, 0)) for rate in RATES]
    for invoice in issued:
        for row in rows:
            snapshot = invoice['tax_snapshot'].get(row['rate'])
            if snapshot:
                for key in (*AMOUNTS, 'lines'):
                    row[key] += snapshot.get(key) or 0
    total = {key: sum(row[key] for row in rows) for key in (*AMOUNTS, 'lines')}
    return [money_fields(row) for row in (*rows, {'rate': None, **total})]


def month_records(store, data, *, export=False):
    year, month = data['year'], data['month']
    require(type(year) is int and 2000 <= year <= 2099, 'Select a year from 2000 to 2099.')
    require(type(month) is int and 1 <= month <= 12, 'Select a calendar month.')
    first = date(year, month, 1).isoformat()
    last = date(year, month, monthrange(year, month)[1]).isoformat()
    filters = data.get('filters', {})
    start, finish = filters.get('from') or first, filters.get('to') or last
    if export and data.get('scope') in ('daily', 'range'):
        low, high = date.fromisoformat(start), date.fromisoformat(finish)
        require(2000 <= low.year <= high.year <= 2099 and 0 <= (high - low).days < 366,
                'Choose an export date range of up to 366 days.')
        require(data['scope'] != 'daily' or low == high, 'Choose one date for a daily export.')
        first, last = start, finish
    require(first <= start <= finish <= last and
            all(date.fromisoformat(day).isoformat() == day for day in (start, finish)),
            'Choose a date range within the selected month.')
    kind, customer, rate, status = (filters.get(name, '') for name in ('tax_type', 'customer', 'rate', 'status'))
    require(kind in ('', 'intrastate', 'interstate') and customer in ('', 'b2b', 'b2c') and
            rate in ('', '5', '18') and status in ('', 'issued', 'draft', 'voided'), 'Choose supported filters.')
    query = clean(filters.get('query', ''), 120, 'search').casefold()
    digits = ''.join(character for character in query if character.isdigit())
    mobile_query = bool(digits) and all(character in '+ ()-0123456789' for character in query)
    page = data.get('page', 1)
    require(type(page) is int and page >= 1, 'Select a valid result page.')
    invoices = list(invoice_rows(store, first, last))
    rows = invoices + (list(draft_rows(store, start, finish)) if status in ('', 'draft') and
                       (not export or status == 'draft') else [])
    rows.sort(key=lambda row: row['date'], reverse=True)
    matched = []
    for row in rows:
        if export and not status and row['status'] != 'issued':
            continue
        party = row['party']
        classification = customer_type(party['gstin'])
        row['customer'] = classification
        if not (start <= row['date'] <= finish) or (status and row['status'] != status):
            continue
        if (kind and row['tax_type'] != kind) or (customer and classification != customer):
            continue
        if rate and int(rate) not in row['rates']:
            continue
        if query and not any(query in value.casefold() for value in
                             (row.get('number', ''), party['name'], party['gstin'], party['mobile'])):
            if not mobile_query or (digits not in ''.join(c for c in party['mobile'] if c.isdigit())
                                    and mobile_key(query) != mobile_key(party['mobile'])):
                continue
        matched.append(row)
    if export:
        return matched
    daily = {}
    for row in matched:
        day = daily.setdefault(row['date'], dict(date=row['date'], count=0, issued_count=0, gross=0))
        day['count'] += 1
        if row['status'] == 'issued':
            day['issued_count'] += 1
            day['gross'] += row['gross']
    page_count = max(1, (len(matched) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(page, page_count)
    visible = []
    for row in matched[(page - 1) * PAGE_SIZE:page * PAGE_SIZE]:
        if not visible or visible[-1]['date'] != row['date']:
            visible.append({**money_fields(daily[row['date']]), 'records': []})
        visible[-1]['records'].append(money_fields({key: value for key, value in row.items() if key != 'tax_snapshot'}))
    return {'monthly': summary(invoices), 'filtered': summary(matched), 'count': len(matched),
            'gst': gst_breakdown(row for row in invoices if row['status'] == 'issued'),
            'days': visible, 'page': page, 'page_count': page_count}
