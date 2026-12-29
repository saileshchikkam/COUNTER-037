"""Local, test-only web bridge for Billing Studio."""

from argparse import ArgumentParser
from base64 import b64encode
from collections import deque
from contextlib import closing, nullcontext
from datetime import datetime, timezone
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, HTTPServer
from html import escape
import json
import os
from hmac import compare_digest
from hashlib import sha256
from mimetypes import guess_type
from pathlib import Path
from time import monotonic
import re
import shutil
import sqlite3
import sys
import unicodedata
from urllib.parse import quote
from uuid import uuid4

from PySide6.QtCore import QBuffer, QIODevice, QLockFile, QSize
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtPdf import QPdfDocument

from .renderer import HEIGHT, WIDTH, Document, FONT_SCALE, LEFT_ALIGN, export_pdf, face, render, wrapped_layout, write_pdf
from .domain import STATES, TEMPLATE, BillingError, draft_data, final_values, item_data, new_draft, party_data, require
from .documents import Documents, READABLE_LAYOUTS, customer_first_pdf_name
from .branding import edition_name, mark_path, mark_style
from .edition import edition_config
from .numbering import configured_year, year_for_date
from .fonts import load_fonts
from . import catalog
from .invoice_book import month_records, months
from .sales import reports, workbook, workbook_filename, workbook_folder
from .vault import Vault
from .storage import Store, file_hash
from .operating import (CANDIDATE, DEVELOPMENT, ENVIRONMENT, PRODUCTION, PRODUCTION_SERIES, PRODUCTION_TEMPLATE,
                        TEST_SERIES, TEST_SETTING, production_scope, production_status, read_environment)


PROJECT = Path(__file__).resolve().parents[1]
DIST = PROJECT / 'dist'
PRIVATE = PROJECT / 'private' / 'phase-01b'
APP_DATA = Path(os.environ['LOCALAPPDATA']) / 'COUNTER-037' if 'LOCALAPPDATA' in os.environ else PRIVATE
DEFAULT_PORT = 3037
ADDRESS_WARNING = 'The recipient address exceeds the approved invoice area. Shorten it or remove extra line breaks before issuing or exporting.'
MAX_BODY = 800_000
DEFAULT_APPEARANCE = {'text': 'default', 'density': 'comfortable', 'reduce': False}


def party_address_fits(value):
    if not value:
        return True
    # Match the approved recipient field at the renderer's minimum text size.
    scale = FONT_SCALE
    _, height = wrapped_layout(value, 256 * scale, face(6.5), LEFT_ALIGN)
    return height <= 20 * scale
AMOUNTS = ('gross', 'taxable', 'tax', 'cgst', 'sgst', 'igst')


def wire_result(result):
    def group(values):
        return {key: str(value) if key in AMOUNTS and value is not None else value
                for key, value in values.items()}

    return {'lines': [str(paise) for paise in result['lines']],
            'groups': [group(values) for values in result['groups']], 'totals': group(result['totals'])}


def wire_record(record):
    return {**record, 'result': wire_result(record['result'])} if 'result' in record else record


