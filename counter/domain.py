from datetime import date
from decimal import Decimal, ROUND_HALF_UP
import re
from uuid import uuid4


VERSION = 'inclusive-group-v1'
TEMPLATE = 'v1.2-measured'
RATES = (5, 18)
STATES = dict(line.split(' ', 1) for line in '''01 Jammu and Kashmir
02 Himachal Pradesh
03 Punjab
04 Chandigarh
05 Uttarakhand
06 Haryana
07 Delhi
08 Rajasthan
09 Uttar Pradesh
10 Bihar
11 Sikkim
12 Arunachal Pradesh
13 Nagaland
14 Manipur
15 Mizoram
16 Tripura
17 Meghalaya
18 Assam
19 West Bengal
20 Jharkhand
21 Odisha
22 Chhattisgarh
23 Madhya Pradesh
24 Gujarat
26 Dadra and Nagar Haveli and Daman and Diu
27 Maharashtra
29 Karnataka
30 Goa
31 Lakshadweep
32 Kerala
33 Tamil Nadu
34 Puducherry
35 Andaman and Nicobar Islands
36 Telangana
37 Andhra Pradesh
38 Ladakh'''.splitlines())
UTGST = {'04', '26', '31', '35', '38'}
GSTIN = re.compile(r'[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]')
UIN = re.compile(r'[0-9]{2}[A-Z]{3}[0-9]{5}[A-Z0-9]{5}')


class BillingError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise BillingError(message)


def clean(value, limit, label):
    require(isinstance(value, str), f'Check {label}. Enter text.')
    value = value.replace('\r\n', '\n').replace('\r', '\n').strip()
    require(len(value) <= limit, f'Check {label}. Maximum {limit} characters.')
    require(not any(ord(c) < 32 and c != '\n' for c in value), f'Check {label} for unsupported characters.')
    return value


def normalize(record, fields):
    return {key: clean(record.get(key, ''), limit, label) for key, limit, label in fields}


PARTY_FIELDS = [('name', 100, 'party name'), ('address', 240, 'party address'),
                ('mobile', 22, 'party mobile'), ('gstin', 15, 'GSTIN / UIN')]
PROFILE_FIELDS = [('name', 100, 'business name'), ('address', 240, 'business address'),
                  ('phone', 25, 'cell number'), ('gstin', 15, 'business GSTIN'),
                  ('state', 2, 'supplier state'), ('series', 5, 'invoice series'),
                  ('bank', 200, 'bank details'), ('terms', 440, 'terms and conditions')]
ITEM_FIELDS = [('description', 240, 'description'), ('hsn', 8, 'HSN/SAC'),
               ('quantity', 15, 'quantity'), ('unit', 12, 'unit'),
               ('list_price', 15, 'list price'), ('price', 15, 'selling price')]


def party_data(record):
    party = normalize(record, PARTY_FIELDS)
    party['gstin'] = party['gstin'].upper()
    return party


def customer_type(identifier):
    if not identifier:
        return 'b2c'
    if identifier[:2] in STATES:
        if GSTIN.fullmatch(identifier):
            return 'b2b'
        if UIN.fullmatch(identifier):
            return 'uin'
    return 'invalid'


def mobile_key(value):
    digits = ''.join(c for c in value if c in '0123456789')
    if value.lstrip().startswith('+'):
        if re.fullmatch(r'91[6-9]\d{9}', digits):
            return digits[2:]
        return '+' + digits
    if re.fullmatch(r'0[6-9]\d{9}', digits):
        return digits[1:]
    return digits


def validate_party(party):
    identifier = party['gstin']
    if identifier:
        require(customer_type(identifier) in ('b2b', 'uin'),
                'Enter a valid GSTIN / UIN format.')
    if party['mobile']:
        key = mobile_key(party['mobile'])
        require(re.fullmatch(r'\+?[0-9 ()-]{7,22}', party['mobile']) and
                re.fullmatch(r'(?:\+[1-9][0-9]{6,14}|[0-9]{7,15})', key),
                'Enter a valid party mobile number.')


