"""Owner-facing copies. SQLite and its verified original archive stay private."""

from calendar import month_name
from datetime import date
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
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
        for folder in ('Invoice PDFs', 'Excel Reports', 'Backup Archives', 'Recovery Copies'):
            self.folder(folder, create=True)

    def invoice_folder(self, value, *, day=False, create=False):
        issued = date.fromisoformat(value)
        parts = ('Invoice PDFs', str(issued.year), f'{issued.month:02d} - {month_name[issued.month]}')
        return self.folder(*parts, *((f'{issued.day:02d}',) if day else ()), create=create)

    def pdf_path(self, invoice, *, create=False):
        number = invoice['number']
        require(re.fullmatch(r'[A-Z0-9/-]{1,32}', number), 'The invoice identifier cannot be used in the archive.')
        path = self.invoice_folder(invoice['date'], day=True, create=create) / f"Invoice-{number.replace('/', '_')}.pdf"
        require(path.resolve() == path, 'The readable PDF path is redirected.')
        return path

    def pdf(self, invoice, source):
        checksum = invoice['document']['checksum']
        path = self.pdf_path(invoice, create=True)
        with source.open('rb') as stream:
            self.copy(path, checksum, lambda output: shutil.copyfileobj(stream, output))
        return path

    def excel(self, filename, data):
        require(re.fullmatch(r'[A-Za-z0-9_-]+\.xlsx', filename), 'The report filename is invalid.')
        folder = self.folder('Excel Reports', create=True)
        checksum = sha256(data).hexdigest()
        path = folder / filename
        require(path.resolve() == path, 'The Excel report path is redirected.')
        if path.exists() and file_hash(path) != checksum:
            path = path.with_stem(f'{path.stem}-{checksum[:12]}')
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