def document_image(document, requested_page):
    page = min(max(0, requested_page), len(document.pages) - 1)
    image = QImage(WIDTH, HEIGHT, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    try:
        render(painter, document, page)
    finally:
        painter.end()
    return {'page': page, 'pages': len(document.pages), 'image': png_data(image)}


def png_data(image):
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    require(image.save(buffer, 'PNG'), 'Could not render the invoice preview.')
    return b64encode(bytes(buffer.data())).decode('ascii')


def open_environment(root, mode, *, seed_private=False, create=False, legacy=False):
    path = root / 'counter.sqlite3'
    if path.exists():
        require(path.resolve() == path, 'The database path is redirected.')
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as existing:
            require(read_environment(existing, legacy=mode if legacy and mode != PRODUCTION else None) == mode,
                    'This database belongs to a different store environment.')
    else:
        require(create and (not root.exists() or not any(entry.name in ('counter.sqlite3-wal', 'counter.sqlite3-shm', 'invoices')
                for entry in root.iterdir())), 'The configured database is missing. Recover or reconnect its original store.')
    store = Store(root)
    try:
        with store.transaction():
            store.set_setting(TEST_SETTING, mode != PRODUCTION)
            store.set_setting(ENVIRONMENT, mode)
        profile_path = PRIVATE / 'supplier-test-profile.json'
        if seed_private and edition_config()['editionId'] == 'private' and not store.profile()['name'] and profile_path.is_file():
            store.save_profile({**json.loads(profile_path.read_text(encoding='utf-8')), 'series': TEST_SERIES})
        if not store.setting('catalog_history_v1'):
            with store.transaction():
                if not store.setting('catalog_history_v1'):
                    rows = store.db.execute("SELECT id,party,finalized FROM invoices ORDER BY finalized,id")
                    for row in rows:
                        items = [json.loads(item[0]) for item in store.db.execute(
                            'SELECT snapshot FROM invoice_items WHERE invoice_id=? ORDER BY position', (row['id'],))]
                        catalog.remember(store, {'party': json.loads(row['party']), 'items': items}, row['finalized'])
                    store.set_setting('catalog_history_v1', True)
        return store
    except BaseException:
        store.close()
        raise


def open_test_store(root, *, seed_private=True):
    return open_environment(root, DEVELOPMENT, seed_private=seed_private, create=True, legacy=True)


class Billing:
    def __init__(self, store, document_root=None, *, mobile_link=None, edition=None):
        self.store = store
        self.mobile_link = mobile_link
        self.edition = edition or edition_config()
        self.installed = document_root is not None
        self.mode = store.setting(ENVIRONMENT, DEVELOPMENT)
        self.testing = self.mode != PRODUCTION
        self.series = TEST_SERIES if self.testing else PRODUCTION_SERIES
        folder = document_root or (APP_DATA / 'COUNTER-037 Data' if store.root in ((APP_DATA / 'browser-dev').resolve(),
                  (PRIVATE / 'browser-dev').resolve()) else store.root.parent / f'{store.root.name} Documents')
        self.documents = Documents(folder)
        self.backups = folder / 'Backup Archives'
        self.recovery = folder / 'Recovery Copies'
        self.vault = Vault(store, self.backups, store.root.parent / f'{store.root.name}-backups' if not self.installed else None,
                           environment=self.mode)
        self.linked_vault = None
        self.private_updates = None
        if mobile_link:
            from .private_recovery import LinkedVault
            self.linked_vault = LinkedVault(self)
        if mobile_link or (self.installed and self.edition['editionId'] == 'public'):
            from .private_update import UpdateTask
            schema = store.db.execute('PRAGMA user_version').fetchone()[0]
            os_build = sys.getwindowsversion().build if sys.platform == 'win32' else 0
            trust_root = Path(sys._MEIPASS) if getattr(sys, 'frozen', False) else store.root.parent
            cfg_name = f"{self.edition['windows'].get('updateProduct', 'private-update')}.json"
            cfg_file = trust_root / cfg_name
            if self.edition['editionId'] == 'private' and not cfg_file.is_file():
                cfg_file = trust_root / 'private-update.json'
            self.private_updates = UpdateTask(cfg_file, store.root.parent / 'update-staging', schema, os_build,
                                              edition=self.edition, allow_install=bool(mobile_link))
        self.archive_queue = deque()
        self.next_archive_scan = 0
        self.archive_errors = {}
        self.folder_error = ''
        try:
            self.documents.ensure()
            self.migrate_readable()
        except (OSError, BillingError):
            self.folder_error = 'The local document folders could not be created. Check access and retry.'

    def migrate_readable(self):
        legacy = {path for layout in READABLE_LAYOUTS[1:] for path in self.documents.pdf_files(legacy=layout)}
        pdfs = 0
        names = self.store.setting('readable_customer_names', True)
        if legacy:
            for key, *_ in self.store.recent_invoices():
                invoice = self.store.invoice(key)
                checksum = invoice['document']['checksum']
                if not checksum:
                    continue
                for layout, named in ((layout, named) for layout in READABLE_LAYOUTS[1:] for named in (False, True)):
                    try:
                        source = self.documents.pdf_path(invoice, include_name=named, legacy=layout)
                        if source in legacy and file_hash(source) == checksum:
                            path = self.documents.pdf_path(invoice, create=True, include_name=named and names)
                            with source.open('rb') as stream:
                                self.documents.copy(path, checksum, lambda output: shutil.copyfileobj(stream, output))
                            legacy.remove(source)
                            pdfs += 1
                    except (OSError, BillingError):
                        continue
        workbooks, conflicts = self.documents.migrate_workbooks()
        if legacy or conflicts:
            self.folder_error = 'Some legacy documents could not be verified or matched. Their original copies were retained.'
        return pdfs, workbooks, len(legacy) + conflicts

    def initialize(self):
        active = self.store.setting('active_draft')
        issued = self.store.setting('active_invoice')
        loaded = self.store.get_draft(active) or self.store.invoice(issued)
        record = loaded or self.new()
        initial = {'profile': self.store.profile(), 'states': STATES, 'theme': self.store.setting('web_theme', 'light'),
                   'record': wire_record(record), 'saved': loaded is not None,
                   'preview': self.preview({'record': record, 'page': 0}), 'preferences': self.preferences(),
                   'desktop': self.installed, 'production': not self.testing}
        if self.installed:
            initial['appearance'] = self.store.setting('desktop_appearance', DEFAULT_APPEARANCE)
        if not self.testing:
            initial['productionStatus'] = production_status(self.store)
        if self.mobile_link:
            initial['mobileLink'] = True
        ed = self.edition
        initial['edition'] = {
            'id': ed['editionId'],
            'name': ed['productName'],
            'label': ed['editionLabel'],
            'version': ed['version'],
            'subtitle': ed['subtitle'],
            'markStyle': mark_style(),
            'isPrivate': ed['editionId'] == 'private',
        }
        initial['editionName'] = edition_name()
        return initial

    def new(self):
        draft = new_draft(self.preferences()['supply'] or self.store.profile()['state'])
        if self.mobile_link:
            draft['date'] = self.mobile_link.witness.today()
        return draft

    def preferences(self):
        return {'supply': self.store.setting('default_supply', ''), 'auto_pdf': self.store.setting('auto_pdf', True),
                'start_number': self.store.setting('test_sequence_start', 1)}

    def document(self, record, *, preview=False):
        if record.get('number'):
            invoice = self.store.invoice(record['id'])
            require(invoice is not None, 'The invoice no longer exists.')
            return Document.from_data(invoice, testing=self.testing)
        draft = draft_data(record)
        if preview:
            draft.pop('tax_type', None)
        return Document.from_data(draft, self.store.profile(), testing=self.testing,
                                  **({'editor_preview': True} if preview else {}))

    def preview(self, data):
        document = self.document(data['record'], preview=True)
        warning = None if document.issued or party_address_fits(document.data['party']['address']) else ADDRESS_WARNING
        return {**document_image(document, data['page']), 'result': wire_result(document.result), 'address_warning': warning}

    def archive(self, invoice, *, recover=True, incoming=None):
        existing = self.store.archived_document(invoice)
        if not existing and invoice['document']['status'] == 'ready':
            readable = [self.documents.pdf_path(invoice, include_name=named, legacy=legacy)
                        for legacy in READABLE_LAYOUTS for named in (False, True)]
            copies = [path for path in readable if path.is_file()]
            if copies:
                verified = next((path for path in copies if file_hash(path) == invoice['document']['checksum']), None)
                require(verified, 'The readable PDF failed its checksum. Restore a verified backup.')
                existing = self.store.archive(invoice, lambda path: shutil.copyfile(verified, path))
        origin = self.store.setting(f"mobile.original.{invoice['id']}")
        if incoming is not None:
            data, digest = incoming
            require(origin == 'android-v1' and
                    invoice['document']['checksum'] in (None, '', digest) and
                    (existing is None or file_hash(existing) == digest),
                    'The incoming original conflicts with the recorded document.')
            if not existing:
                existing = self.store.archive(invoice, lambda path: path.write_bytes(data), expected_checksum=digest)
        if not existing:
            require(origin in (None, 'windows-v1'), 'Waiting for the Android original. Reconnect the paired phone to archive it.')
            require(recover or invoice['document']['status'] != 'ready',
                    'An original PDF is missing. Use a verified backup or recover it from Invoice Book.')
            require(invoice['template_version'] in ((TEMPLATE, 'v1.2-provisional') if self.testing else (PRODUCTION_TEMPLATE,)),
                    'The original PDF is missing and its historical template is unavailable.')
            existing = self.store.archive(invoice, lambda path: write_pdf(path, Document.from_data(invoice, testing=self.testing)))
        stored_invoice = self.store.invoice(invoice['id'])
        include_name = self.store.setting('readable_customer_names', True)
        if self.mobile_link:
            historical = [self.documents.pdf_path(stored_invoice, include_name=named) for named in (False, True)]
            if not any(path.is_file() and file_hash(path) == stored_invoice['document']['checksum'] for path in historical):
                self.documents.pdf(stored_invoice, existing, include_name=include_name, customer_first=True)
        else:
            self.documents.pdf(stored_invoice, existing, include_name=include_name)
        self.archive_errors.pop(invoice['id'], None)
        return existing

    def retry_archives(self):
        if not self.archive_queue and monotonic() >= self.next_archive_scan:
            self.archive_queue.extend(row[0] for row in self.store.db.execute('SELECT id FROM invoices ORDER BY finalized DESC'))
            self.next_archive_scan = monotonic() + 300
        if self.archive_queue:
            key = self.archive_queue.popleft()
            try:
                self.archive(self.store.invoice(key), recover=False)
            except (OSError, BillingError, RuntimeError, sqlite3.Error) as error:
                self.archive_errors[key] = str(error) if isinstance(error, BillingError) else 'An invoice archive could not be saved. Check local storage.'

    def vault_status(self):
        status = self.vault.status()
        pdf, excel = (self.documents.root / name for name in ('Documents', 'Excel Reports'))
        def counts(folder, pattern):
            files = [path for path in folder.glob(pattern) if path.resolve() == path and path.is_file()]
            timestamps = [path.stat().st_mtime for path in files]
            return len(files), datetime.fromtimestamp(max(timestamps), timezone.utc).isoformat() if timestamps else ''
        pdf_count, last_pdf = counts(pdf, '*/* 20[0-9][0-9]/Invoice PDFs/*/*.pdf')
        excel_counts = (counts(pdf, '*/* 20[0-9][0-9]/Sales Excel Sheets/**/*.xlsx'), counts(excel, '**/*.xlsx'))
        excel_count = sum(count for count, _ in excel_counts)
        last_excel = max(stamp for _, stamp in excel_counts)
        periods = {row[0] for row in self.store.db.execute('SELECT DISTINCT substr(issue_date,1,7) FROM invoices')}
        periods.update(f'{path.parent.name}-{path.name[:2]}' for path in pdf.glob('[0-9][0-9][0-9][0-9]/[0-9][0-9] - *')
                       if path.is_dir() and path.resolve() == path)
        return {**status, 'pdf_path': str(pdf), 'excel_path': str(excel),
                'periods': sorted(periods, reverse=True),
                'pdf_count': pdf_count, 'excel_count': excel_count,
                'last_pdf': last_pdf, 'last_excel': last_excel,
                'archive_error': next(iter(self.archive_errors.values()), self.folder_error),
                'archive_pending': len(self.archive_queue), 'customer_names': self.store.setting('readable_customer_names', True)}

    def search_documents(self, data):
        query = data.get('query', '')
        require(isinstance(query, str) and len(query) <= 120, 'Enter up to 120 search characters.')
        terms = query.strip().casefold().split()
        results = []
        for key, number, issued, customer in self.store.recent_invoices():
            match = f'{number} {customer} {issued}'.casefold()
            if all(term in match for term in terms):
                results.append(dict(id=key, number=number, date=issued, customer=customer))
                if len(results) == 50:
                    break
        return results

    def open_folder(self, data):
        kind = data.get('kind', 'primary')
        if kind == 'document':
            invoice = self.store.invoice(data.get('id'))
            require(invoice, 'Choose an issued invoice from Data Vault.')
            path = self.documents.invoice_folder(invoice['date'], day=True)
            require(path.is_dir(), 'The readable archive folder is unavailable. Retry the invoice archive first.')
        elif kind == 'period':
            value = data.get('period', '')
            require(isinstance(value, str) and re.fullmatch(r'\d{4}(?:-\d{2})?', value), 'Select an archive year or month.')
            path = (self.documents.calendar_folder(value + '-01') if len(value) == 7
                    else self.documents.folder('Documents', value))
            require(path.is_dir(), 'This invoice archive folder is unavailable.')
        elif kind == 'secondary':
            path = self.vault.secondary()
            require(path and path.parent.is_dir(), 'Connect the secondary destination first.')
            require(path.is_dir(), 'Create a verified secondary backup first.')
        else:
            folders = {'pdf': 'Documents', 'excel': 'Excel Reports', 'primary': 'Backup Archives'}
            require(kind in folders, 'Choose a folder from Data Vault.')
            path = self.documents.folder(folders[kind], create=True)
        require(path.resolve() == path and not str(path).startswith(('\\\\', '//')), 'The local folder is redirected or unavailable.')
        require(hasattr(os, 'startfile'), 'Open Folder is available on Windows.')
        try:
            os.startfile(path)
        except OSError as error:
            raise BillingError('Windows could not open this folder. Check that the destination is connected.') from error

    def saved_page(self, data):
        invoice = self.store.invoice(data['id'])
        require(invoice is not None, 'That issued invoice no longer exists.')
        path = self.store.archived_document(invoice)
        if not path and data.get('recover') is True:
            path = self.archive(invoice)
        if not path:
            return {'missing': True}
        pdf = QPdfDocument()
        try:
            require(pdf.load(str(path)) == QPdfDocument.Error.None_ and pdf.pageCount(),
                    'The archived PDF could not be read. Verify the original backup.')
            page = min(max(0, data['page']), pdf.pageCount() - 1)
            image = pdf.render(page, QSize(WIDTH, HEIGHT))
            require(not image.isNull(), 'The archived PDF page could not be rendered.')
            return {'page': page, 'pages': pdf.pageCount(), 'image': png_data(image),
                    'result': wire_result(invoice['result'])}
        finally:
            pdf.close()

    def finalize(self, record):
        if self.mobile_link:
            issued = self.store.invoice(record['id'])
            if issued:
                try:
                    self.archive(issued)
                except (OSError, BillingError, RuntimeError, sqlite3.Error) as error:
                    prefix = 'Test invoice finalized.' if self.testing else 'Invoice finalized.'
                    warning = (prefix + ' The original PDF is saved, but its readable copy needs attention.'
                               if self.store.invoice(issued['id'])['document']['status'] == 'ready'
                               else prefix + ' Its PDF archive is pending.')
                    self.archive_errors[issued['id']] = str(error) if isinstance(error, BillingError) else warning
                    return {'record': wire_record(self.store.invoice(issued['id'])),
                            'local': True, 'warning': warning + ' Use Retry invoice archives in Data Vault.'}
                self.mobile_link.ensure_desktop_archive(self, self.store.invoice(issued['id']))
                return {'record': wire_record(self.store.invoice(issued['id'])), 'local': True}
            return self.mobile_link.finalize_bill(self, record)
        require(self.store.profile()['series'] == self.series, 'Configure the business for this store before issuing.')
        if not self.store.invoice(record['id']):
            require(party_address_fits(party_data(record['party'])['address']), ADDRESS_WARNING)
            if not self.store.db.execute('SELECT 1 FROM invoices LIMIT 1').fetchone():
                require(not any(path for layout in READABLE_LAYOUTS for path in self.documents.pdf_files(legacy=layout)),
                        'Readable invoices survive without invoice records. Restore and reconcile numbering before issuing.')
        invoice = self.store.finalize(record, saved_revision=record.get('saved_revision'))
        try:
            self.archive(invoice)
        except (OSError, BillingError, RuntimeError, sqlite3.Error) as error:
            prefix = 'Test invoice issued.' if self.testing else 'Invoice issued.'
            warning = (prefix + ' The original PDF is saved, but its readable copy needs attention.'
                       if self.store.invoice(invoice['id'])['document']['status'] == 'ready'
                       else prefix + ' Its PDF archive is pending.')
            self.archive_errors[invoice['id']] = str(error) if isinstance(error, BillingError) else warning
            return {'record': wire_record(self.store.invoice(invoice['id'])),
                    'warning': warning + ' Use Retry invoice archives in Data Vault.'}
        return {'record': wire_record(self.store.invoice(invoice['id']))}

    def export(self, record):
        if record.get('number'):
            invoice = self.store.invoice(record['id'])
            require(invoice is not None, 'That issued invoice no longer exists.')
            try:
                original = self.archive(invoice)
            except OSError as error:
                raise BillingError('The permanent PDF could not be saved. Check storage and retry the archive in Data Vault.') from error
            if self.mobile_link:
                filename = customer_first_pdf_name(invoice, include_name=self.store.setting('readable_customer_names', True))
                return original.read_bytes(), filename
            prefix = 'COUNTER-037-TEST' if self.testing else 'Invoice'
            return original.read_bytes(), f"{prefix}-{invoice['number'].replace('/', '_')}.pdf"
        document = self.document(record)
        require(party_address_fits(document.data['party']['address']), ADDRESS_WARNING)
        prefix = 'COUNTER-037-TEST' if self.testing else 'COUNTER-037-DRAFT'
        filename = f"{prefix}-{document.data['id'][:8]}.pdf"
        from tempfile import TemporaryDirectory
        with TemporaryDirectory(prefix='counter-draft-', dir=self.store.root) as folder:
            destination = Path(folder) / filename
            export_pdf(destination, document)
            return destination.read_bytes(), filename

    def backup_path(self, name):
        require(isinstance(name, str) and re.fullmatch(r'COUNTER-037-\d{8}-\d{6}-[0-9a-f]{6}', name),
                'Select a test backup from the list.')
        path = None
        for folder, _ in self.vault.folders():
            if folder.resolve() != folder:
                continue
            candidate = (folder / name).resolve()
            if candidate.parent == folder.resolve() and candidate.is_dir():
                path = candidate
                break
        require(path is not None, 'The selected test backup is missing.')
        self.store.validate_backup(path)
        uri = (path / 'counter.sqlite3').as_uri() + '?mode=ro&immutable=1'
        with closing(sqlite3.connect(uri, uri=True)) as backup:
            self.store.check_backup_environment(backup, path)
            require(not backup.execute(
                'SELECT 1 FROM invoices WHERE number NOT LIKE ?', (self.series + '/%',)).fetchone(),
                'Select a backup created in this store environment.')
        return path

    def action(self, action, data):
        store = self.store
        if action == 'refresh-state':
            return {'profile': store.profile(), 'preferences': self.preferences()}
        if action.startswith('private-'):
            if action in ('private-update-status', 'private-update-check'):
                require(self.private_updates is not None, 'Updates are available in the installed application.')
            else:
                require(self.mobile_link is not None, 'Linked device maintenance is unavailable.')
            if action == 'private-update-status':
                return self.private_updates.status()
            if action in ('private-update-check', 'private-update-download'):
                return self.private_updates.submit(action.rsplit('-', 1)[1], data.get('access'))
            if action == 'private-update-prepare':
                from .private_update import prepare_windows
                return prepare_windows(self)
            if action == 'private-recovery-status':
                return self.linked_vault.status()
            if action == 'private-recovery-backup':
                return self.linked_vault.create('manual')
            if action == 'private-recovery-review':
                result = self.linked_vault.create('replacement')
                return {**result, 'status': 'review-required',
                        'message': 'Recover the original phone and reconcile later invoices. A backup cannot activate a replacement phone.'}
            if action == 'private-diagnostics':
                from .private_update import PROTOCOL
                import platform
                health = self.mobile_link.financial_status(store)
                status = self.mobile_link.status()
                return {'version': self.edition['version'], 'os': platform.system(), 'osVersion': platform.version(),
                        'schema': store.db.execute('PRAGMA user_version').fetchone()[0], 'protocol': PROTOCOL,
                        'edition': self.edition['editionId'], 'connection': status.get('status'), 'lastSync': status.get('lastSync'),
                        'pendingImports': health.get('pendingImports', 0), 'pendingDocuments': health.get('pendingDocuments', 0),
                        'update': self.private_updates.status()['state'], 'backup': bool(self.linked_vault.status().get('verified'))}
        if action.startswith('link-'):
            require(self.mobile_link is not None, 'Desktop Link is available in linked billing installations.')
            result = self.mobile_link.action(action, data)
            return {**result, **self.mobile_link.financial_status(store),
                    'numbering': self.mobile_link.number_status(self.mobile_link.witness.today())}
        if self.mobile_link:
            if action == 'numbering':
                return self.mobile_link.number_status(data.get('date'))
            if action == 'numbering-preview':
                return self.mobile_link.preview_numbering(data)
            if action == 'numbering-save':
                return self.mobile_link.save_numbering(data)
            if action == 'issuance-status':
                record = store.invoice(data['id'])
                if record:
                    return {'record': wire_record(record)}
                submitted = self.mobile_link.submitted_draft(data['id'])
                if submitted and submitted['date'] != self.mobile_link.witness.today():
                    return {'pending': True, 'expired': True}
                return {'pending': submitted is not None}
            if action in ('save', 'discard', 'book-delete-draft'):
                submitted = self.mobile_link.submitted_draft(data['id'])
                if submitted is not None:
                    require(action == 'save' and draft_data(data) == submitted,
                            'This draft was sent to the phone and its submitted version is preserved.')
                    return {'revision': submitted['revision']}
            require(action not in ('book-void', 'restore'),
                    'Keep both pilot ledgers and checkpoints for reviewed recovery. The phone controls numbering.')
        match action:
            case 'catalog' | 'catalog-save' | 'catalog-archive' | 'suggest':
                kind = data['kind']
                require(kind in ('products', 'customers'), 'Choose a catalog.')
                if action == 'catalog':
                    return catalog.directory(store, kind)
                if action == 'suggest':
                    return catalog.suggestions(store, kind, data.get('query', ''), data.get('field', ''))
                with store.transaction():
                    if action == 'catalog-save':
                        return {'id': catalog.save(store, kind, data['value'], data.get('id'))}
                    require(type(data['archived']) is bool, 'Choose an archive status.')
                    catalog.archive(store, kind, data['id'], data['archived'])
                return {}
            case 'recent-supply':
                return [row[0] for row in store.db.execute("""
                    SELECT supply FROM invoices GROUP BY supply ORDER BY max(finalized) DESC LIMIT 4
                """)]
            case 'reports':
                return reports(store, data)
            case 'preferences':
                return {**self.preferences(), 'series': self.series}
            case 'preferences-save':
                start = data.get('start_number', 1)
                require(data['supply'] in ('', *STATES) and type(data['auto_pdf']) is bool and
                        type(start) is int and 1 <= start <= 99999, 'Choose a starting number from 1 to 99,999.')
                require('start_number' not in data or start == self.preferences()['start_number'],
                        'Use Invoice Numbering to change the starting number for a financial year.')
                with store.transaction():
                    store.set_setting('default_supply', data['supply'])
                    store.set_setting('auto_pdf', data['auto_pdf'])
                return self.preferences()
            case 'numbering' | 'numbering-preview' | 'numbering-save':
                year = year_for_date(data['date']) if 'date' in data and action == 'numbering' else configured_year(data['year'])
                if action == 'numbering':
                    return store.numbering_style(year, self.series)
                if data.get('style') is True:
                    if action == 'numbering-preview':
                        if data.get('legacy_forward') is True:
                            return store.reconcile_legacy_numbering(year, self.series, data)
                        return store.numbering_style(year, self.series, data)
                    with store.transaction():
                        if data.get('legacy_forward') is True:
                            store.reconcile_legacy_numbering(year, self.series, data, save=True)
                        else:
                            store.numbering_style(year, self.series, data, save=True)
                    return store.numbering_style(year, self.series)
                if action == 'numbering-save':
                    require(self.testing, 'Use the confirmed invoice format for production numbering.')
                    return store.configure_numbering(year, self.series, data)
                return store.numbering(year, self.series, data if action == 'numbering-preview' else None)
            case 'vault':
                return self.vault_status()
            case 'vault-backup':
                return self.linked_vault.create('manual') if self.linked_vault else {'name': self.vault.create().name}
            case 'vault-secondary':
                self.vault.save_destination(data['folder'])
                return {}
            case 'vault-open':
                self.open_folder(data)
                return {}
            case 'vault-search':
                return self.search_documents(data)
            case 'vault-customer-names':
                require(type(data.get('include')) is bool, 'Choose whether to include customer names.')
                store.set_setting('readable_customer_names', data['include'])
                if self.mobile_link:
                    with closing(self.mobile_link.witness.connect()) as wdb, wdb:
                        wdb.execute('INSERT OR REPLACE INTO sync_preferences VALUES(1,?,?)',
                                    (1 if data['include'] else 0, datetime.now(timezone.utc).isoformat()))
                self.archive_queue.clear()
                self.next_archive_scan = 0
                self.retry_archives()
                return self.vault_status()
            case 'vault-archive-retry':
                try:
                    self.documents.ensure()
                    self.folder_error = ''
                    self.migrate_readable()
                except (OSError, BillingError):
                    self.folder_error = 'The local document folders could not be created. Check access and retry.'
                self.archive_queue.clear()
                self.next_archive_scan = 0
                self.retry_archives()
                return self.vault_status()
            case 'initialize':
                return self.initialize()
            case 'new':
                draft = self.new()
                store.save_draft(draft)
                return draft
            case 'preview':
                return self.preview(data)
            case 'save':
                base = data.get('base_revision')
                require(type(base) is int and base >= -1, 'Reload Billing Studio before saving.')
                store.save_draft(data, base_revision=base)
                return {'revision': data['revision']}
            case 'discard':
                revision = data.get('revision')
                require(type(revision) is int and revision >= -1, 'Reload Billing Studio before deleting.')
                store.discard(data['id'], revision)
                return {}
            case 'item':
                item = item_data(data)
                return {'item': item}
            case 'item-increment':
                item = item_data(data)
                quantity = format(Decimal(item['quantity']) + 1, 'f')
                return {'item': item_data({**item, 'quantity': quantity})}
            case 'customer-save':
                return {'id': store.save_customer(data['value'], data.get('id'))}
            case 'product-save':
                return {'id': store.save_product(data['value'], data.get('id'))}
            case 'customers':
                return store.customers()
            case 'products':
                return {'saved': store.products(), 'recent': store.products(recent=True)}
            case 'records':
                return {'drafts': store.recent_drafts(), 'issued': store.recent_invoices()}
            case 'book-year':
                return months(store, data['year'])
            case 'book-month':
                return month_records(store, data)
            case 'book-document':
                return self.saved_page(data)
            case 'book-delete-draft':
                require(type(data['revision']) is int, 'Refresh the Invoice Book before deleting.')
                store.discard(data['id'], data['revision'])
                return {'draft': self.new()}
            case 'book-void':
                store.void_test_invoice(data['id'], data['reason'])
                return {}
            case 'book-duplicate':
                source = store.invoice(data['id']) or store.get_draft(data['id'])
                require(source is not None, 'That record is no longer available.')
                draft = {**self.new(), **{name: source[name] for name in ('party', 'items', 'supply')}}
                if source.get('tax_type'):
                    draft['tax_type'] = source['tax_type']
                if data.get('correction'):
                    require(store.setting(TEST_SETTING) is True and store.invoice(data['id']) is not None,
                            'Corrections require an original test invoice.')
                    draft['correction_of'] = source['id']
                store.save_draft(draft)
                return draft
            case 'record':
                record = (store.invoice(data['id']) if data['issued'] else store.get_draft(data['id']))
                require(record is not None, 'That record is no longer available.')
                if data.get('activate', True):
                    with store.transaction():
                        store.set_setting('active_draft', None if data['issued'] else data['id'])
                        store.set_setting('active_invoice', data['id'] if data['issued'] else None)
                return wire_record(record)
            case 'profile':
                return store.save_profile({**data, 'series': self.series})
            case 'production-status':
                require(not self.testing, 'Billing approval is available only in a business workspace.')
                return production_status(store)
            case 'activate-production':
                require(self.installed and not self.testing and data.get('confirmed') is True,
                        'Explicit production activation is available only in a production store.')
                profile = store.profile()
                scope = production_scope(profile)
                store.set_setting('production_activation', [profile['gstin'], scope['revision']])
                return {}
            case 'theme':
                require(data['theme'] in ('light', 'dark', 'system'), 'Unknown theme.')
                store.set_setting('web_theme', data['theme'])
                return {}
            case 'appearance':
                require(self.installed and data.keys() == DEFAULT_APPEARANCE.keys() and
                        data['text'] in ('small', 'default', 'large') and data['density'] in ('compact', 'comfortable') and
                        type(data['reduce']) is bool, 'Choose valid desktop appearance settings.')
                store.set_setting('desktop_appearance', data)
                return data
            case 'validate':
                require(party_address_fits(party_data(data['party'])['address']), ADDRESS_WARNING)
                return wire_result(final_values(data, store.profile())[2])
            case 'finalize':
                revision = data.get('saved_revision')
                require(type(revision) is int and revision >= 0, 'Reload Billing Studio and save the current draft before issuing.')
                return self.finalize(data)
            case 'backup':
                return {'name': store.backup(self.backups).name}
            case 'backups':
                return sorted((path.name for path in self.backups.glob('COUNTER-037-*') if path.is_dir()), reverse=True)
            case 'verify-backup':
                return {'name': self.backup_path(data['name']).name}
            case 'restore':
                source = self.backup_path(data['name'])
                uri = (source / 'counter.sqlite3').as_uri() + '?mode=ro&immutable=1'
                with closing(sqlite3.connect(uri, uri=True)) as copy:
                    format_column = ('coalesce(display_number,number)' if copy.execute('PRAGMA user_version').fetchone()[0] >= 3
                                     else 'number')
                    known = {self.documents.pdf_path(dict(number=number, date=issued, party=json.loads(party)),
                                                     include_name=named, legacy=legacy)
                             for number, issued, party in copy.execute(f'SELECT {format_column},issue_date,party FROM invoices')
                             for named in (False, True) for legacy in READABLE_LAYOUTS}
                require({path for layout in READABLE_LAYOUTS for path in self.documents.pdf_files(legacy=layout)} <= known,
                        'This backup omits readable invoices. Reconcile the later documents before restoring.')
                if known and not store.recent_invoices():
                    require(data.get('confirmed_latest') is True,
                            'Confirm that you checked later invoice records and the numbering history before restoring to a blank store.')
                store.restore(source, self.documents.folder('Recovery Copies', create=True))
                self.archive_queue.clear()
                self.archive_errors.clear()
                self.next_archive_scan = 0
                return self.initialize()
            case _:
                raise BillingError('Unknown Billing Studio operation.')


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    @property
    def local_host(self):
        host = self.headers.get('Host')
        port = self.server.server_port
        return host if host in (f'localhost:{port}', f'127.0.0.1:{port}') else None

    def authorized(self):
        token = getattr(self.server, 'desktop_token', None)
        return bool(self.local_host and (token is None or compare_digest(
            token, self.headers.get('X-Counter-Desktop', '').encode('latin-1'))))

    def reply(self, status, body, content_type, *, filename=None):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; "
                         "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
                         "frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
        if filename:
            clean_name = re.sub(r'[\r\n"]', '', filename)
            suffix = Path(clean_name).suffix or '.pdf'
            ascii_name = unicodedata.normalize('NFKD', clean_name).encode('ascii', 'ignore').decode('ascii').strip()
            if not ascii_name or ascii_name == suffix:
                ascii_name = f'Invoice{suffix}'
            header = f'attachment; filename="{ascii_name}"'
            if ascii_name != clean_name:
                header += f"; filename*=UTF-8''{quote(clean_name, safe=' -_.!~*()')}"
            self.send_header('Content-Disposition', header)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass

    def reply_json(self, status, data):
        self.reply(status, json.dumps(data, ensure_ascii=False).encode('utf-8'), 'application/json; charset=utf-8')

    def do_GET(self):
        if not self.authorized():
            self.reply_json(403, {'error': 'Use the local Billing Studio address.'})
            return
        if self.path == '/assets/counter-mark.svg':
            self.reply(200, mark_path().read_bytes(), 'image/svg+xml')
            return
        if self.path in ('/', '/products', '/customers', '/reports', '/data-vault', '/settings') or re.fullmatch(r'/invoice-book(?:/\d{4}(?:/\d{2})?)?/?', self.path):
            name = 'index.html'
        elif re.fullmatch(r'/assets/[a-zA-Z0-9_.-]+', self.path):
            name = self.path[1:]
        else:
            self.reply_json(404, {'error': 'Page unavailable.'})
            return
        target = DIST / name
        if target.resolve() != target:
            self.reply_json(404, {'error': 'Page unavailable.'})
            return
        if not target.is_file():
            self.reply_json(404, {'error': 'Build Billing Studio with npm.cmd run build first.'})
            return
        content_type = 'text/javascript' if target.suffix == '.js' else guess_type(target)[0]
        body = target.read_bytes()
        if name == 'index.html':
            billing = self.server.billing
            brand = billing.edition['productName'] or 'COUNTER-037'
            body = body.replace(b'__COUNTER_BRAND__', escape(brand, quote=True).encode('utf-8'))
            body = body.replace(b'__COUNTER_MARK_STYLE__', mark_style().encode('ascii'))
            body = body.replace(b'__COUNTER_MODE__', self.server.billing.mode.encode('ascii'))
        self.reply(200, body, content_type or 'application/octet-stream')

    def do_POST(self):
        if (not self.authorized() or
                self.headers.get('Origin') != f'http://{self.local_host}' or
                self.headers.get('X-Counter-037') != 'billing' or
                self.headers.get_content_type() != 'application/json'):
            self.reply_json(403, {'error': 'Use Billing Studio on localhost.'})
            return
        try:
            require(self.path.startswith('/api/'), 'Unknown Billing Studio operation.')
            require(not self.headers.get_all('Transfer-Encoding') and len(self.headers.get_all('Content-Length', [])) == 1,
                    'Invalid request framing.')
            length = int(self.headers.get('Content-Length', '0'))
            require(0 < length <= MAX_BODY, 'Invalid request size.')
            body = self.rfile.read(length)
            require(len(body) == length, 'Incomplete billing request.')
            data = json.loads(body)
            require(isinstance(data, dict), 'Invalid billing request.')
            action = self.path.removeprefix('/api/')
            if action == 'export':
                pdf, filename = self.server.billing.export(data)
                self.reply(200, pdf, 'application/pdf', filename=filename)
            elif action == 'desktop-print':
                require(getattr(self.server, 'desktop_token', None) and set(data) == {'id'} and
                        isinstance(data['id'], str) and re.fullmatch(r'[0-9a-f-]{36}', data['id']),
                        'Select an issued invoice in the desktop app.')
                invoice = self.server.billing.store.invoice(data['id'])
                require(invoice is not None, 'Select an issued invoice in the desktop app.')
                original = self.server.billing.store.archived_document(invoice)
                require(original is not None, 'Retry the original PDF archive in Data Vault before printing.')
                pdf = original.read_bytes()
                require(sha256(pdf).hexdigest() == invoice['document']['checksum'], 'The original changed during retrieval.')
                pdf_name = (customer_first_pdf_name(invoice, include_name=self.server.billing.store.setting('readable_customer_names', True))
                            if self.server.billing.mobile_link else f"Invoice-{invoice['number'].replace('/', '_')}.pdf")
                self.reply(200, pdf, 'application/pdf', filename=pdf_name)
            elif action == 'book-xlsx':
                store = self.server.billing.store
                content = workbook(store, data)
                filename = workbook_filename(store, data)
                documents = self.server.billing.documents
                try:
                    documents.excel(filename, content, workbook_folder(documents, store, data))
                except OSError as error:
                    raise BillingError('The permanent workbook could not be saved. Check storage and retry the export.') from error
                self.reply(200, content, 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', filename=filename)
            else:
                self.reply_json(200, self.server.billing.action(action, data))
        except BillingError as error:
            self.reply_json(422, {'error': str(error)})
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
            self.reply_json(400, {'error': 'Check the fields and retry the operation.'})
        except sqlite3.Error as error:
            code = getattr(error, 'sqlite_errorcode', 0) & 255
            if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                self.reply_json(503, {'error': 'The billing database is busy. Wait a moment and retry.'})
            else:
                self.reply_json(500, {'error': 'Could not write to the billing database. Check local storage and retry.'})
        except (OSError, RuntimeError):
            self.reply_json(500, {'error': 'Could not complete the operation. Check local storage and retry.'})


class DesktopChannelClosed(Exception):
    """The graphical host closed its private worker channel normally."""


class LocalServer(HTTPServer):
    desktop_token = None
    desktop_channel = None

    def service_actions(self):
        if self.desktop_channel is not None and not self.desktop_channel.waitForReadyRead(1):
            from PySide6.QtNetwork import QLocalSocket
            if self.desktop_channel.state() != QLocalSocket.LocalSocketState.ConnectedState:
                raise DesktopChannelClosed
        self.maintain()

    def maintain(self):
        if not self.billing.linked_vault:
            self.billing.vault.tick()
        self.billing.retry_archives()
        if self.billing.mobile_link:
            self.billing.mobile_link.refresh_network()
            self.billing.mobile_link.drain(self.billing)
            self.billing.linked_vault.tick()
        if self.billing.private_updates:
            self.billing.private_updates.tick()


def serve(port, root, *, desktop=None, mode=DEVELOPMENT, mobile_pilot=False, mobile_lab=False, edition=None):
    require((mode == DEVELOPMENT and desktop is None) or (desktop and mode in (CANDIDATE, PRODUCTION) and port == 0),
            'Installed stores require a private authenticated desktop session on an assigned port.')
    require(not mobile_pilot or (desktop and mode in (CANDIDATE, PRODUCTION)),
            'Desktop Link requires an installed billing environment.')
    active_edition = edition or edition_config()
    app = QGuiApplication([sys.argv[0]])
    load_fonts(app)
    if desktop:
        from PySide6.QtNetwork import QLocalSocket
        document_root, token, channel_name = desktop
        channel = QLocalSocket()
        channel.connectToServer(channel_name)
        require(channel.waitForConnected(3500), 'Open the local engine through the desktop application.')
    root.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(root / 'studio.lock'))
    require(lock.tryLock(0), 'Billing Studio is already using this data directory.')
    try:
        with LocalServer(('127.0.0.1', port), Handler) as server, closing(
                open_test_store(root) if desktop is None else open_environment(root, mode)) as store, (
                private_mobile_link(root.parent / 'witness', lab=mobile_lab, edition=active_edition['editionId'], store_mode=mode) if mobile_pilot else nullcontext()) as link:
            if desktop:
                server.desktop_token = token
                server.desktop_channel = channel
            server.billing = Billing(store, document_root if desktop else None, mobile_link=link, edition=active_edition)
            host = '127.0.0.1' if port == 0 else 'localhost'
            url = f'http://{host}:{server.server_port}/'
            if desktop:
                channel.write(url.encode('ascii'))
                channel.waitForBytesWritten(3000)
            else:
                print(url, flush=True)
            try:
                server.serve_forever()
            except DesktopChannelClosed:
                # The enclosing contexts close the listener, store and Desktop Link.
                pass
    finally:
        lock.unlock()


def private_mobile_link(folder, *, lab=False, edition=None, store_mode=None):
    from .mobile_link import MobileLink
    return MobileLink(folder, lab=lab, edition=edition, store_mode=store_mode)


def main():
    parser = ArgumentParser(description='COUNTER-037 Material Web test workspace')
    parser.add_argument('--port', type=int)
    parser.add_argument('--data-dir', type=Path, default=APP_DATA / 'browser-dev')
    parser.add_argument('--workspace', type=Path, default=PROJECT)
    parser.add_argument('--desktop', action='store_true')
    args = parser.parse_args()
    root = args.data_dir.resolve()
    require(args.workspace.resolve() == PROJECT, 'Start Billing Studio from the selected source workspace.')
    consolidated = (PROJECT.parent / 'Data' / 'Development').resolve()
    require(PRIVATE.resolve() in root.parents or APP_DATA.resolve() in root.parents
            or (PROJECT.name == 'Development' and PROJECT.parent.name == 'COUNTER-037'
                and consolidated in root.parents),
            'Choose a COUNTER-037 local testing directory.')
    require((DIST / 'index.html').is_file(), 'Build Billing Studio with npm.cmd run build first.')
    if args.desktop:
        from .web_desktop import launch
        return launch(root, args.port or 0)
    serve(DEFAULT_PORT if args.port is None else args.port, root)
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(0)
    except (BillingError, OSError, sqlite3.Error) as exc:
        raise SystemExit(str(exc))