def profile_data(record, *, complete=False):
    profile = normalize(record, PROFILE_FIELDS)
    profile['gstin'] = profile['gstin'].upper()
    profile['series'] = profile['series'].upper()
    require(profile['state'] in STATES, 'Select the supplier state.')
    require(re.fullmatch(r'[A-Z0-9]{1,5}', profile['series']), 'Use 1 to 5 letters or digits for the invoice series.')
    if complete or profile['gstin']:
        require(GSTIN.fullmatch(profile['gstin']), 'Enter the supplier GSTIN in Business setup.')
        require(profile['gstin'][:2] == profile['state'], 'Supplier GSTIN and supplier state must agree.')
    if complete:
        require(profile['name'] and profile['address'], 'Enter the business name and address in Business setup.')
    return profile


def blank_profile():
    return profile_data({'state': '37', 'series': 'SGS'})


def new_draft(state='37'):
    return {'id': str(uuid4()), 'revision': 0, 'date': date.today().isoformat(), 'supply': state,
            'reverse': False, 'party': party_data({}), 'items': [], 'entry': {}, 'edit_index': -1}


def draft_data(record):
    key = record.get('id', '')
    require(isinstance(key, str) and re.fullmatch(r'[0-9a-f-]{36}', key), 'Invalid draft ID.')
    revision = record.get('revision')
    require(type(revision) is int and 0 <= revision < 2**52, 'Invalid draft revision.')
    require(record['supply'] in STATES, 'Select a place of supply.')
    require(type(record['reverse']) is bool, 'Select reverse charge.')
    require(re.fullmatch(r'\d{4}-\d{2}-\d{2}', record['date']), 'Select the invoice date.')
    try:
        invoice_date = date.fromisoformat(record['date'])
    except ValueError:
        raise BillingError('Enter a valid calendar date for this invoice.') from None
    require(2000 <= invoice_date.year <= 2099, 'Invoice date must be between 2000 and 2099.')
    require(len(record['items']) <= 250, 'An invoice can contain up to 250 products.')
    entry = record.get('entry') or {}
    edit_index = record.get('edit_index', -1)
    require(type(edit_index) is int and (edit_index == -1 or 0 <= edit_index < len(record['items'])),
            'Invalid product edit index.')
    options = {}
    if record.get('transaction') is not None:
        require(record['transaction'] in ('ordinary-domestic-goods', ''),
                'Special, SEZ, export and reverse-charge supplies require another workflow.')
        options['transaction'] = record['transaction']
    if record.get('tax_type') is not None:
        require(record['tax_type'] in ('intrastate', 'interstate'), 'Select a supported tax type.')
        options['tax_type'] = record['tax_type']
    if record.get('correction_of') is not None:
        parent = record['correction_of']
        require(isinstance(parent, str) and re.fullmatch(r'[0-9a-f-]{36}', parent) and parent != key,
                'Invalid original invoice.')
        options['correction_of'] = parent
    return {**{k: record[k] for k in ('id', 'revision', 'date', 'supply', 'reverse')},
            **options,
            'party': party_data(record['party']), 'items': [item_data(item) for item in record['items']],
            'entry': {**normalize(entry, ITEM_FIELDS), 'rate': entry.get('rate') if entry.get('rate') in RATES else None},
            'edit_index': edit_index}


def decimal(value, places, cap, label, *, positive=False):
    require(re.fullmatch(rf'\d{{1,10}}(?:\.\d{{1,{places}}})?', value), f'Enter a valid {label} (up to {places} decimal places).')
    amount = Decimal(value)
    require(amount <= cap and (not positive or amount > 0), f'{label.capitalize()} is outside the supported range.')
    return amount


def item_data(record):
    item = normalize(record, ITEM_FIELDS)
    require(item['description'] and item['unit'], 'Enter the product description and unit.')
    require(re.fullmatch(r'[0-9]{4,8}', item['hsn']), 'Enter a 4–8 digit HSN/SAC code.')
    require(type(record.get('rate')) is int and record['rate'] in RATES, 'Select 5% or 18% GST.')
    decimal(item['quantity'], 3, 999999, 'quantity', positive=True)
    decimal(item['price'], 4, 99999999, 'selling price')
    if item['list_price']:
        decimal(item['list_price'], 4, 99999999, 'list price')
    return {**item, 'rate': record['rate']}


