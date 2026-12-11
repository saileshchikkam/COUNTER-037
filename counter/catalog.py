"""Product and customer memory backed by the existing SQLite catalog."""

from collections import Counter
import json
import unicodedata
from uuid import uuid4

from .domain import clean, customer_type, item_data, mobile_key, party_data, require, validate_party


def normalized(value):
    return ' '.join(unicodedata.normalize('NFKC', value).casefold().split())


def digits(value):
    return ''.join(c for c in value if c.isdecimal())


def product_key(value):
    return (normalized(value['description']), value['hsn'], normalized(value['unit']), value['rate'])


def customer_key(value):
    if value['gstin']:
        return ('registration', value['gstin'])
    if value['name'] and value['mobile']:
        return ('contact', normalized(value['name']), mobile_key(value['mobile']))


def entries(store, kind):
    rows = store.products() if kind == 'products' else store.customers()
    return [{**value, 'id': key} for key, value in rows]


def save(store, kind, data, key=None):
    rows = entries(store, kind)
    old = next((row for row in rows if row['id'] == key), {})
    require(key is None or old, 'This catalog entry no longer exists.')
    if kind == 'products':
        value = item_data({**data, 'quantity': '1'})
        for field in ('category', 'aliases'):
            value[field] = clean(data.get(field, old.get(field, '')), 160, field)
        value.update({field: old[field] for field in ('last_price', 'last_used', 'usage') if field in old})
        identity = product_key(value)
        duplicates = [row for row in rows if product_key(row) == identity and row['id'] != key]
    else:
        value = party_data(data)
        validate_party(value)
        require(value['name'], 'Enter a customer name.')
        identity = customer_key(value)
        duplicates = [row for row in rows if identity and customer_key(row) == identity and row['id'] != key
                      and (not old or customer_key(old) != identity)]
        aliases = {tuple(alias) for alias in old.get('past_identities', [])}
        previous = customer_key(old) if old else None
        if previous and previous != identity and not any(
            row['id'] != key and not row.get('archived') and customer_key(row) == previous for row in rows
        ):
            aliases.add(previous)
        if aliases:
            value['past_identities'] = sorted(aliases)
    require(not duplicates, 'This catalog entry already exists. Open it to edit or reactivate it.')
    value['archived'] = bool(old.get('archived'))
    key = key or str(uuid4())
    store.write_catalog(kind, key, value)
    return key


def archive(store, kind, key, archived):
    for value in entries(store, kind):
        if value.pop('id') == key:
            store.write_catalog(kind, key, {**value, 'archived': archived})
            return
    require(False, 'This catalog entry no longer exists.')


def remember(store, draft, stamp):
    products = {}
    for row in entries(store, 'products'):
        products.setdefault(product_key(row), []).append(row)
    counts = Counter(product_key(item) for item in draft['items'])
    latest = {product_key(item): item for item in draft['items']}
    for key, item in latest.items():
        matches = products.get(key, [])
        if len(matches) > 1:
            continue
        row = dict(matches[0]) if matches else {**item, 'quantity': '1'}
        identity = row.pop('id', None) or str(uuid4())
        row.update(last_price=item['price'], last_used=stamp[:10], usage=row.get('usage', 0) + counts[key])
        store.write_catalog('products', identity, row)
    party = draft['party']
    identity = customer_key(party)
    if identity and party['name'] and not any(customer_key(row) == identity for row in entries(store, 'customers')):
        store.write_catalog('customers', str(uuid4()), party)


def suggestions(store, kind, query, field):
    query = normalized(clean(query, 240, 'search'))
    rows = [row for row in entries(store, kind) if not row.get('archived')]
    if kind == 'products':
        keys = ('description', 'aliases', 'hsn') if field == 'description' else (field,)
        if query:
            rows = [row for row in rows if any(query in normalized(row.get(key, '')) for key in keys) or
                    (field == 'price' and query in row.get('last_price', ''))]
        rows.sort(key=lambda row: (row.get('last_used', ''), row.get('usage', 0)), reverse=True)
        if not query:
            frequent = sorted(rows, key=lambda row: row.get('usage', 0), reverse=True)
            rows = list({row['id']: row for row in rows[:4] + frequent[:4] + rows}.values())
        if field == 'hsn':
            unique = {}
            for row in rows:
                if row['hsn']:
                    unique.setdefault(row['hsn'], row)
            rows = list(unique.values())
    else:
        keys = (field,) if field in ('name', 'mobile', 'gstin', 'address') else ('name', 'mobile', 'gstin')
        if query:
            rows = [row for row in rows if any(query in normalized(row[key]) for key in keys) or
                        ('mobile' in keys and digits(query) and
                         (digits(query) in digits(row['mobile']) or mobile_key(query) == mobile_key(row['mobile'])))]
    return rows[:8]


def directory(store, kind):
    rows = entries(store, kind)
    if kind == 'products':
        return rows
    active_phones = Counter(mobile_key(row['mobile']) for row in rows if row['mobile'] and not row.get('archived'))
    active_identities = Counter(customer_key(row) for row in rows if not row.get('archived'))
    past_claims = Counter(tuple(alias) for row in rows if not row.get('archived') for alias in row.get('past_identities', []))
    histories = {}
    for invoice in store.db.execute("""
        SELECT i.id,coalesce(i.display_number,i.number) AS number,i.issue_date,i.party,i.gross FROM invoices i
        WHERE NOT EXISTS (SELECT 1 FROM invoice_voids v WHERE v.invoice_id=i.id)
        ORDER BY i.issue_date DESC,i.finalized DESC
    """):
        identity = customer_key(json.loads(invoice['party']))
        if identity:
            histories.setdefault(identity, []).append(dict(invoice))
    for row in rows:
        identity = customer_key(row)
        row['possible_duplicate'] = bool(row['mobile'] and not row.get('archived') and active_phones[mobile_key(row['mobile'])] > 1)
        row['history_ambiguous'] = bool(identity and active_identities[identity] > 1)
        keys = set() if row['history_ambiguous'] else {identity}
        keys.update(alias for alias in map(tuple, row.get('past_identities', []))
                    if not active_identities[alias] and past_claims[alias] == 1)
        history = sorted((invoice for key in keys for invoice in histories.get(key, [])),
                         key=lambda invoice: (invoice['issue_date'], invoice['number']), reverse=True)
        row['customer_type'] = customer_type(row['gstin'])
        row['total'] = str(sum(invoice['gross'] for invoice in history))
        row['last_purchase'] = history[0]['issue_date'] if history else ''
        row['history'] = [{key: invoice[key] for key in ('id', 'number', 'issue_date')} |
                          {'gross': str(invoice['gross'])} for invoice in history]
    return rows
