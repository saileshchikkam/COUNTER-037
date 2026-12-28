"""Store identities and the production approval boundary shared by all entry points."""

from datetime import date
import json
import re

from .domain import require


ENVIRONMENT = 'counter_environment'
TEST_SETTING = 'phase_01b_test_data'
DEVELOPMENT = 'development'
CANDIDATE = 'candidate'
PRODUCTION = 'production'
TEST_SERIES = 'TST'
PRODUCTION_SERIES = 'INV'
PRODUCTION_TEMPLATE = 'v1.2-recipient-v1'
# A reviewed release may supply a private policy keyed by the approved supplier GSTIN.
# The standard candidate carries no approvals and cannot issue live invoices.
PRODUCTION_POLICY = None


def read_environment(db, *, legacy=None):
    settings = dict(db.execute('SELECT key,value FROM settings WHERE key IN (?,?)', (ENVIRONMENT, TEST_SETTING)))
    mode = json.loads(settings.get(ENVIRONMENT, 'null'))
    marked_test = settings.get(TEST_SETTING) == 'true'
    if mode is None:
        return legacy if marked_test else None
    require(mode in (DEVELOPMENT, CANDIDATE, PRODUCTION) and marked_test == (mode != PRODUCTION),
            'The store environment is inconsistent. Open a verified backup in its original environment.')
    return mode


def approved_scope(profile):
    # A production policy is supplied only through a reviewed build/configuration.
    # Any incomplete or malformed entry must stay locked, including unsupported rates.
    if not isinstance(PRODUCTION_POLICY, dict):
        return None
    scope = PRODUCTION_POLICY.get(profile.get('gstin'))
    if not isinstance(scope, dict) or scope.get('state') != profile.get('state'):
        return None
    revision = scope.get('revision')
    goods = scope.get('goods')
    if not isinstance(revision, str) or not revision.strip() or not isinstance(goods, dict) or not goods:
        return None
    if not all(isinstance(hsn, str) and re.fullmatch(r'[0-9]{4,8}', hsn)
               and type(rate) is int and rate in (5, 18) for hsn, rate in goods.items()):
        return None
    return scope


def production_status(store):
    profile = store.profile()
    if not profile['name'] or not profile['gstin']:
        return 'setup'
    scope = approved_scope(profile)
    if scope is None:
        return 'approval-required'
    return 'active' if store.setting('production_activation') == [profile['gstin'], scope['revision']] else 'approved'


def production_scope(profile):
    scope = approved_scope(profile)
    require(scope,
            'Production issuance is locked pending owner and accountant approval.')
    return scope


def check_production_issue(store, draft, profile):
    scope = production_scope(profile)
    require(store.setting('production_activation') == [profile['gstin'], scope['revision']],
            'Complete explicit production activation for the approved business before issuing.')
    require(draft.get('transaction') == 'ordinary-domestic-goods',
            'Confirm ordinary domestic goods. Special, SEZ, export and reverse-charge supplies require another workflow.')
    require(draft['date'] == date.today().isoformat(), 'Production invoices must use the current issue date.')
    require(all(scope['goods'].get(item['hsn']) == item['rate'] for item in draft['items']),
            'A product HSN and rate are outside the accountant-approved scope for this business.')
