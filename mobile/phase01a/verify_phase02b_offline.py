"""Offline 008 proof on the existing named Phase 02 emulator and synthetic witness."""
from argparse import ArgumentParser
from datetime import date
from contextlib import closing
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
from time import monotonic
from zipfile import ZipFile
from xml.etree import ElementTree

from PySide6.QtGui import QGuiApplication

from counter.fonts import load_fonts
from counter.mobile_link import MobileLink
from counter.operating import CANDIDATE
from counter.sales import reports, workbook
from counter.web import Billing, open_environment
from mobile.phase01a import verify_emulator as emu
from mobile.phase01a.verify_phase02_emulator import enter_text, scroll_to


def downloads(android):
    listed = android.run('shell', 'ls /sdcard/Download/COUNTER')
    return {name for name in listed.splitlines() if re.fullmatch(r'COUNTER-TEST-[0-9a-f]{8}\.pdf', name)}


def acceptance(args):
    emu.DEVICE, emu.AVD = 'emulator-5566', 'COUNTER_Phase02_Final_API36'
    android = emu.Android(args.adb)
    resume = args.resume_draft or args.resume_issued or args.verify_archive
    assert args.output.is_dir() == resume
    args.output.mkdir(parents=True, exist_ok=resume)
    root = args.lab.resolve()
    assert root.name == 'synthetic-desktop-lab' and root.parent.name == 'phase02-verified-flow'
    app = QGuiApplication([])
    load_fonts(app)
    with closing(open_environment(root / 'store', CANDIDATE, create=False)) as store:
        found = sorted(row[1] for row in store.recent_invoices())
        assert found == (['006', '007', '008'] if args.verify_archive else ['006', '007'])
        baseline = {key: store.invoice(key)['document']['checksum'] for key, label, *_ in store.recent_invoices()
                    if label in ('006', '007')}
        if args.verify_archive:
            android.open()
            verify_archive(args, android, store, root, baseline, (args.output / 'Invoice-008-Android.pdf').read_bytes())
            return
        if not args.resume_draft:
            android.run('install', '-r', str(args.apk), timeout=120)
        android.open()
        android.tap('Home')
        android.wait_text('009' if args.resume_issued else '008')
        print('PASS signed update preserved the active pairing and invoice sequence', flush=True)
        prior = {f'COUNTER-TEST-{key[:8]}.pdf' for key in baseline} if args.resume_issued else downloads(android)
        android.run('shell', 'cmd connectivity airplane-mode enable')
        android.run('shell', 'svc wifi disable')
        try:
            assert android.run('shell', 'settings get global airplane_mode_on').strip() == '1'
            android.wait_text('Offline — saved on phone')
            if args.resume_issued:
                android.tap('Invoices')
                android.tap('008 · Walk-in customer')
                android.wait_text('Invoice 008')
                print('PASS retained committed offline invoice 008 for document retry', flush=True)
            else:
                if args.resume_draft:
                    android.tap('Billing')
                else:
                    android.tap('New Invoice')
                    android.wait_text('Billing Studio')
                    scroll_to(android, 'Add product')
                    android.wait_text('Product entry')
                    scroll_to(android, 'Description of goods', field=True)
                    enter_text(android, 'synthetic-offline-ball')
                    scroll_to(android, 'HSN / SAC', field=True)
                    enter_text(android, '9506')
                    scroll_to(android, 'Selling price including GST', field=True)
                    enter_text(android, '118')
                    scroll_to(android, 'Add to invoice')
                android.wait_text('synthetic-offline-ball')
                scroll_to(android, 'Preview')
                android.wait_text('Invoice preview')
                began = monotonic()
                scroll_to(android, 'Finalize synthetic invoice')
                android.wait_text('Invoice 008')
                android.wait_text('Original PDF saved on this phone.')
                print(f'PASS offline invoice 008 and Android original, visible within {monotonic()-began:.2f}s including UI automation', flush=True)
            assert len(store.recent_invoices()) == 2
            began = monotonic()
            android.tap('Open PDF')
            android.wait_text('Page 1 of 1')
            print(f'PASS opened the offline PDF within {monotonic()-began:.2f}s including UI automation', flush=True)
            if not (args.output / 'offline-preview.png').is_file():
                android.capture(args.output / 'offline-preview.png')
            android.run('shell', 'input keyevent KEYCODE_BACK')
            if not (args.resume_issued and downloads(android) - prior):
                android.tap('Download PDF')
            new = emu.wait_for(lambda: list(downloads(android) - prior), 'native PDF export', 35)
            assert len(new) == 1
            pdf = android.run('exec-out', 'cat', '/sdcard/Download/COUNTER/' + new[0], binary=True)
            assert pdf.startswith(b'%PDF-')
            original = args.output / 'Invoice-008-Android.pdf'
            with original.open('xb') as output:
                output.write(pdf)
            sha = sha256(pdf).hexdigest()
            android.tap('Share PDF')
            emu.wait_for(lambda: 'ChooserActivity' in android.run('shell', 'dumpsys window'),
                         'native offline share chooser', 25)
            android.capture(args.output / 'offline-share.png')
            android.run('shell', 'input keyevent KEYCODE_BACK')
            print(f'PASS offline viewer, Downloads, and share chooser. Original {len(pdf)} bytes, SHA-256 {sha}', flush=True)
        finally:
            android.run('shell', 'cmd connectivity airplane-mode disable')
            android.run('shell', 'svc wifi enable')
        verify_archive(args, android, store, root, baseline, pdf)


