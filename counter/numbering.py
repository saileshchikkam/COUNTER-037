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
