"""Run the isolated Phase 00 acceptance workload using disposable data only."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
from secrets import token_hex
import shutil
import sqlite3
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import UUID, uuid4

from counter.domain import BillingError, VERSION, amount_words, calculate, financial_year
from counter.numbering import serial_number
from mobile.phase00.fiscal import ClockSample
from mobile.phase00.key_link import CHUNK, FORMAT, Desktop, Phone, connect, digest, link_server

HERE = Path(__file__).resolve().parent
COUNT = 10_000


def fixture_clock():
    return ClockSample(datetime.fromisoformat('2026-12-12T10:00:00+00:00'), 5000, 'phase00-synthetic-boot')


def line(qty, price, rate, name='Example product'):
    return dict(quantity=str(qty), price=str(price), rate=rate, description=name, unit='pcs', hsn='9506', list_price='')


def order(i, items=None):
    return dict(id=str(UUID(int=i + 1)), revision=1, date='2026-12-12', supply='27' if i % 2 else '37',
                party=dict(name='Example Buyer', address='2 Example Street', gstin='', mobile=''),
                reverse=False, items=items or [line('1.005', '105.125', 5), line('3', '118.99', 18)])


def reject(action, expected=BillingError):
    try:
        action()
    except expected:
        return
    raise AssertionError('Expected operation to be rejected')


def queries(path, sql):
    with closing(connect(path)) as db:
        return db.execute(sql).fetchall()


def clone(source, target):
    with closing(connect(source)) as src, closing(sqlite3.connect(target)) as dst:
        src.backup(dst)


def crash_tests(root):
    for point, count in [('before-anchor', 1), ('after-anchor', 1), ('after-commit', 2)]:
        phone = Phone.create(root / point, str(uuid4()), fixture_clock)
        first = phone.issue(order(0), 'phone')
        run = subprocess.run([sys.executable, '-m', 'mobile.phase00.verify', '--crash', str(phone.ledger),
                              str(phone.anchor), phone.epoch, point], check=False)
        assert run.returncode == 71, run.returncode
        assert queries(phone.ledger, 'SELECT COUNT(*) FROM invoices') == [(count,)]
        assert json.loads(queries(phone.ledger, 'SELECT snapshot FROM invoices ORDER BY rowid LIMIT 1')[0][0]) == first
        if point == 'after-anchor':
            reject(lambda: phone.issue(order(1), 'phone'))
        else:
            assert phone.issue(order(1), 'phone')['number'] == '002'
            assert phone.issue(order(2), 'phone')['number'] == '003'
    phone = Phone.create(root / 'restore', str(uuid4()), fixture_clock)
    phone.issue(order(0), 'phone')
    old = root / 'old.sqlite3'
    clone(phone.ledger, old)
    phone.issue(order(1), 'phone')
    restored = Phone(old, phone.anchor, phone.epoch, fixture_clock)
    reject(lambda: restored.issue(order(2), 'phone'))
    reject(lambda: Phone(old, root / 'missing.sqlite3', phone.epoch, fixture_clock).issue(order(2), 'phone'))


def parity():
    fixtures = json.loads((HERE / 'fixtures.json').read_text(encoding='utf-8'))
    variants = []
    for index, fixture in enumerate(fixtures):
        items = [line(qty, price, rate) for qty, price, rate in fixture['items']]
        variants.append((items, fixture['interstate'], fixture.get('expected'), 1 + index))
    for index in range(500):
        items = [line(f'{i + 1}.{index % 997:03}', f'{index % 127}.{(i * 19) % 9999:04}', (5, 18)[(i + index) % 2])
                 for i in range(1 + index % 7)]
        variants.append((items, bool(index % 2), None, index + 235))
    requests = [dict(items=items, interstate=interstate, ordinal=str(n),
                     date='2027-04-01' if n % 2 else '2027-03-31')
                for items, interstate, _, n in variants]
    result = subprocess.run(['node', str(HERE / 'parity.ts')], input=json.dumps(requests),
                            text=True, capture_output=True, check=True)
    def wire(value):
        if isinstance(value, dict):
            return {key: (item if key == 'rate' else wire(item)) for key, item in value.items()}
        if isinstance(value, list):
            return [wire(item) for item in value]
        return str(value) if type(value) is int else value
    answers = []
    for request, (items, interstate, expected, n) in zip(requests, variants, strict=True):
        calc = calculate(items, interstate)
        if expected:
            assert wire(calc['totals']) == expected
        answers.append(dict(**wire(calc), version=VERSION, words=amount_words(calc['totals']['gross']),
                            year=financial_year(request['date']), number=serial_number('', FORMAT, n)))
    assert json.loads(result.stdout) == answers
    return len(variants)


def workload(root):
    epoch = str(uuid4())
    phone = Phone.create(root / 'phone', epoch, fixture_clock)
    desktop = Desktop.create(root / 'desktop.sqlite3', epoch)
    token = token_hex(32)
    shell_exe = shutil.which('pwsh')
    if shell_exe:
        subprocess.run([shell_exe, '-NoProfile', '-File', str(HERE / 'test_certificate.ps1'),
                        '-OutputDirectory', str(root)], check=True)
    else:
        from datetime import timedelta, timezone as dt_tz
        import ipaddress
        from cryptography import x509 as cx509
        from cryptography.hazmat.primitives import hashes as chashes, serialization as cser
        from cryptography.hazmat.primitives.asymmetric import rsa as crsa
        from cryptography.x509.oid import NameOID as CNameOID
        rkey = crsa.generate_private_key(public_exponent=65537, key_size=2048)
        now = datetime.now(dt_tz.utc)
        name = cx509.Name([cx509.NameAttribute(CNameOID.COMMON_NAME, 'localhost')])
        cert = (
            cx509.CertificateBuilder()
            .subject_name(name).issuer_name(name).public_key(rkey.public_key())
            .serial_number(cx509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(hours=2))
            .add_extension(cx509.SubjectAlternativeName([
                cx509.DNSName('localhost'),
                cx509.IPAddress(ipaddress.IPv4Address('127.0.0.1')),
            ]), critical=False)
            .sign(rkey, chashes.SHA256())
        )
        (root / 'tls-cert.pem').write_bytes(cert.public_bytes(cser.Encoding.PEM))
        (root / 'tls-key.pem').write_bytes(
            rkey.private_bytes(cser.Encoding.PEM, cser.PrivateFormat.PKCS8, cser.NoEncryption())
        )
    trust = root / 'tls-cert.pem'
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(trust, root / 'tls-key.pem')
    pinned = ssl.create_default_context(cafile=str(trust))
    start_issue = perf_counter()
    with link_server(phone, context, token) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        host = f'https://127.0.0.1:{server.server_port}'

        def post(route, value, *, capability=token, tls=pinned):
            request = Request(host + route, json.dumps(value).encode(),
                              {'Authorization': f'Bearer {capability}', 'Content-Type': 'application/json'})
            with urlopen(request, context=tls, timeout=24) as result:
                data = result.read()
                return json.loads(data) if result.headers['Content-Type'] == 'application/json' else data

        def status(code, action):
            try:
                action()
            except HTTPError as exc:
                assert exc.code == code, exc.code
                return
            raise AssertionError('Expected HTTP error')

        def download(ident, size):
            return b''.join(post('/pdf', dict(id=ident, offset=offset)) for offset in range(0, size, CHUNK))

        def pull(target=desktop):
            records = post('/events', {'after': target.checkpoint()[0]})
            if records:
                seq, checksum = target.receive(records, download)
                post('/ack', dict(seq=seq, digest=checksum))
            return len(records)

        try:
            reject(lambda: post('/events', dict(after=0), tls=ssl.create_default_context()), URLError)
            status(403, lambda: post('/issue', order(0), capability='wrong'))
            status(404, lambda: post('/transfer', {}))
            status(404, lambda: post('/api/finalize', order(0)))
            completed = []
            for index in (0, 1):
                desktop.enqueue(order(index))
                completed.append(post('/issue', order(index)))
            # The phone issues offline. The desktop can queue but is unable to allocate anything.
            phone_offline = [phone.issue(order(i), 'phone') for i in (2, 3)]
            completed.extend(phone_offline)
            added = [line('1', '1.05', 5, f'Example line {i:02}') for i in range(85)]
            queued = order(4, added)
            desktop.enqueue(queued)
            assert len(desktop.pending()) == 3 and desktop.checkpoint()[0] == 0
            desktop = Desktop(desktop.path, epoch)
            assert desktop.pending()[-1] == queued
            reply_ignored = post('/issue', queued)
            completed.append(post('/issue', queued))
            assert completed[-1] == reply_ignored
            assert [item['number'] for item in completed] == ['001', '002', '003', '004', '005']
            status(409, lambda: post('/issue', {**queued, 'revision': 2}))
            reject(lambda: phone.issue({**order(COUNT + 1), 'date': '2027-04-01'}, 'phone'))

            def issue(index):
                draft = order(index)
                return phone.issue(draft, 'phone')

            with ThreadPoolExecutor(max_workers=8) as workers:
                concurrent = list(workers.map(issue, range(5, 69)))
                same = list(workers.map(lambda _: issue(69), range(12)))
            assert all(item == same[0] for item in same)
            assert len({item['number'] for item in concurrent}) == 64
            for index in range(70, COUNT):
                issue(index)
            issue_seconds = perf_counter() - start_issue

            # Use the unchanged desktop renderer as a surrogate for the future Android renderer.
            from PySide6.QtGui import QGuiApplication
            from counter.renderer import Document, write_pdf
            from counter.fonts import load_fonts
            app = QGuiApplication([])
            load_fonts(app)
            rendered = {}
            for snapshot in completed:
                file = root / 'rendered.pdf'
                rebased = json.loads(canonical_snapshot(snapshot))
                write_pdf(file, Document.from_data(rebased, testing=True))
                raw = file.read_bytes()
                phone.attach(snapshot['id'], raw)
                rendered[snapshot['id']] = raw
            assert max(map(len, rendered.values())) > CHUNK

            start_sync = perf_counter()
            first_page = post('/events', {'after': 0})
            checkpoint = desktop.receive(first_page, download)
            # Re-deliver a committed batch after a lost acknowledgement.
            assert desktop.receive(first_page, download) == checkpoint
            status(409, lambda: post('/ack', dict(seq=checkpoint[0], digest='0' * 64)))
            tampered = {**first_page[0], 'origin': 'phone'}
            tampered['digest'] = digest({key: value for key, value in tampered.items() if key != 'digest'})
            reject(lambda: desktop.receive([tampered], download))
            while desktop.checkpoint()[0] < COUNT - 127:
                pull()
            following = post('/events', {'after': desktop.checkpoint()[0]})
            while not any(event['kind'] == 'pdf' for event in following):
                assert following
                pull()
                following = post('/events', {'after': desktop.checkpoint()[0]})
            before_interrupt = desktop.checkpoint()

            def interrupted(ident, _size):
                request = Request(host + '/pdf', json.dumps(dict(id=ident, offset=0)).encode(),
                                  {'Authorization': f'Bearer {token}', 'Content-Type': 'application/json'})
                with urlopen(request, context=pinned, timeout=8) as interrupted_response:
                    assert interrupted_response.read(64).startswith(b'%PDF-')
                raise ConnectionError('Network interruption after first chunk')

            reject(lambda: desktop.receive(following, interrupted), ConnectionError)
            assert desktop.checkpoint() == before_interrupt
            reject(lambda: desktop.receive(following, lambda ident, size: b'x' + download(ident, size)[1:]))
            assert desktop.checkpoint() == before_interrupt
            while pull():
                pass
            sync_seconds = perf_counter() - start_sync
            assert not desktop.pending()
            assert desktop.checkpoint()[0] == COUNT + len(rendered)
            assert queries(phone.ledger, 'SELECT seq,digest FROM peer_ack') == [desktop.checkpoint()]
            assert queries(phone.ledger, 'SELECT snapshot FROM invoices ORDER BY rowid') == queries(
                desktop.path, 'SELECT snapshot FROM invoices ORDER BY rowid')
            snapshots = [json.loads(row[0]) for row in queries(desktop.path, 'SELECT snapshot FROM invoices ORDER BY rowid')]
            assert sorted(int(item['number']) for item in snapshots) == list(range(1, 1 + COUNT))
            totals = {key: sum(int(item['result']['totals'][key] or 0) for item in snapshots)
                      for key in ('gross', 'taxable', 'tax', 'cgst', 'sgst', 'igst')}
            assert totals['gross'] == totals['taxable'] + totals['tax']
            assert totals['tax'] == totals['cgst'] + totals['sgst'] + totals['igst']
            for ident, original in rendered.items():
                target = desktop.publish(root / 'archive', ident)
                assert target.read_bytes() == original
                assert '12 December 2026' in str(target)
                assert sha256(target.read_bytes()).hexdigest() == sha256(original).hexdigest()
            return dict(issued=COUNT, distinct_numbers=COUNT, gaps=0, duplicates=0, lost_committed=0,
                        reconciliation_discrepancy_paise=0, totals_paise=totals,
                        matched_pdf_checksums=len(rendered), pdfs_transferred=len(rendered),
                        max_pdf_bytes=max(map(len, rendered.values())),
                        issue_seconds=round(issue_seconds, 3), issue_per_second=round(COUNT / issue_seconds, 2),
                        mirror_seconds=round(sync_seconds, 3))
        finally:
            server.shutdown()
            thread.join()


def canonical_snapshot(snapshot):
    # The existing Qt renderer expects Python integer paise in the in-memory document model.
    result = snapshot['result']
    def amounts(record):
        return {key: (int(value) if isinstance(value, str) else value) for key, value in record.items()}
    return json.dumps({**snapshot, 'result': dict(lines=list(map(int, result['lines'])),
                      groups=[amounts(group) for group in result['groups']], totals=amounts(result['totals']))})


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--crash':
        ledger, anchor, epoch, point = sys.argv[2:]
        phone = Phone(Path(ledger), Path(anchor), epoch, fixture_clock)
        phone.issue(order(1), 'phone', lambda step: os._exit(71) if step == point else None)
    else:
        os.environ['QT_QPA_PLATFORM'] = 'offscreen'
        compared = parity()
        with TemporaryDirectory(prefix='counter-mobile-phase00-') as temporary:
            root = Path(temporary).resolve()
            crash_tests(root)
            result = workload(root)
        print(json.dumps({**result, 'typescript_python_parity_fixtures': compared,
                           'process_kill_points': 3, 'authority_transfer': 'disabled'}, indent=2))