def rounded(value):
    return int(value.to_integral_value(rounding=ROUND_HALF_UP))


def calculate(items, interstate=False):
    lines = []
    grouped = {rate: [] for rate in RATES}
    for raw in items:
        item = item_data(raw)
        gross = rounded(Decimal(item['quantity']) * Decimal(item['price']) * 100)
        lines.append(gross)
        grouped[item['rate']].append(gross)
    groups = []
    for rate, amounts in grouped.items():
        if not amounts:
            continue
        gross = sum(amounts)
        taxable = rounded(Decimal(gross) * 100 / (100 + rate))
        tax = gross - taxable
        cgst = None if interstate else (tax + 1) // 2
        groups.append(dict(rate=rate, gross=gross, taxable=taxable, tax=tax, cgst=cgst,
                           sgst=None if interstate else tax - cgst, igst=tax if interstate else None))
    totals = {key: sum(group[key] for group in groups if group[key] is not None)
              for key in ('gross', 'taxable', 'tax', 'cgst', 'sgst', 'igst')}
    for key in (('cgst', 'sgst') if interstate else ('igst',)):
        totals[key] = None
    return {'lines': lines, 'groups': groups, 'totals': totals}


def tax_type(draft, profile):
    return draft.get('tax_type') or ('intrastate' if draft['supply'] == profile['state'] else 'interstate')


def final_values(draft, profile):
    draft = draft_data(draft)
    profile = profile_data(profile, complete=True)
    require(not draft['reverse'], 'Reverse-charge invoices require a separate tax workflow.')
    require(draft['items'], 'Add at least one product.')
    require(not any(draft['entry'].values()) and
            draft['edit_index'] == -1, 'Add or clear the product currently being entered before issuing.')
    party = draft['party']
    validate_party(party)
    interstate = draft['supply'] != profile['state']
    require(tax_type(draft, profile) == ('interstate' if interstate else 'intrastate'),
            'Select IGST for a different supplier state and place of supply.'
            if interstate else 'Select CGST + SGST when the supplier state and place of supply match.')
    require(interstate or profile['state'] not in UTGST, 'Local UTGST is outside the current invoice template.')
    result = calculate(draft['items'], interstate)
    require(result['totals']['gross'] > 0, 'The invoice total must be greater than ₹0.00.')
    if party['gstin'] or interstate or result['totals']['gross'] >= 5_000_000:
        require(party['name'] and party['address'], 'Enter the recipient name and address for this invoice.')
    return draft, profile, result


def financial_year(value):
    issued = date.fromisoformat(value)
    start = issued.year - (issued.month < 4)
    return f'{start % 100:02d}-{(start + 1) % 100:02d}'


def money(paise, *, grouping=True):
    if paise is None:
        return ''
    rupees, fraction = divmod(paise, 100)
    value = str(rupees)
    if grouping and len(value) > 3:
        head, tail = value[:-3], value[-3:]
        value = ','.join([head[:len(head) % 2]] + re.findall('..', head[len(head) % 2:]) + [tail]).lstrip(',')
    return f'{value}.{fraction:02d}'


WORDS = ('Zero One Two Three Four Five Six Seven Eight Nine Ten Eleven Twelve Thirteen Fourteen '
         'Fifteen Sixteen Seventeen Eighteen Nineteen').split()
TENS = 'x x Twenty Thirty Forty Fifty Sixty Seventy Eighty Ninety'.split()


def number_words(number):
    if number < 20:
        return WORDS[number]
    for scale, label in ((10_000_000, 'Crore'), (100_000, 'Lakh'), (1000, 'Thousand'), (100, 'Hundred')):
        if number >= scale:
            quotient, rest = divmod(number, scale)
            return f'{number_words(quotient)} {label}' + (f' {number_words(rest)}' if rest else '')
    tens, unit = divmod(number, 10)
    return TENS[tens] + (f' {WORDS[unit]}' if unit else '')


def amount_words(paise):
    rupees, fraction = divmod(paise, 100)
    main = f'{number_words(rupees)} Rupee' + ('s' if rupees != 1 else '')
    if fraction:
        main += f' and {number_words(fraction)} ' + ('Paisa' if fraction == 1 else 'Paise')
    return main + ' Only'
