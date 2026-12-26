"""Exercise the installed private APK on the dedicated Phase 01A emulator."""
import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import re
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep, time
from urllib.parse import urlencode
import xml.etree.ElementTree as ET

from mobile.phase01a.desktop import Witness, tls_endpoint

DEVICE = 'emulator-5562'
AVD = 'COUNTER_Pilot_QA_API36'
PACKAGE = 'com.counter.mobile.pilot'


class Android:
    def __init__(self, adb):
        self.command = [str(adb), '-s', DEVICE]
        if AVD not in self.run('emu', 'avd', 'name').splitlines():
            raise RuntimeError('The named private test AVD was not found.')
        if self.run('shell', 'getprop ro.kernel.qemu').strip() != '1':
            raise RuntimeError('The acceptance driver only runs on the dedicated emulator.')

    def run(self, *args, binary=False, timeout=30):
        response = subprocess.run([*self.command, *args], capture_output=True, check=True, timeout=timeout)
        return response.stdout if binary else response.stdout.decode(errors='replace')

    def open(self):
        self.run('shell', f'am start -W -n {PACKAGE}/.MainActivity')

    def ui(self):
        self.run('shell', 'uiautomator dump /sdcard/counter-pilot-window.xml', timeout=18)
        root = self.run('shell', 'cat /sdcard/counter-pilot-window.xml')
        return list(ET.fromstring(root).iter('node'))

    def wait_text(self, text, timeout=45):
        def locate():
            return next((node for node in self.ui()
                         if text in (node.get('text'), node.get('content-desc'))), None)
        return wait_for(locate, f'Android UI text {text!r}', timeout)

    def tap(self, text):
        node = self.wait_text(text)
        x1, y1, x2, y2 = map(int, re.findall(r'\d+', node.get('bounds')))
        self.run('shell', f'input tap {(x1 + x2) // 2} {(y1 + y2) // 2}')

    def click_input(self, label):
        self.tap(label)

    def input(self, text):
        if not re.fullmatch(r'[a-z0-9:/?.&=_-]+', text):
            raise ValueError('The test only types its generated local pairing payload.')
        try:
            self.run('shell', 'input keycombination KEYCODE_CTRL_LEFT KEYCODE_A')
            for start in range(0, len(text), 12):
                piece = text[start:start + 12]
                self.run('shell', f"input text '{piece}'")
                sleep(.12)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            raise RuntimeError('Could not enter the disposable pairing payload.') from None
        input_state = self.run('shell', 'dumpsys input_method')
        if 'mInputShown=true' in input_state or 'mShowRequested=true' in input_state:
            self.run('shell', 'input keyevent 4')

    def capture(self, output):
        output.write_bytes(self.run('exec-out', 'screencap', '-p', binary=True))


