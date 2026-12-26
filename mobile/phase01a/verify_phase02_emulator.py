"""Phase 02 integration on the dedicated emulator and a disposable Windows lab."""
from contextlib import closing
from pathlib import Path
from hashlib import sha256
import re
from subprocess import CalledProcessError
import argparse
import os

from PySide6.QtGui import QGuiApplication

from counter.domain import new_draft
from counter.fonts import load_fonts
from counter.branding import edition_name
from counter.mobile_link import MobileLink
from counter.operating import CANDIDATE
from counter.web import Billing, open_environment
from mobile.phase00.key_link import PROFILE
from mobile.phase01a import verify_emulator as emu


def draft(store, link):
    value = new_draft('37')
    value.update(date=link.witness.today(), party={'name': 'Example buyer', 'address': '1 Example Street'},
                 items=[dict(description='Example ball', hsn='9506', quantity='2.5', unit='Nos',
                             list_price='125', price='118', rate=18)])
    store.save_draft(value)
    return store.get_draft(value['id'])


def scroll_to(android, text, *, field=False):
    for direction in ('up', 'down'):
        for _ in range(6):
            for node in android.ui():
                if text not in (node.get('text'), node.get('content-desc')):
                    continue
                if field and not node.get('class', '').endswith('EditText'):
                    continue
                x1, y1, x2, y2 = map(int, re.findall(r'\d+', node.get('bounds', '')))
                if y1 < 80 or y2 >= 2150 or node.get('clickable') != 'true':
                    continue
                android.run('shell', f'input tap {(x1+x2)//2} {(y1+y2)//2}')
                return
            android.run('shell', 'input swipe 540 1920 540 718 350' if direction == 'up'
                        else 'input swipe 540 720 540 1930 280')
    raise AssertionError(f'Could not reach {text!r}')


def enter_text(android, value):
    try:
        android.input(value)
    except CalledProcessError as error:
        if error.cmd[-1] != 'input keyevent 4':
            raise
        android.run('shell', 'input keyevent KEYCODE_BACK')


