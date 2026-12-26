"""Owner-facing copies. SQLite and its verified original archive stay private."""

from calendar import month_name
from datetime import date
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import unicodedata
from tempfile import NamedTemporaryFile

from .domain import require
from .storage import file_hash, publish_new


READABLE_LAYOUTS = (False, True, 'rc1')
WINDOWS_RESERVED_NAMES = frozenset(
    {'CON', 'PRN', 'AUX', 'NUL', *(f'COM{i}' for i in range(1, 10)), *(f'LPT{i}' for i in range(1, 10))}
)


def day_label(day):
    return f'{day.day:02d} {month_name[day.month]} {day.year}'


def sanitize_customer_filename(raw_name: str, *, max_len: int = 72) -> str:
    """Sanitize a customer snapshot name for safe cross-platform PDF filenames."""
    cleaned = unicodedata.normalize('NFC', raw_name or '')
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', ' ', cleaned)
    cleaned = ''.join(c for c in cleaned if unicodedata.category(c) != 'Cf')
    while '..' in cleaned:
        cleaned = cleaned.replace('..', ' ')
    cleaned = ' '.join(cleaned.split())
    cleaned = cleaned.strip(' .-_')
    if not cleaned:
        return 'Cash Customer'
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].strip(' .-_')
    if not cleaned:
        return 'Cash Customer'
    head, dot, tail = cleaned.partition('.')
    if head.strip().upper() in WINDOWS_RESERVED_NAMES:
        cleaned = f'{head}_{dot}{tail}'
    return cleaned


def customer_first_pdf_name(invoice: dict, *, include_name: bool = True) -> str:
    """Build canonical `<Customer Name>-<Invoice Number>-<DD-MM-YYYY>.pdf` (or `Invoice-...` when private)."""
    number = str(invoice.get('display_number') or invoice['number']).strip()
    require(re.fullmatch(r'[A-Z0-9/-]{1,32}', number), 'The invoice identifier cannot be used in the archive.')
    safe_number = number.replace('/', '_')
    issued = date.fromisoformat(invoice['date'])
    day_str = f'{issued.day:02d}-{issued.month:02d}-{issued.year:04d}'
    if not include_name:
        return f'Invoice-{safe_number}-{day_str}.pdf'
    suffix = f'-{safe_number}-{day_str}.pdf'
    max_customer = max(16, min(72, 128 - len(suffix)))
    party_name = ((invoice.get('party') or {}).get('name') or '')
    customer = sanitize_customer_filename(party_name, max_len=max_customer)
    return f'{customer}{suffix}'


