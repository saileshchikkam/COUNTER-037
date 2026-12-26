from contextlib import closing, contextmanager
from datetime import datetime, timezone
from hashlib import file_digest
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
from tempfile import NamedTemporaryFile
from uuid import uuid4

from .domain import (RATES, TEMPLATE, VERSION, BillingError, blank_profile, clean, draft_data,
                     final_values, financial_year, item_data, new_draft, party_data,
                     profile_data, require, validate_party)
from .catalog import remember
from .numbering import (MAX_ORDINAL, display_format, identifier, overlapping_heads, serial_number,
                        starting_serial, validated_config)
from .operating import CANDIDATE, DEVELOPMENT, ENVIRONMENT, PRODUCTION, PRODUCTION_TEMPLATE, check_production_issue, read_environment


SCHEMA = 3
APP_VERSION = '0.1.0'
MIGRATION = '''
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE business_profiles (id INTEGER PRIMARY KEY CHECK(id = 1), snapshot TEXT NOT NULL);
CREATE TABLE customers (id TEXT PRIMARY KEY, name TEXT NOT NULL, snapshot TEXT NOT NULL);
CREATE INDEX customers_name ON customers(name COLLATE NOCASE);
CREATE TABLE products (id TEXT PRIMARY KEY, description TEXT NOT NULL, hsn TEXT NOT NULL,
                       snapshot TEXT NOT NULL, updated TEXT NOT NULL);
CREATE INDEX products_search ON products(description COLLATE NOCASE, hsn);
CREATE TABLE tax_rates (rate INTEGER PRIMARY KEY);
INSERT INTO tax_rates VALUES (5), (18);
CREATE TABLE drafts (id TEXT PRIMARY KEY, revision INTEGER NOT NULL, snapshot TEXT NOT NULL, updated TEXT NOT NULL);
CREATE INDEX drafts_updated ON drafts(updated DESC);
CREATE TABLE invoice_sequences (year TEXT, series TEXT, ordinal INTEGER NOT NULL,
                                PRIMARY KEY(year, series));
CREATE TABLE invoices (id TEXT PRIMARY KEY, number TEXT NOT NULL UNIQUE, year TEXT NOT NULL,
                       issue_date TEXT NOT NULL, created TEXT NOT NULL, finalized TEXT NOT NULL,
                       calculation_version TEXT NOT NULL, template_version TEXT NOT NULL,
                       business TEXT NOT NULL, party TEXT NOT NULL, supply TEXT NOT NULL,
                       gross INTEGER NOT NULL, taxable INTEGER NOT NULL, tax INTEGER NOT NULL,
                       cgst INTEGER, sgst INTEGER, igst INTEGER);
CREATE TABLE invoice_items (invoice_id TEXT REFERENCES invoices(id), position INTEGER,
                            snapshot TEXT NOT NULL, gross INTEGER NOT NULL, PRIMARY KEY(invoice_id, position));
CREATE TABLE invoice_tax (invoice_id TEXT REFERENCES invoices(id), rate INTEGER REFERENCES tax_rates(rate),
                          gross INTEGER NOT NULL, taxable INTEGER NOT NULL, tax INTEGER NOT NULL,
                          cgst INTEGER, sgst INTEGER, igst INTEGER, PRIMARY KEY(invoice_id, rate));
CREATE TABLE documents (invoice_id TEXT PRIMARY KEY REFERENCES invoices(id), status TEXT NOT NULL,
                        location TEXT, checksum TEXT, updated TEXT NOT NULL);
CREATE TABLE audit (id INTEGER PRIMARY KEY, event TEXT NOT NULL, subject TEXT, at TEXT NOT NULL);
CREATE INDEX audit_subject ON audit(event,subject,id);
CREATE TABLE backup_history (id TEXT PRIMARY KEY, destination TEXT NOT NULL, at TEXT NOT NULL);
'''


BOOK_MIGRATION = '''
CREATE INDEX invoices_issue_date ON invoices(issue_date DESC, finalized DESC);
CREATE INDEX drafts_invoice_date ON drafts(json_extract(snapshot, '$.date') DESC);
CREATE TABLE invoice_voids (invoice_id TEXT PRIMARY KEY REFERENCES invoices(id),
                            reason TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE invoice_corrections (invoice_id TEXT PRIMARY KEY REFERENCES invoices(id),
                                 original_id TEXT NOT NULL REFERENCES invoices(id));
'''


def migrate_book(db):
    db.executescript(f'BEGIN IMMEDIATE;\n{BOOK_MIGRATION}\nPRAGMA user_version=2;\nCOMMIT;')


