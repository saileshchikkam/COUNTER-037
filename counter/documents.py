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
        parts = ('Documents', str(issued.year), f'{issued.month:02d} - {month_name[issued.month]}')
        if create:
            for name in ('Invoice PDFs', 'Sales Excel Sheets'):
                self.folder(*parts, name, create=True)
        if category:
            parts += (category,)
        return self.folder(*parts, *((f'{issued.day:02d}',) if day else ()), create=create)

    def invoice_folder(self, value, *, day=False, create=False):
        return self.calendar_folder(value, 'Invoice PDFs', day=day, create=create)

    def pdf_path(self, invoice, *, create=False, include_name=False, legacy=False):
        number = invoice['number']
        require(re.fullmatch(r'[A-Z0-9/-]{1,32}', number), 'The invoice identifier cannot be used in the archive.')
        name = unicodedata.normalize('NFC', invoice.get('party', {}).get('name', '')) if include_name else ''
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', ' ', name)
        name = ''.join(c for c in name if unicodedata.category(c) != 'Cf')
        name = ' '.join(name.split())[:56].strip(' .')
        suffix = f' - {name}' if name else ''
        if legacy:
            issued = date.fromisoformat(invoice['date'])
            folder = self.folder('Invoice PDFs', str(issued.year), f'{issued.month:02d} - {month_name[issued.month]}', f'{issued.day:02d}')
        else:
            folder = self.invoice_folder(invoice['date'], day=True, create=create)
        path = folder / f"Invoice-{number.replace('/', '_')}{suffix}.pdf"
        require(path.resolve() == path, 'The readable PDF path is redirected.')
        return path

    def pdf_files(self, *, legacy=False):
        root = self.root / ('Invoice PDFs' if legacy else 'Documents')
        pattern = '*/*/*/Invoice-*.pdf' if legacy else '*/*/Invoice PDFs/*/Invoice-*.pdf'
        return (path for path in root.glob(pattern) if path.is_file())

    def migrate_workbooks(self):
        """Copy legacy calendar exports to their saved report period; retain every source."""
        root = self.root / 'Invoice PDFs'
        checked = conflicts = 0
        for source in root.glob('*/*/**/*.xlsx'):
            try:
                parts = source.relative_to(root).parts
                require(len(parts) in (3, 4) and source.resolve() == source, 'Invalid legacy workbook path.')
                year, month = parts[:2]
                day = parts[2] if len(parts) == 4 else '01'
                value = date.fromisoformat(f'{year}-{month[:2]}-{day}')
                require(month == f'{value.month:02d} - {month_name[value.month]}', 'Invalid legacy workbook month.')
                folder = self.calendar_folder(value.isoformat(), 'Sales Excel Sheets', day=len(parts) == 4, create=True)
                content = source.read_bytes()
                # The same collision path is reused on subsequent runs.
                self.excel(source.name, content, folder)
                checked += 1
            except (OSError, ValueError, RuntimeError):
                conflicts += 1
        return checked, conflicts

    def pdf(self, invoice, source, *, include_name=True):
        checksum = invoice['document']['checksum']
        path = self.pdf_path(invoice, create=True, include_name=include_name)
        with source.open('rb') as stream:
            self.copy(path, checksum, lambda output: shutil.copyfileobj(stream, output))
        if not include_name:
            named = self.pdf_path(invoice, include_name=True)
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