def wait_for(condition, label, timeout=40):
    stop = monotonic() + timeout
    while monotonic() < stop:
        try:
            result = condition()
            if isinstance(result, ET.Element) or result:
                return result
        except (ET.ParseError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
            pass
        sleep(.6)
    raise AssertionError(f'Timed out waiting for {label}.')


def listen(witness, port=0):
    server = tls_endpoint(witness, '127.0.0.1', port)
    Thread(target=server.serve_forever, daemon=True).start()
    return server


def stop(server):
    server.shutdown()
    server.server_close()


def receipts(witness):
    with closing(witness.connect()) as db:
        return db.execute('SELECT ordinal,record FROM receipts ORDER BY cursor').fetchall()


def set_clock(android, epoch_ms):
    result = android.run('shell', f'cmd alarm set-time {epoch_ms}')
    if 'false' in result.lower() or 'exception' in result.lower():
        raise RuntimeError('The dedicated emulator would not set its test date.')


def verify(args):
    android = Android(args.adb)
    args.output.mkdir(parents=True, exist_ok=True)
    state = args.output / 'counter-pilot-emulator-ledger'
    state.mkdir()
    witness = Witness(state, 235)
    server = listen(witness)
    port = server.server_port
    try:
        installed = f'package:{PACKAGE}' in android.run('shell', f'pm list packages {PACKAGE}')
        if installed and not args.reuse_unpaired:
            raise RuntimeError('The app already exists on the dedicated emulator. Preserve the fixture before rerunning.')
        if not installed:
            android.run('install', str(args.apk), timeout=120)
        android.open()
        android.wait_text('Pair a desktop')
        android.capture(args.output / '01-android-pairing.png')
        android.run('shell', f'pm grant {PACKAGE} android.permission.CAMERA')
        android.tap('Scan desktop QR')
        try:
            android.wait_text('Scan the QR code shown on the trusted laptop', 18)
            android.capture(args.output / '01a-android-scanner.png')
            print('PASS bundled QR scanner opens on the emulator', flush=True)
        except AssertionError:
            print('NOT VERIFIED emulator scanner UI; using manual enrollment', flush=True)
        finally:
            android.run('shell', 'input keyevent 4')
            android.open()
        android.wait_text('Pair a desktop')
        witness.rotate_pairing_code()
        qr = 'counterpilot://pair?' + urlencode(dict(host='10.0.2.2', port=port, pin=witness.pin, token=witness.secret))
        android.click_input('Desktop pairing code')
        android.input(qr)
        field = android.wait_text('Desktop pairing code')
        assert len(field.get('text', '')) == len(qr), 'The emulator keyboard did not enter the full pairing payload.'
        android.tap('Pair manually')
        android.wait_text('Connected')
        android.wait_text('Phone ready')
        android.capture(args.output / '02-android-paired.png')
        print('PASS installed APK and paired Windows with Android emulator over pinned TLS', flush=True)

        for count in (1, 2):
            witness.queue()
            wait_for(lambda: len(receipts(witness)) == count, f'{234 + count} from desktop', 55)
        stop(server)
        server = None
        android.wait_text('Paired · Desktop offline', 60)
        android.tap('Issue synthetic invoice')
        android.wait_text('1 awaiting synchronization')
        assert len(receipts(witness)) == 2
        android.capture(args.output / '03-android-offline.png')
        print('PASS desktop 235/236 and offline Android 237', flush=True)

        server = listen(witness, port)
        wait_for(lambda: len(receipts(witness)) == 3, '237 synced after reconnect', 60)
        android.run('shell', 'input keyevent 3')
        sleep(1.2)
        witness.update_fixture()
        witness.queue()
        sleep(7)
        assert len(receipts(witness)) == 3
        android.open()
        print('PASS queued issuance waits until the Android app is foregrounded', flush=True)
        wait_for(lambda: len(receipts(witness)) == 4, '238 from desktop plus new fixture catalog', 55)
        observed = receipts(witness)
        assert [value[0] for value in observed] == [235, 236, 237, 238]
        assert 'Example product 2' in observed[-1][1] and 'Example customer 2' in observed[-1][1]
        android.wait_text('0 awaiting synchronization')
        android.capture(args.output / '04-android-synchronized.png')
        print('PASS 237 replay/reconnect, desktop 238, and acknowledged product/customer revision', flush=True)

        stop(server)
        server = None
        android.run('shell', f'am force-stop {PACKAGE}')
        android.open()
        android.wait_text('Phone ready')
        print('PASS ordinary Android process restart retains authority on the same boot', flush=True)

        android.run('reboot')
        wait_for(lambda: android.run('shell', 'getprop sys.boot_completed', timeout=6).strip() == '1',
                 'emulator reboot', timeout=210)
        android.run('shell', 'input keyevent 82')
        android.open()
        android.wait_text('Reconnect to the trusted desktop after restarting the phone.', 70)
        android.capture(args.output / '05-android-reboot-lock.png')
        server = listen(witness, port)
        android.wait_text('Phone ready', 65)
        assert receipts(witness) == observed
        print('PASS offline emulator reboot locks issuance and trusted reconciliation restores the same head', flush=True)

        if args.clock_checks:
            stop(server)
            server = None
            android.run('root')
            wait_for(lambda: android.run('shell', 'id -u', timeout=8).strip() == '0', 'dedicated emulator root', 45)
            android.run('shell', 'settings put global auto_time 0')
            android.run('shell', 'settings put global auto_time_zone 0')
            android.run('shell', 'cmd alarm set-timezone America/Los_Angeles')
            android.wait_text("Phone ready")
            android.open()
            set_clock(android, int((time() - 3600) * 1000))
            # A refresh must read the changed wall clock even while desktop Link is down.
            android.wait_text('The phone clock changed. Reconnect to the trusted desktop before issuing.', 55)
            print('PASS an incorrect device time blocks issuance with the desktop offline', flush=True)

            start = datetime(2027, 3, 31, 18, 28, 40, tzinfo=timezone.utc)
            start_elapsed = monotonic()
            witness.clock = lambda: start + timedelta(seconds=monotonic() - start_elapsed)
            set_clock(android, int(start.timestamp() * 1000))
            server = listen(witness, port)
            android.wait_text('Phone ready', 55)
            witness.queue()
            wait_for(lambda: len(receipts(witness)) == 5, 'final March receipt', 28)
            assert receipts(witness)[-1][0] == 239
            stop(server)
            server = None
            android.wait_text('Paired · Desktop offline', 45)
            android.tap('Start another draft')
            cutoff = datetime(2027, 3, 31, 18, 30, 0, tzinfo=timezone.utc)
            wait_for(lambda: witness.clock() >= cutoff, 'Asia/Kolkata April 1', 100)
            android.wait_text('2027–28')
            android.tap('Issue synthetic invoice')
            android.wait_text('1 awaiting synchronization')
            android.capture(args.output / '06-android-april-rollover.png')
            server = listen(witness, port)
            wait_for(lambda: len(receipts(witness)) == 6, 'offline April 001 mirrored', 55)
            witness.queue()
            wait_for(lambda: len(receipts(witness)) == 7, 'connected April 002 mirrored', 55)
            results = [(ordinal, json.loads(row)['date']) for ordinal, row in receipts(witness)]
            assert results[-3:] == [(239, '2027-03-31'), (1, '2027-04-01'), (2, '2027-04-01')]
            print('PASS native Asia/Kolkata rollover 239 to offline 001 and connected 002 while the display timezone is US Pacific', flush=True)
            android.run('shell', f'am force-stop {PACKAGE}')
            with TemporaryDirectory(prefix='counter-emulator-compare-', dir=args.output) as scratch:
                database = 'counter-synthetic-pilot.db'
                remote = f'/data/user/0/{PACKAGE}/databases/{database}'
                local = Path(scratch) / database
                local.write_bytes(android.run('exec-out', f'cat {remote}', binary=True))
                if android.run('shell', f'test -f {remote}-wal && echo yes || true').strip() == 'yes':
                    local.with_name(database + '-wal').write_bytes(
                        android.run('exec-out', f'cat {remote}-wal', binary=True))
                with closing(sqlite3.connect(local.as_uri() + '?mode=ro', uri=True)) as handset:
                    rows = handset.execute('SELECT ordinal,record FROM invoices ORDER BY cursor').fetchall()
                    assert rows == receipts(witness)
            print('PASS Android SQLite and Windows mirror retain byte-for-byte identical receipt payloads', flush=True)
    finally:
        if server:
            stop(server)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--adb', type=Path, required=True)
    parser.add_argument('--apk', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--clock-checks', action='store_true')
    parser.add_argument('--reuse-unpaired', action='store_true')
    verify(parser.parse_args())