class Documents:
    def __init__(self, root):
        self.root = Path(root).absolute()

    def folder(self, *parts, create=False):
        target = self.root.joinpath(*parts)
        require(target.resolve() == target and (target == self.root or self.root in target.parents),
                'The document folder must be a local folder without redirected subfolders.')
        if create:
            target.mkdir(parents=True, exist_ok=True)
        return target

    def ensure(self):
        for folder in ('Documents', 'Excel Reports', 'Backup Archives', 'Recovery Copies'):
            self.folder(folder, create=True)

    def calendar_folder(self, value, category=None, *, day=False, create=False):
        issued = date.fromisoformat(value)
        parts = ('Documents', str(issued.year), f'{issued.month:02d} - {month_name[issued.month]} {issued.year}')
        if create:
            for name in ('Invoice PDFs', 'Sales Excel Sheets'):
                self.folder(*parts, name, create=True)
        if category:
            parts += (category,)
        return self.folder(*parts, *((day_label(issued),) if day else ()), create=create)

    def invoice_folder(self, value, *, day=False, create=False):
        return self.calendar_folder(value, 'Invoice PDFs', day=day, create=create)

    def pdf_path(self, invoice, *, create=False, include_name=False, legacy=False, customer_first=False):
        number = invoice['number']
        require(re.fullmatch(r'[A-Z0-9/-]{1,32}', number), 'The invoice identifier cannot be used in the archive.')
        if customer_first and not legacy:
            folder = self.invoice_folder(invoice['date'], day=True, create=create)
            path = folder / customer_first_pdf_name(invoice, include_name=include_name)
            require(path.resolve() == path, 'The readable PDF path is redirected.')
            return path
        name = unicodedata.normalize('NFC', invoice.get('party', {}).get('name', '')) if include_name else ''
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', ' ', name)
        name = ''.join(c for c in name if unicodedata.category(c) != 'Cf')
        name = ' '.join(name.split())[:56].strip(' .')
        suffix = f' - {name}' if name else ''
        issued = date.fromisoformat(invoice['date'])
        if legacy:
            calendar = (str(issued.year), f'{issued.month:02d} - {month_name[issued.month]}')
            parts = ('Invoice PDFs', *calendar) if legacy is True else ('Documents', *calendar, 'Invoice PDFs')
            folder = self.folder(*parts, f'{issued.day:02d}')
        else:
            folder = self.invoice_folder(invoice['date'], day=True, create=create)
        label = '' if legacy else f' - {day_label(issued)}'
        path = folder / f"Invoice-{number.replace('/', '_')}{label}{suffix}.pdf"
        require(path.resolve() == path, 'The readable PDF path is redirected.')
        return path

    def pdf_files(self, *, legacy=False):
        root = self.root / ('Invoice PDFs' if legacy is True else 'Documents')
        pattern = '*/*/*/Invoice-*.pdf' if legacy is True else '*/*/Invoice PDFs/*/Invoice-*.pdf'
        return (path for path in root.glob(pattern) if path.is_file() and path.resolve() == path and
                (legacy is True or (path.parent.name.isdecimal() == (legacy == 'rc1'))))

    def migrate_workbooks(self):
        """Copy legacy calendar exports to their saved report period; retain every source."""
        checked = conflicts = 0
        mixed = self.root / 'Invoice PDFs'
        separated = self.root / 'Documents'
        sources = [(path, path.relative_to(mixed).parts) for path in mixed.glob('*/*/**/*.xlsx')]
        sources.extend((path, (parts[0], parts[1], *parts[3:]))
                       for path in separated.glob('*/*/Sales Excel Sheets/**/*.xlsx')
                       if len(parts := path.relative_to(separated).parts) >= 4 and not parts[1].endswith(parts[0]))
        for source, parts in sources:
            try:
                require(len(parts) in (3, 4) and source.resolve() == source, 'Invalid legacy workbook path.')
                year, month = parts[:2]
                day = parts[2] if len(parts) == 4 else '01'
                value = date.fromisoformat(f'{year}-{month[:2]}-{day}')
                require(month == f'{value.month:02d} - {month_name[value.month]}', 'Invalid legacy workbook month.')
                folder = self.calendar_folder(value.isoformat(), 'Sales Excel Sheets', day=len(parts) == 4, create=True)
                content = source.read_bytes()
                # The same collision path is reused on subsequent runs.
                filename = source.name
                if len(parts) == 4:
                    if filename.startswith(f'{value.isoformat()} - Daily Sales'):
                        filename = f'{day_label(value)}{filename[10:]}'
                    elif filename.startswith('Invoice-'):
                        filename = f'{source.stem} - {day_label(value)}.xlsx'
                elif filename.startswith(f'{value:%Y-%m} - Monthly Sales'):
                    filename = f'{month_name[value.month]} {value.year}{filename[7:]}'
                self.excel(filename, content, folder)
                checked += 1
            except (OSError, ValueError, RuntimeError):
                conflicts += 1
        return checked, conflicts

    def pdf(self, invoice, source, *, include_name=True, customer_first=False):
        checksum = invoice['document']['checksum']
        path = self.pdf_path(invoice, create=True, include_name=include_name, customer_first=customer_first)
        with source.open('rb') as stream:
            self.copy(path, checksum, lambda output: shutil.copyfileobj(stream, output))
        if not include_name:
            named = self.pdf_path(invoice, include_name=True, customer_first=customer_first)
            if named != path and named.is_file():
                require(file_hash(named) == checksum, 'A named PDF differs from the verified original. Review it before removing the name.')
                named.unlink()
        return path

    def excel(self, filename, data, folder=None):
        require(re.fullmatch(r'[A-Za-z0-9 _-]+\.xlsx', filename), 'The report filename is invalid.')
        folder = folder or self.folder('Excel Reports', create=True)
        checksum = sha256(data).hexdigest()
        path = folder / filename
        require(path.resolve() == path, 'The Excel report path is redirected.')
        if path.exists() and file_hash(path) != checksum:
            candidate = path.with_stem(f'{path.stem}-{checksum[:12]}')
            path = (path.with_stem(f'{path.stem}-{checksum}')
                    if candidate.exists() and file_hash(candidate) != checksum else candidate)
        self.copy(path, checksum, lambda output: output.write(data))
        return path

    @staticmethod
    def copy(target, checksum, write):
        require(target.resolve() == target, 'The document path is redirected.')
        if not target.exists():
            with NamedTemporaryFile(dir=target.parent, prefix='.counter-', delete=False) as output:
                temporary = Path(output.name)
                try:
                    write(output)
                    output.flush()
                    os.fsync(output.fileno())
                    output.close()
                    require(file_hash(temporary) == checksum, 'The document failed checksum verification.')
                    try:
                        publish_new(temporary, target)
                    except FileExistsError:
                        pass
                finally:
                    output.close()
                    temporary.unlink(missing_ok=True)
        require(target.is_file() and file_hash(target) == checksum,
                'An existing file conflicts with the verified document. It was preserved.')