def migrate_display(db):
    db.executescript('''BEGIN IMMEDIATE;
    ALTER TABLE invoices ADD COLUMN display_number TEXT;
    CREATE UNIQUE INDEX invoice_display_year ON invoices(year, coalesce(display_number, number));
    CREATE TABLE invoice_styles (year TEXT NOT NULL, head TEXT NOT NULL, next_serial INTEGER NOT NULL,
                                 snapshot TEXT NOT NULL, last TEXT, PRIMARY KEY(year, head));
    PRAGMA user_version=3;
    COMMIT;''')


def now():
    return datetime.now(timezone.utc).isoformat(timespec='microseconds')


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def file_hash(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def publish_new(temporary, target):
    """Publish a complete file atomically without replacing an existing entry."""
    if os.name == 'nt':
        temporary.rename(target)
    else:
        os.link(temporary, target)


class Store:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / 'counter.sqlite3'
        self.db = self.connect(self.path)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=FULL')
        version = self.db.execute('PRAGMA user_version').fetchone()[0]
        if version > SCHEMA:
            self.close()
            raise BillingError('This database requires a newer version of COUNTER-037.')
        if not version:
            triggers = '\n'.join(
                f"CREATE TRIGGER immutable_{table}_{event} BEFORE {event} ON {table} "
                "BEGIN SELECT RAISE(ABORT, 'Finalized invoice records are immutable'); END;"
                for table in ('invoices', 'invoice_items', 'invoice_tax') for event in ('UPDATE', 'DELETE'))
            self.db.executescript(f'BEGIN IMMEDIATE;\n{MIGRATION}\n{triggers}\nPRAGMA user_version=1;\nCOMMIT;')
        if version < 2:
            migrate_book(self.db)
        if version < 3:
            migrate_display(self.db)

    @staticmethod
    def connect(path):
        db = sqlite3.connect(path, isolation_level=None, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        return db

    def close(self):
        self.db.close()

    @contextmanager
    def transaction(self):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            yield
            self.db.execute('COMMIT')
        except BaseException:
            if self.db.in_transaction:
                self.db.execute('ROLLBACK')
            raise

    def audit(self, event, subject=None):
        self.db.execute('INSERT INTO audit(event,subject,at) VALUES(?,?,?)', (event, subject, now()))

    def setting(self, key, default=None):
        row = self.db.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set_setting(self, key, value):
        self.db.execute('INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                        (key, encode(value)))

    def profile(self):
        row = self.db.execute('SELECT snapshot FROM business_profiles WHERE id=1').fetchone()
        return json.loads(row[0]) if row else blank_profile()

    def save_profile(self, data):
        profile = profile_data(data, complete=True)
        with self.transaction():
            if self.setting(ENVIRONMENT) == PRODUCTION:
                previous = self.profile()
                if any(previous[field] != profile[field] for field in ('gstin', 'state')):
                    self.set_setting('production_activation', None)
            self.db.execute('INSERT INTO business_profiles VALUES(1,?) ON CONFLICT(id) DO UPDATE SET snapshot=excluded.snapshot',
                            (encode(profile),))
            self.audit('profile.updated')
        return profile

    def save_draft(self, data, *, base_revision=None):
        draft = draft_data(data)
        key, revision, snapshot = draft['id'], draft['revision'], encode(draft)
        with self.transaction():
            require(not self.db.execute('SELECT 1 FROM invoices WHERE id=?', (key,)).fetchone(),
                    'This draft has already been issued.')
            previous = self.db.execute('SELECT revision,snapshot FROM drafts WHERE id=?', (key,)).fetchone()
            self.check_draft_available(key)
            self.check_correction(draft, previous)
            if previous and previous['revision'] >= revision:
                require(previous['revision'] == revision and previous['snapshot'] == snapshot,
                        'A newer draft revision is already saved. Reopen the draft to recover it.')
                return
            self.check_draft_revision(previous, base_revision)
            self.db.execute('''INSERT INTO drafts VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                    revision=excluded.revision,snapshot=excluded.snapshot,updated=excluded.updated''',
                            (key, revision, snapshot, now()))
            if previous is None:
                self.audit('draft.created', key)
            self.set_setting('active_draft', key)

    def get_draft(self, key):
        row = self.db.execute('SELECT snapshot FROM drafts WHERE id=?', (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def initial_draft(self):
        key = self.setting('active_draft')
        return self.get_draft(key) or new_draft(self.profile()['state'])

    def recent_drafts(self):
        return [json.loads(row[0]) for row in self.db.execute('SELECT snapshot FROM drafts ORDER BY updated DESC')]

    def discard(self, key, revision=None):
        with self.transaction():
            require(not self.db.execute('SELECT 1 FROM invoices WHERE id=?', (key,)).fetchone(),
                    'Issued invoices cannot be deleted.')
            if revision is not None:
                previous = self.db.execute('SELECT revision FROM drafts WHERE id=?', (key,)).fetchone()
                self.check_draft_revision(previous, revision)
            self.db.execute('DELETE FROM drafts WHERE id=?', (key,))
            if self.setting('active_draft') == key:
                self.set_setting('active_draft', None)
            self.audit('draft.discarded', key)

    def check_draft_available(self, key):
        require(not self.db.execute("SELECT 1 FROM audit WHERE event='draft.discarded' AND subject=?", (key,)).fetchone(),
                'This draft was deleted. Reload Billing Studio before continuing.')

    @staticmethod
    def check_draft_revision(previous, revision):
        if revision is not None:
            require((previous['revision'] if previous else -1) == revision,
                    'This draft changed in another tab. Reload Billing Studio or reopen the saved draft before continuing.')

    def check_correction(self, draft, previous):
        original = draft.get('correction_of')
        if previous:
            require(json.loads(previous['snapshot']).get('correction_of') == original,
                    'A draft’s original invoice cannot be changed.')
        if original:
            found = self.db.execute('SELECT number FROM invoices WHERE id=?', (original,)).fetchone()
            require(found and found['number'].startswith('TST/'), 'Select an original test invoice.')

    def void_test_invoice(self, key, reason):
        reason = clean(reason, 500, 'void reason')
        require(reason, 'Enter a reason for the test void.')
        with self.transaction():
            row = self.db.execute('SELECT number FROM invoices WHERE id=?', (key,)).fetchone()
            require(self.setting('phase_01b_test_data') is True and row and row['number'].startswith('TST/'),
                    'Only issued test invoices can be voided.')
            existing = self.db.execute('SELECT reason FROM invoice_voids WHERE invoice_id=?', (key,)).fetchone()
            if existing:
                require(existing['reason'] == reason, 'This test invoice is already voided.')
                return
            self.db.execute('INSERT INTO invoice_voids VALUES(?,?,?)', (key, reason, now()))
            self.audit('invoice.test-voided', key)

    def save_customer(self, record, key=None):
        party = party_data(record)
        validate_party(party)
        require(party['name'], 'Enter a party name before saving the customer.')
        key = key or str(uuid4())
        self.db.execute('''INSERT INTO customers VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET
                        name=excluded.name,snapshot=excluded.snapshot''', (key, party['name'], encode(party)))
        return key

    def customers(self):
        return [(row['id'], json.loads(row['snapshot'])) for row in
                self.db.execute('SELECT id,snapshot FROM customers ORDER BY name COLLATE NOCASE')]

    def save_product(self, record, key=None):
        item = item_data(record)
        key = key or str(uuid4())
        self.db.execute('''INSERT INTO products VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                        description=excluded.description,hsn=excluded.hsn,snapshot=excluded.snapshot,updated=excluded.updated''',
                        (key, item['description'], item['hsn'], encode({**item, 'quantity': '1'}), now()))
        return key

    def write_catalog(self, kind, key, value):
        if kind == 'products':
            self.db.execute('''INSERT INTO products VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                            description=excluded.description,hsn=excluded.hsn,snapshot=excluded.snapshot,updated=excluded.updated''',
                            (key, value['description'], value['hsn'], encode(value), now()))
        else:
            self.db.execute('''INSERT INTO customers VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET
                            name=excluded.name,snapshot=excluded.snapshot''', (key, value['name'], encode(value)))

    def products(self, *, recent=False):
        if recent:
            rows = self.db.execute('''SELECT i.snapshot FROM invoice_items i JOIN invoices n ON i.invoice_id=n.id
                                   ORDER BY n.finalized DESC,i.position LIMIT 250''')
            seen, items = set(), []
            for row in rows:
                item = json.loads(row[0])
                key = (item['description'].casefold(), item['hsn'])
                if key not in seen:
                    items.append((None, {**item, 'quantity': '1'}))
                    seen.add(key)
            return items
        return [(row['id'], json.loads(row['snapshot'])) for row in
                self.db.execute('SELECT id,snapshot FROM products ORDER BY description COLLATE NOCASE')]

    def numbering_config(self, year, series):
        initial = self.setting('test_sequence_start', 1) if series == 'TST' else 1
        return self.setting(f'numbering.{year}.{series}', {'initial': initial, 'prefix': '', 'padding': 5, 'revision': 0})

    def numbering(self, year, series, proposal=None):
        config = self.numbering_config(year, series)
        row = self.db.execute('SELECT ordinal FROM invoice_sequences WHERE year=? AND series=?', (year, series)).fetchone()
        ordinal = row['ordinal'] if row else None
        last = identifier(series, year, ordinal, config) if row else None
        if row:
            stored = self.db.execute('''SELECT number FROM invoices WHERE year=? AND number LIKE ?
                                       AND display_number IS NULL ORDER BY rowid DESC LIMIT 1''',
                                     (year, series + '/%')).fetchone()
            last = stored['number'] if stored else last
        if proposal is not None:
            require(row is None, 'Numbering is locked because this series has issued an invoice in this financial year.')
            config = {**validated_config(series, year, proposal), 'revision': config['revision']}
        upcoming = ordinal + 1 if row else config['initial']
        return {**config, 'year': year, 'series': series, 'locked': row is not None, 'last': last,
                'next': [identifier(series, year, number, config)
                         for number in range(upcoming, min(upcoming + 5, MAX_ORDINAL + 1))]}

    def configure_numbering(self, year, series, data):
        require(data.get('confirmed') is True, 'Confirm the invoice numbering change before saving.')
        with self.transaction():
            choice = self.numbering(year, series, data)
            require(type(data.get('revision')) is int and choice['revision'] == data['revision'],
                    'Numbering changed in another tab. Reopen Settings before saving.')
            config = {name: choice[name] for name in ('initial', 'prefix', 'padding')}
            self.set_setting(f'numbering.{year}.{series}', {**config, 'revision': choice['revision'] + 1})
            self.audit('numbering.configured', encode({'year': year, 'series': series, **config}))
        return self.numbering(year, series)

    def numbering_style(self, year, series, data=None, *, save=False):
        key = f'invoice_style.{year}.{series}'
        active = self.setting(key, {'head': None, 'revision': 0})
        selected = active['head']
        if data is None and selected is None:
            return {**self.numbering(year, series), 'head': None, 'style_revision': active['revision'], 'mode': 'legacy'}
        if data is None:
            row = self.db.execute('SELECT * FROM invoice_styles WHERE year=? AND head=?', (year, selected)).fetchone()
            head, config, upcoming = selected, json.loads(row['snapshot']), row['next_serial']
        else:
            require(type(data.get('style_revision')) is int and data['style_revision'] == active['revision'],
                    'Numbering changed in another tab. Refresh Settings and try again.')
            head, config = display_format(year, data)
            upcoming = starting_serial(data.get('initial'))
            row = self.db.execute('SELECT * FROM invoice_styles WHERE year=? AND head=?', (year, head)).fetchone()
            for alternative in self.db.execute('SELECT head FROM invoice_styles WHERE year=? AND head<>?', (year, head)):
                require(not overlapping_heads(head, alternative['head']), 'Choose a format that cannot overlap another series this year.')
            if row and row['last'] is not None:
                require(upcoming >= row['next_serial'], 'The next number cannot move backwards.')
                require(config == json.loads(row['snapshot']), 'This series already has a format. Choose a distinct prefix for a new series.')
                if upcoming > row['next_serial']:
                    reason = clean(data.get('reason', ''), 500, 'reconciliation reason')
                    require(reason, 'Explain which intervening paper bills were issued.')
            label = serial_number(head, config, upcoming)
            require(not self.db.execute('SELECT 1 FROM invoices WHERE year=? AND coalesce(display_number,number)=?',
                                        (year, label)).fetchone(), 'That invoice identifier has already been used.')
            if save:
                require(data.get('confirmed') is True, 'Confirm the numbering change before saving.')
                if row and row['last'] is not None and upcoming > row['next_serial']:
                    self.audit('numbering.reconciled', encode(dict(year=year, head=head, first=row['next_serial'],
                                                                   next=upcoming, reason=reason)))
                self.db.execute('''INSERT INTO invoice_styles VALUES(?,?,?,?,NULL)
                                   ON CONFLICT(year,head) DO UPDATE SET next_serial=excluded.next_serial,snapshot=excluded.snapshot''',
                                (year, head, upcoming, encode(config)))
                self.set_setting(key, {'head': head, 'revision': active['revision'] + 1})
                self.audit('numbering.style-selected', encode(dict(year=year, head=head, initial=upcoming, format=config)))
        limit = 10 ** (16 - len(head))
        return {**config, 'initial': str(upcoming), 'year': year, 'series': series, 'head': head,
                'mode': 'custom', 'style_revision': active['revision'], 'locked': bool(row and row['last']),
                'last': row['last'] if row else None,
                'next': [serial_number(head, config, number) for number in range(upcoming, min(upcoming + 5, limit))]}

    def reconcile_legacy_numbering(self, year, series, data, *, save=False):
        active = self.numbering_style(year, series)
        require(active['mode'] == 'legacy' and active['locked'], 'Select the active issued legacy series.')
        require(active['style_revision'] == data.get('style_revision'), 'Refresh Settings before changing numbering.')
        row = self.db.execute('SELECT ordinal FROM invoice_sequences WHERE year=? AND series=?', (year, series)).fetchone()
        upcoming = starting_serial(data.get('initial'))
        reason = clean(data.get('reason', ''), 500, 'reconciliation reason')
        require(row['ordinal'] + 1 < upcoming <= MAX_ORDINAL and reason,
                'Enter a later number and explain which intervening paper bills were issued.')
        if save:
            require(data.get('confirmed') is True, 'Confirm the numbering change before saving.')
            self.db.execute('UPDATE invoice_sequences SET ordinal=? WHERE year=? AND series=?', (upcoming-1, year, series))
            self.set_setting(f'invoice_style.{year}.{series}', {'head': None, 'revision': active['style_revision'] + 1})
            self.audit('numbering.reconciled', encode(dict(year=year, series=series, first=row['ordinal']+1, next=upcoming, reason=reason)))
        config = self.numbering_config(year, series)
        return {**active, 'next': [identifier(series, year, number, config)
                                   for number in range(upcoming, min(upcoming + 5, MAX_ORDINAL + 1))]}

    def finalize(self, record, *, saved_revision=None):
        key = record['id']
        with self.transaction():
            existing = self.invoice(key)
            if existing:
                return existing
            if not self.db.execute('SELECT 1 FROM invoices LIMIT 1').fetchone():
                require(not any((self.root / 'invoices').glob('*/*/*.pdf')),
                        'Original PDFs survive without invoice records. Restore and reconcile numbering before issuing.')
            draft, profile, result = final_values(record, self.profile())
            production = self.setting(ENVIRONMENT) == PRODUCTION
            if production:
                check_production_issue(self, draft, profile)
            previous = self.db.execute('SELECT revision,snapshot FROM drafts WHERE id=?', (key,)).fetchone()
            self.check_draft_available(key)
            self.check_draft_revision(previous, saved_revision)
            self.check_correction(draft, previous)
            if saved_revision is not None:
                require(previous and previous['snapshot'] == encode(draft), 'Save the current draft before issuing.')
            require(not previous or previous['revision'] < draft['revision'] or previous['snapshot'] == encode(draft),
                    'Reopen the newer saved draft before issuing.')
            year = financial_year(draft['date'])
            series = profile['series']
            selected = self.setting(f'invoice_style.{year}.{series}', {}).get('head')
            require(not production or selected is not None, 'Configure and confirm production invoice numbering before issuing.')
            label = None
            if selected is not None:
                style = self.db.execute('SELECT * FROM invoice_styles WHERE year=? AND head=?', (year, selected)).fetchone()
                label = serial_number(selected, json.loads(style['snapshot']), style['next_serial'])
                self.db.execute('UPDATE invoice_styles SET next_serial=next_serial+1,last=? WHERE year=? AND head=?',
                                (label, year, selected))
                number = f'{series}/{key}'
            else:
                config = self.numbering_config(year, series)
                ordinal = self.db.execute('''INSERT INTO invoice_sequences VALUES(?,?,?)
                             ON CONFLICT(year,series) DO UPDATE SET ordinal=ordinal+1 RETURNING ordinal''',
                                      (year, series, config['initial'])).fetchone()[0]
                require(ordinal <= MAX_ORDINAL, 'This invoice series is full for the financial year.')
                number = identifier(series, year, ordinal, config)
            self.write_issued(draft, profile, result, year, number, label, now(),
                              PRODUCTION_TEMPLATE if production else TEMPLATE)
        return self.invoice(key)

    def write_issued(self, draft, profile, result, year, number, label, stamp, template):
        key = draft['id']
        created = self.db.execute('SELECT at FROM audit WHERE event=\'draft.created\' AND subject=? ORDER BY id LIMIT 1',
                                  (key,)).fetchone()
        totals = result['totals']
        self.db.execute('''INSERT INTO invoices (id,number,year,issue_date,created,finalized,
                        calculation_version,template_version,business,party,supply,gross,taxable,tax,cgst,sgst,igst,display_number)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                        (key, number, year, draft['date'], created[0] if created else stamp,
                         stamp, VERSION, template, encode(profile), encode(draft['party']), draft['supply'],
                         *(totals[name] for name in ('gross', 'taxable', 'tax', 'cgst', 'sgst', 'igst')), label))
        self.db.executemany('INSERT INTO invoice_items VALUES(?,?,?,?)',
                            [(key, i, encode(item), result['lines'][i]) for i, item in enumerate(draft['items'])])
        self.db.executemany('INSERT INTO invoice_tax VALUES(?,?,?,?,?,?,?,?)',
                            [(key, *(group[n] for n in ('rate', 'gross', 'taxable', 'tax', 'cgst', 'sgst', 'igst')))
                             for group in result['groups']])
        self.db.execute('INSERT INTO documents VALUES(?,\'pending\',NULL,NULL,?)', (key, stamp))
        if draft.get('correction_of'):
            self.db.execute('INSERT INTO invoice_corrections VALUES(?,?)', (key, draft['correction_of']))
            self.audit('invoice.test-correction-issued', key)
        self.db.execute('DELETE FROM drafts WHERE id=?', (key,))
        if self.setting('active_draft') == key:
            self.set_setting('active_draft', None)
        self.set_setting('active_invoice', key)
        self.audit('invoice.issued', key)
        remember(self, draft, stamp)


    def invoice(self, key):
        row = self.db.execute('SELECT * FROM invoices WHERE id=?', (key,)).fetchone()
        if row is None:
            return None
        lines = list(self.db.execute('SELECT snapshot,gross FROM invoice_items WHERE invoice_id=? ORDER BY position', (key,)))
        groups = [dict(g) for g in self.db.execute('''SELECT rate,gross,taxable,tax,cgst,sgst,igst
                         FROM invoice_tax WHERE invoice_id=? ORDER BY rate''', (key,))]
        document = dict(self.db.execute('SELECT status,location,checksum FROM documents WHERE invoice_id=?', (key,)).fetchone())
        correction = self.db.execute('SELECT original_id FROM invoice_corrections WHERE invoice_id=?', (key,)).fetchone()
        return {'id': key, 'number': row['display_number'] or row['number'], 'year': row['year'], 'date': row['issue_date'], 'reverse': False,
                'tax_type': 'interstate' if row['igst'] is not None else 'intrastate',
                **({'correction_of': correction[0]} if correction else {}),
                'party': json.loads(row['party']), 'profile': json.loads(row['business']), 'supply': row['supply'],
                'items': [json.loads(line['snapshot']) for line in lines], 'document': document,
                'calculation_version': row['calculation_version'], 'template_version': row['template_version'],
                'result': {'lines': [line['gross'] for line in lines], 'groups': groups,
                           'totals': {name: row[name] for name in ('gross', 'taxable', 'tax', 'cgst', 'sgst', 'igst')}}}

    def recent_invoices(self):
        return [(row['id'], row['number'], row['issue_date'], json.loads(row['party'])['name']) for row in
                self.db.execute('SELECT id,coalesce(display_number,number) AS number,issue_date,party FROM invoices ORDER BY finalized DESC')]

    def archived_document(self, invoice):
        previous = invoice['document']
        if previous['status'] != 'ready':
            return None
        path = self.safe_document(self.root, previous['location'])
        if not path.is_file():
            return None
        require(file_hash(path) == previous['checksum'],
                'The archived PDF failed its checksum. Restore a verified backup before opening it.')
        return path

    def archive(self, invoice, generate, *, expected_checksum=None):
        key = invoice['id']
        current = self.invoice(key)
        existing = self.archived_document(current)
        if existing:
            return existing
        relative = Path(current['document']['location'] or
                        Path('invoices', invoice['year'], invoice['date'][:7], invoice['number'].replace('/', '_') + '.pdf'))
        target = self.safe_document(self.root, relative.as_posix())
        temporary = target.with_name(f'.{uuid4().hex}.tmp')
        try:
            if target.exists():
                checksum = current['document']['checksum']
                require(checksum and file_hash(target) == checksum,
                        'An existing original PDF has no matching checksum. It was preserved.')
                with self.transaction():
                    self.mark_archived(key, relative, checksum)
                return target
            target.parent.mkdir(parents=True, exist_ok=True)
            generate(temporary)
            require(temporary.is_file() and temporary.stat().st_size > 100, 'PDF generation produced an empty document.')
            checksum = file_hash(temporary)
            require(expected_checksum is None or checksum == expected_checksum,
                    'The original PDF does not match its signed checksum.')
            # Commit the expected bytes before publishing the file so an interruption is recoverable.
            with self.transaction():
                if target.exists():
                    existing = self.archived_document(self.invoice(key))
                    require(existing, 'The original PDF is being archived. Retry shortly.')
                    return existing
                self.db.execute("UPDATE documents SET status='pending',location=?,checksum=?,updated=? WHERE invoice_id=?",
                                (relative.as_posix(), checksum, now(), key))
            with self.transaction():
                latest = self.invoice(key)['document']
                require(latest['checksum'] == checksum, 'The original PDF is being archived. Retry shortly.')
                try:
                    publish_new(temporary, target)
                except FileExistsError:
                    require(file_hash(target) == checksum, 'An existing original PDF conflicts with the archived copy.')
                self.mark_archived(key, relative, checksum)
            return target
        except (OSError, ValueError, RuntimeError):
            if current['document']['status'] != 'ready':
                self.db.execute("UPDATE documents SET status='failed',updated=? WHERE invoice_id=? AND status<>'ready'", (now(), key))
            raise
        finally:
            temporary.unlink(missing_ok=True)

    def mark_archived(self, key, relative, checksum):
        self.db.execute("UPDATE documents SET status='ready',location=?,checksum=?,updated=? WHERE invoice_id=?",
                        (relative.as_posix(), checksum, now(), key))
        self.audit('pdf.archived', key)

    def backup(self, directory, *, missing_from=None, record=True):
        destination = Path(directory).resolve()
        key = datetime.now().strftime('COUNTER-037-%Y%m%d-%H%M%S-') + uuid4().hex[:6]
        target = destination / key
        staging = destination / ('.' + key)
        require(staging not in self.root.parents, 'Choose a backup destination outside the application data.')
        require(not (destination == self.root or self.root in destination.parents), 'Choose a backup destination outside the application data.')
        staging.mkdir(parents=True)
        try:
            with closing(self.connect(staging / 'counter.sqlite3')) as copy:
                self.db.backup(copy)
                copy.execute('PRAGMA journal_mode=DELETE')
                ready = copy.execute('SELECT location,checksum FROM documents WHERE status=\'ready\'').fetchall()
            for row in ready:
                source = self.safe_document(self.root, row['location'])
                if not source.is_file() and missing_from:
                    source = self.safe_document(missing_from, row['location'])
                require(source.is_file() and file_hash(source) == row['checksum'], 'An archived invoice is missing or damaged. Regenerate it before backup.')
                output = staging / row['location']
                output.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, output)
            files = {file.relative_to(staging).as_posix(): file_hash(file) for file in staging.rglob('*') if file.is_file()}
            manifest = dict(schema=SCHEMA, version=APP_VERSION, at=now(), files=files)
            (staging / 'manifest.json').write_text(encode(manifest), encoding='utf-8')
            self.validate_backup(staging)
            staging.rename(target)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        if record:
            self.db.execute('INSERT INTO backup_history VALUES(?,?,?)', (key, str(target), now()))
            self.audit('backup.created', key)
        return target

    @staticmethod
    def safe_document(root, name):
        require(isinstance(name, str) and re.fullmatch(r'invoices/\d{2}-\d{2}/\d{4}-\d{2}/[A-Z0-9_\-]+\.pdf', name),
                'The backup contains an invalid document path.')
        path = root / name
        require(root in path.parents and path.resolve() == path, 'The backup contains an invalid or redirected document path.')
        return path

    @classmethod
    def validate_backup(cls, directory):
        root = Path(directory).resolve()
        manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
        require(isinstance(manifest, dict) and manifest.get('schema') in (1, 2, SCHEMA) and
                isinstance(manifest.get('files'), dict), 'Unsupported backup schema.')
        files = manifest['files']
        require('counter.sqlite3' in files, 'The backup database is missing.')
        for name, checksum in files.items():
            path = (root / name).resolve() if name == 'counter.sqlite3' else cls.safe_document(root, name)
            require(root in path.parents and path.is_file() and file_hash(path) == checksum,
                    'The backup failed its checksum verification.')
        with closing(sqlite3.connect((root / 'counter.sqlite3').as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
            require(db.execute('PRAGMA integrity_check').fetchall() == [('ok',)] and not db.execute('PRAGMA foreign_key_check').fetchall(),
                    'The backup database failed integrity checks.')
            require(db.execute('PRAGMA user_version').fetchone()[0] == manifest['schema'], 'Unsupported database schema.')
            ready = dict(db.execute('SELECT location,checksum FROM documents WHERE status=\'ready\''))
            require(ready == {k: v for k, v in files.items() if k != 'counter.sqlite3'}, 'The backup document list does not match the database.')
        return manifest

    def check_backup_environment(self, copy, source):
        mode = read_environment(self.db)
        legacy = mode if mode in (DEVELOPMENT, CANDIDATE) and self.db.execute(
            'SELECT 1 FROM backup_history WHERE destination=?', (str(source),)).fetchone() else None
        require(read_environment(copy, legacy=legacy) == mode, 'Open this backup in its original store environment.')
        return mode

    def restore(self, directory, recovery_directory):
        source = Path(directory).resolve()
        manifest = self.validate_backup(source)
        uri = (source / 'counter.sqlite3').as_uri() + '?mode=ro&immutable=1'
        with closing(sqlite3.connect(uri, uri=True)) as copy:
            mode = self.check_backup_environment(copy, source)
            for table in ('invoices', 'invoice_items', 'invoice_tax', 'invoice_voids', 'invoice_corrections'):
                current = {tuple(row) for row in self.db.execute(f'SELECT * FROM {table}')}
                select = '*, NULL' if manifest['schema'] < 3 and table == 'invoices' else '*'
                restored = (set() if manifest['schema'] == 1 and table in ('invoice_voids', 'invoice_corrections')
                            else set(copy.execute(f'SELECT {select} FROM {table}')))
                require(current <= restored, 'This backup would remove or change issued invoices. Open it in a separate data folder.')
            sequences = {(year, series): ordinal for year, series, ordinal in copy.execute('SELECT * FROM invoice_sequences')}
            require(all(sequences.get((year, series), 0) >= ordinal for year, series, ordinal in
                        self.db.execute('SELECT * FROM invoice_sequences')), 'This backup would move an invoice sequence backwards.')
            styles = {(year, head): (serial, config) for year, head, serial, config in copy.execute(
                'SELECT year,head,next_serial,snapshot FROM invoice_styles')} if manifest['schema'] >= 3 else {}
            for year, head, serial, config in self.db.execute('SELECT year,head,next_serial,snapshot FROM invoice_styles'):
                restored_serial, restored_config = styles.get((year, head), (0, None))
                require(restored_serial >= serial and restored_config == config,
                        'This backup would move a configured invoice sequence backwards or change its format.')
            archived = {row[0] for row in copy.execute('SELECT location FROM documents WHERE location IS NOT NULL')}
            surviving = {path.relative_to(self.root).as_posix() for path in (self.root / 'invoices').glob('*/*/*.pdf')}
            require(surviving <= archived, 'This backup omits original PDFs. Reconcile the later documents before restoring.')
        safety = self.backup(recovery_directory, missing_from=source)
        installed = []
        try:
            for name, checksum in manifest['files'].items():
                if name == 'counter.sqlite3':
                    continue
                target = self.safe_document(self.root, name)
                if target.exists():
                    require(file_hash(target) == checksum, 'An existing invoice PDF conflicts with the backup. Restore into a separate data folder.')
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with NamedTemporaryFile(dir=target.parent, prefix='.counter-restore-', delete=False) as output:
                    temporary = Path(output.name)
                try:
                    shutil.copyfile(source / name, temporary)
                    require(file_hash(temporary) == checksum, 'A backup document changed during restoration.')
                    publish_new(temporary, target)
                    installed.append(target)
                finally:
                    temporary.unlink(missing_ok=True)
            with closing(sqlite3.connect(uri, uri=True)) as copy:
                if manifest['schema'] < SCHEMA or mode is not None:
                    with closing(sqlite3.connect(':memory:')) as migrated:
                        copy.backup(migrated)
                        if manifest['schema'] == 1:
                            migrate_book(migrated)
                        if manifest['schema'] < SCHEMA:
                            migrate_display(migrated)
                        if mode is not None:
                            migrated.execute('INSERT OR REPLACE INTO settings VALUES(?,?)', (ENVIRONMENT, encode(mode)))
                        if mode == PRODUCTION:
                            migrated.execute('DELETE FROM settings WHERE key=?', ('production_activation',))
                        migrated.commit()
                        migrated.backup(self.db)
                else:
                    copy.backup(self.db)
        except BaseException:
            for file in installed:
                file.unlink(missing_ok=True)
            raise
        self.audit('backup.restored', source.name)
        return safety
