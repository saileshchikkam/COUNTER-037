"""Formatting and validation for invoice sequences stored transactionally by Store."""

from datetime import date
import re

from .domain import BillingError, financial_year, require

MAX_ORDINAL = 99999


def year_for_date(value):
    try:
        day = date.fromisoformat(value)
        require(day.isoformat() == value and 2000 <= day.year <= 2099, 'Choose a valid invoice date.')
    except (TypeError, ValueError):
        raise BillingError('Choose a valid invoice date.') from None
    return financial_year(value)


def configured_year(start):
    require(type(start) is int and 1999 <= start <= 2099, 'Enter the year in which April begins the financial year.')
    return f'{start % 100:02d}-{(start + 1) % 100:02d}'


def identifier(series, year, ordinal, config):
    prefix = config['prefix']
    if prefix or len(series) > 4:
        separator = '-' if prefix else ''
        head = f'{series}/{year[:2]}/{prefix}{separator}'
    else:
        head = f'{series}/{year}/'
    number = head + str(ordinal).zfill(config['padding'])
    require(re.fullmatch(r'[A-Z0-9/-]{1,16}', number), 'Use a shorter prefix for the 16-character invoice number limit.')
    return number


def validated_config(series, year, data):
    initial, padding, prefix = data.get('initial'), data.get('padding'), data.get('prefix')
    require(type(initial) is int and 1 <= initial <= MAX_ORDINAL, 'Enter a starting number from 1 to 99,999.')
    require(type(padding) is int and 0 <= padding <= 5, 'Choose between 0 and 5 digits of padding.')
    require(isinstance(prefix, str) and re.fullmatch(r'[A-Za-z0-9]{0,3}', prefix),
            'Use up to three letters or digits for the optional prefix.')
    config = {'initial': initial, 'padding': padding, 'prefix': prefix.upper()}
    identifier(series, year, MAX_ORDINAL, config)
    return config


def display_format(year, data):
    padding = data.get('padding')
    prefix = data.get('prefix', '')
    separator = data.get('separator', '')
    require(type(padding) is int and 1 <= padding <= 6, 'Choose a minimum of 1 to 6 digits.')
    require(separator in ('', '-', '/'), 'Choose a hyphen, slash or no separator.')
    require(all(type(data.get(key)) is bool for key in ('use_prefix', 'use_year', 'pad')),
            'Choose the invoice format options.')
    require(isinstance(prefix, str), 'Enter a valid business prefix.')
    prefix = prefix.upper() if data['use_prefix'] else ''
    require(not data['use_prefix'] or re.fullmatch(r'[A-Z][A-Z0-9-]{0,9}', prefix),
            'Use a prefix starting with a letter, with up to ten letters, digits or hyphens.')
    parts = [part for part in (prefix, year if data['use_year'] else '') if part]
    head = separator.join(parts) + (separator if parts else '')
    require(not head.startswith('TST/'), 'Choose a prefix outside the existing TST format.')
    config = {key: data[key] for key in ('padding', 'use_prefix', 'use_year', 'pad')}
    return head, {**config, 'prefix': prefix, 'separator': separator}


def serial_number(head, config, ordinal):
    number = head + str(ordinal).zfill(config['padding'] if config['pad'] else 1)
    require(re.fullmatch(r'[A-Z0-9/-]{1,16}', number), 'This format exceeds the 16-character invoice-number limit.')
    return number


def starting_serial(value):
    require(type(value) in (int, str) and re.fullmatch(r'[0-9]{1,16}', str(value)), 'Enter a positive invoice number.')
    require(int(value) > 0, 'Enter a positive invoice number.')
    return int(value)


def overlapping_heads(first, second):
    shorter, longer = sorted((first, second), key=len)
    return longer.startswith(shorter) and (shorter == longer or longer[len(shorter):].isdigit())