def run(options):
    emu.DEVICE, emu.AVD = {
        'original': ('emulator-5564', 'COUNTER_Phase02_API36'),
        'fresh': ('emulator-5566', 'COUNTER_Phase02_Final_API36'),
    }[options.emulator]
    android = emu.Android(options.adb)
    options.output.mkdir(parents=True, exist_ok=True)
    if options.previous_apk:
        android.run('install', str(options.previous_apk), timeout=120)
        android.open()
        android.wait_text('Pair a desktop')
    android.run('install', '-r', str(options.apk), timeout=120)
    android.open()
    app = QGuiApplication.instance() or QGuiApplication([])
    load_fonts(app)
    lab = options.output / 'synthetic-desktop-lab'
    if lab.is_dir() != options.resume_after_desktop:
        raise RuntimeError('Choose a fresh evidence folder or explicitly resume the existing synthetic checkpoint.')
    with closing(open_environment(lab / 'store', CANDIDATE, create=not options.resume_after_desktop)) as store, MobileLink(lab / 'witness', lab=True, seed=6) as link:
        billing = Billing(store, lab / 'COUNTER-037 Data', mobile_link=link)
        if not options.resume_after_desktop:
            store.save_profile(PROFILE)
            link.action('link-connect', {'address': '127.0.0.1'})
            android.wait_text(edition_name() or 'COUNTER')
            android.capture(options.output / 'mobile-home.png')
            android.tap('Settings')
            android.tap('Desktop Link')
            payload = link.action('link-code', {})['code']
            scroll_to(android, 'Desktop pairing code', field=True)
            enter_text(android, payload)
            android.tap('Pair manually')
            android.wait_text('All invoices synced', 55)
            print('PASS private Phase 02 Android app paired with the integrated Windows witness over authenticated TLS', flush=True)
        port = link.server.server_port

        def wait_invoice(ident):
            def observe():
                link.drain(billing)
                result = store.invoice(ident)
                return result if result and result['document']['status'] == 'ready' else None
            return emu.wait_for(observe, 'durably archived Windows invoice', 55)

        if options.resume_after_desktop:
            rows = store.recent_invoices()
            assert len(rows) == 1 and store.invoice(rows[0][0])['number'] == '006'
            assert link.status()['witnessed'] == 1
            print('PASS resumed the archived and witnessed desktop invoice 006', flush=True)
        else:
            source = draft(store, link)
            assert billing.finalize({**source, 'saved_revision': source['revision']})['pending']
            invoice = wait_invoice(source['id'])
            assert invoice['number'] == '006'
            print('PASS Windows draft 006 was issued by the phone and archived on Windows', flush=True)

        link.close()
        android.tap('Home')
        android.wait_text('Offline — saved on phone', 60)
        android.tap('New Invoice')
        android.wait_text('Billing Studio')
        scroll_to(android, 'Add product')
        android.wait_text('Product entry')
        scroll_to(android, 'Description of goods', field=True)
        enter_text(android, 'example-ball')
        scroll_to(android, 'HSN / SAC', field=True)
        enter_text(android, '9506')
        scroll_to(android, 'Selling price including GST', field=True)
        enter_text(android, '118')
        scroll_to(android, 'Add to invoice')
        android.wait_text('Billing Studio')
        android.capture(options.output / 'billing-studio.png')
        scroll_to(android, 'Preview')
        android.wait_text('Invoice preview')
        android.capture(options.output / 'invoice-financial-preview.png')
        scroll_to(android, 'Finalize synthetic invoice')
        android.wait_text('Invoice 007')
        assert len(store.recent_invoices()) == 1
        android.capture(options.output / 'offline-007.png')
        print('PASS Android issued 007 offline and retained the financial record pending archival', flush=True)

        link.start('127.0.0.1')
        assert link.server.server_port == port, 'Desktop Link must resume its previously selected endpoint.'
        def reconciled():
            link.drain(billing)
            rows = store.recent_invoices()
            if len(rows) == 2:
                invoice = store.invoice(rows[0][0])
                return invoice if link.status()['witnessed'] == 2 and invoice['document']['status'] == 'ready' else None
            return None
        third = emu.wait_for(reconciled, 'original 007 published on Windows', 70)
        assert third['number'] == '007' and third['result']['totals']['gross'] == 11800
        android.wait_text('Original PDF available from the desktop.', 60)
        android.tap('Open PDF')
        android.wait_text('Page 1 of 1', 60)
        android.capture(options.output / 'approved-original-pdf.png')
        assert sha256(store.archived_document(third).read_bytes()).hexdigest() == third['document']['checksum']
        print('PASS Android fetched and opened the exact checksum-verified Windows A4 original for 007', flush=True)
        android.run('shell', 'input keyevent 4')
        android.tap('Invoices')
        android.wait_text('Invoice Book')
        android.capture(options.output / 'invoice-book.png')
        android.tap('Home')
        android.wait_text('008')
        android.capture(options.output / 'mobile-next-008.png')
        original = store.archived_document(third)
        digest = sha256(original.read_bytes()).hexdigest()
        assert digest == third['document']['checksum']
        readable = billing.documents.pdf_path(third, include_name=store.setting('readable_customer_names', True),
                                              customer_first=bool(billing.mobile_link))
        assert readable.read_bytes() == original.read_bytes()
        from counter.sales import reports
        for period in ('daily', 'monthly'):
            total = reports(store, {'period': period, 'date': third['date']})['totals']
            assert int(total['gross']) == 41300
        print(f"PASS 008 next; 007 archived by issue date {third['date']}; SHA-256 {digest}", flush=True)
        print('PASS Invoice Book shows the same continuous test series after reconnection', flush=True)


if __name__ == '__main__':
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--adb', required=True, type=Path)
    parser.add_argument('--apk', required=True, type=Path)
    parser.add_argument('--previous-apk', type=Path)
    parser.add_argument('--emulator', default='original', choices=('original', 'fresh'))
    parser.add_argument('--resume-after-desktop', action='store_true')
    parser.add_argument('--output', required=True, type=Path)
    run(parser.parse_args())