def verify_archive(args, android, store, root, baseline, pdf):
    sha = sha256(pdf).hexdigest()
    with MobileLink(root / 'witness', lab=True, seed=6) as link:
        assert link.server is not None
        billing = Billing(store, root / 'COUNTER-037 Data', mobile_link=link)
        began = monotonic()

        def reconciled():
            link.drain(billing)
            for key, number, *_ in store.recent_invoices():
                if number == '008':
                    record = store.invoice(key)
                    if record['document']['status'] == 'ready':
                        return record
            return None

        issued = emu.wait_for(reconciled, 'durable Windows 008 original', 75)
        canonical = store.archived_document(issued)
        readable = billing.documents.pdf_path(issued, include_name=store.setting('readable_customer_names', True),
                                              customer_first=bool(billing.mobile_link))
        assert pdf == canonical.read_bytes() == readable.read_bytes()
        assert issued['document']['checksum'] == sha
        assert all(store.invoice(key)['document']['checksum'] == digest for key, digest in baseline.items())
        issued_day = date.fromisoformat(issued['date'])
        assert str(issued_day.year) in readable.parts and readable.parent.name == issued_day.strftime('%d %B %Y')
        evidence = args.output / 'Invoice-008-Windows-copy.pdf'
        if evidence.exists():
            assert evidence.read_bytes() == pdf
        else:
            with evidence.open('xb') as output:
                output.write(canonical.read_bytes())
        for interval in ('daily', 'monthly'):
            report = reports(store, {'period': interval, 'date': issued['date']})
            assert int(report['totals']['gross']) == 53100
        year, month, _ = map(int, issued['date'].split('-'))
        spreadsheet = workbook(store, {'scope': 'daily', 'year': year, 'month': month,
                                       'filters': {'from': issued['date'], 'to': issued['date']}})
        with ZipFile(BytesIO(spreadsheet)) as result:
            assert result.testzip() is None
            ns = {'s': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
            strings = [''.join(node.itertext()) for node in ElementTree.fromstring(result.read('xl/sharedStrings.xml'))]
            register = ElementTree.fromstring(result.read('xl/worksheets/sheet2.xml'))
            invoice_numbers = {strings[int(cell.find('s:v', ns).text)]
                               for cell in register.findall('.//s:sheetData/s:row/s:c', ns)
                               if re.fullmatch(r'B(?:9|[1-9]\d+)', cell.get('r', '')) and cell.get('t') == 's'}
            assert invoice_numbers == {'006', '007', '008'}, invoice_numbers
        android.tap('Home')
        android.wait_text('009')
        android.wait_text('All invoices synced')
        android.capture(args.output / 'next-009.png')
        print(f'PASS original matched Windows canonical and dated readable copies in {monotonic()-began:.2f}s on the emulator. '
              'Earlier checksums preserved, daily and monthly INR 531.00, Excel includes 008, next 009.', flush=True)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    for flag in ('adb', 'apk', 'lab', 'output'):
        parser.add_argument('--'+flag, required=True, type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--resume-draft', action='store_true')
    mode.add_argument('--resume-issued', action='store_true')
    mode.add_argument('--verify-archive', action='store_true')
    acceptance(parser.parse_args())
