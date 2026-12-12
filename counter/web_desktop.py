"""Windows desktop host for the same local Material Web build."""

import ctypes
import json
from pathlib import Path
from hashlib import sha256
import re
from secrets import token_hex
import sys
from time import monotonic
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener
from uuid import UUID

from PySide6.QtCore import QLockFile, QProcess, QProcessEnvironment, QTimer, QUrl
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineUrlRequestInterceptor
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox

from .documents import Documents
from .domain import BillingError, require
from .native_print import print_original


def downloads_folder():
    folder_id = (ctypes.c_byte * 16).from_buffer_copy(UUID('374DE290-123F-4565-9164-39C4925E467B').bytes_le)
    value = ctypes.c_wchar_p()
    result = ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(folder_id), 0, None, ctypes.byref(value))
    try:
        require(result == 0 and value.value, 'Windows Downloads is unavailable.')
        path = Path(value.value).resolve(strict=True)
        require(path.is_dir() and not str(path).startswith('\\\\'), 'Windows Downloads is unavailable on this computer.')
        return path
    finally:
        if value:
            ctypes.windll.ole32.CoTaskMemFree(value)


class LocalRequests(QWebEngineUrlRequestInterceptor):
    def __init__(self, url, parent, token=None):
        super().__init__(parent)
        self.local = QUrl(url)
        self.token = token

    def interceptRequest(self, request):
        url = request.requestUrl()
        if self.matches(url):
            if self.token:
                request.setHttpHeader(b'X-Counter-Desktop', self.token)
            return
        if url.scheme() in ('data', 'blob'):
            return
        request.block(True)

    def matches(self, url):
        return (url.scheme(), url.host(), url.port()) == (self.local.scheme(), self.local.host(), self.local.port())


class Page(QWebEnginePage):
    def __init__(self, profile, requests, parent, command):
        super().__init__(profile, parent)
        self.requests = requests
        self.command = command

    def acceptNavigationRequest(self, url, navigation_type, main_frame):
        if not self.requests.matches(url):
            return False
        if url.path().startswith('/desktop-command/'):
            if main_frame and self.requests.token and not url.hasQuery() and not url.hasFragment():
                path = url.path()
                QTimer.singleShot(0, lambda: self.command(path))
            return False
        return True


class Window(QMainWindow):
    def __init__(self, root, url, token=None):
        super().__init__()
        self.setWindowTitle(f'{QApplication.applicationName()} | GST Billing Studio')
        self.allow_close = False
        self.closing = False
        self.printing = False
        self.profile = QWebEngineProfile(self)
        self.requests = LocalRequests(url, self.profile, token)
        self.profile.setUrlRequestInterceptor(self.requests)
        self.profile.downloadRequested.connect(lambda download: self.download(root, download))
        self.view = QWebEngineView(self)
        self.page = Page(self.profile, self.requests, self.view, self.command)
        self.view.setPage(self.page)
        self.setCentralWidget(self.view)
        if token:
            self.fullscreen_shortcut = QShortcut(QKeySequence('F11'), self)
            self.fullscreen_shortcut.activated.connect(self.toggle_fullscreen)
        self.view.load(QUrl(url))

    def download(self, root, download):
        try:
            folder = downloads_folder() if self.requests.token else Documents(root).folder('downloads', create=True)
            name = Path(download.downloadFileName()).name
            require(name not in ('', '.', '..') and ':' not in name and (folder / name).resolve() == folder / name,
                    'The download path is redirected or invalid.')
            target = folder / name
            if target.exists():
                target = target.with_stem(f'{target.stem} - {token_hex(4)}')
            require(not target.exists() and target.resolve() == target, 'The destination already exists.')
            download.setDownloadDirectory(str(folder))
            download.setDownloadFileName(target.name)
            download.accept()
        except (OSError, BillingError):
            download.cancel()
            QMessageBox.warning(self, 'Download unavailable', 'Check access to the local downloads folder and try again.')

    def closeEvent(self, event):
        if self.allow_close:
            event.accept()
            return
        event.ignore()
        if not self.closing:
            self.begin_close()

    def begin_close(self):
        self.closing = True
        self.view.setEnabled(False)
        self.close_deadline = monotonic() + 12
        self.close_id = token_hex(12)
        self.page.runJavaScript(f"document.documentElement.dataset.closeState = 'pending:{self.close_id}'; "
                                f"if (document.querySelector('main.startup') && !document.querySelector('#billing-editor')) "
                                f"document.documentElement.dataset.closeState = 'startup:{self.close_id}'; else "
                                f"document.dispatchEvent(new CustomEvent('counter:flush', {{detail: '{self.close_id}'}}));",
                                self.check_close)

    def check_close(self, *_):
        self.page.runJavaScript("document.documentElement.dataset.closeState || ''", self.close_when_saved)

    def close_when_saved(self, state):
        if state in (None, '', f'pending:{self.close_id}') and monotonic() < self.close_deadline:
            QTimer.singleShot(150, self.check_close)
        else:
            if state not in (f'ready:{self.close_id}', f'startup:{self.close_id}'):
                result = QMessageBox.warning(self, 'Draft not saved', 'Retry saving, stay open, or close and discard unsaved changes.',
                                             QMessageBox.StandardButton.Retry | QMessageBox.StandardButton.Discard |
                                             QMessageBox.StandardButton.Cancel,
                                             QMessageBox.StandardButton.Cancel)
                if result == QMessageBox.StandardButton.Retry:
                    self.begin_close()
                    return
                if result != QMessageBox.StandardButton.Discard:
                    self.closing = False
                    self.view.setEnabled(True)
                    return
            self.allow_close = True
            self.close()

    def toggle_fullscreen(self):
        self.showMaximized() if self.isFullScreen() else self.showFullScreen()

    def command(self, path):
        if path == '/desktop-command/windowed':
            if self.isFullScreen():
                self.showMaximized()
            return
        match = re.fullmatch(r'/desktop-command/print/([0-9a-f-]{36})', path)
        if not match or self.printing or self.closing:
            return
        self.printing = True
        try:
            origin = self.requests.local.toString().rstrip('/')
            request = Request(origin + '/api/desktop-print', data=json.dumps({'id': match[1]}).encode(), headers={
                'Content-Type': 'application/json', 'Origin': origin, 'X-Counter-037': 'billing',
                'X-Counter-Desktop': self.requests.token.decode('ascii')})
            try:
                with build_opener(ProxyHandler({})).open(request, timeout=7) as response:
                    content = response.read(32_000_001)
                    require(len(content) <= 32_000_000 and content.startswith(b'%PDF-'), 'The original PDF could not be read.')
            except HTTPError as error:
                raise BillingError('The verified original is unavailable. Retry its archive in Data Vault.') from error
            print_original(content, 'COUNTER-037 archived invoice', self)
        except (OSError, ValueError, RuntimeError) as error:
            message = str(error) if isinstance(error, BillingError) else 'Windows could not print the archived invoice.'
            QMessageBox.warning(self, 'Print unavailable', message)
        finally:
            self.printing = False

    def focus(self):
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()


def show_window(app, window, *, fullscreen=False):
    screen = app.primaryScreen()
    if screen:
        bounds = screen.availableGeometry()
        window.resize(min(1440, bounds.width() - 24), min(900, bounds.height() - 48))
    window.showFullScreen() if fullscreen else window.show()
    result = app.exec()
    window.view.setPage(None)
    return result


def release_desktop(app, root, documents, *, production=False):
    key = sha256(str(root).casefold().encode()).hexdigest()[:32]
    activation = f'COUNTER-037-focus-{key}'
    lock = QLockFile(str(root / 'desktop.lock'))
    if not lock.tryLock(0):
        existing = QLocalSocket()
        existing.connectToServer(activation)
        require(existing.waitForConnected(3000), 'COUNTER-037 is already starting or closing this store. Try again shortly.')
        return 0

    activator = QLocalServer()
    activator.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    require(activator.listen(activation), 'The local window activation service could not start.')
    ready = QLocalServer()
    ready.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    ready_name = f'COUNTER-037-worker-{token_hex(24)}'
    require(ready.listen(ready_name), 'The local billing engine could not establish its private channel.')
    token = token_hex(32)
    environment = QProcessEnvironment.systemEnvironment()
    environment.insert('COUNTER_DESKTOP_CHANNEL', ready_name)
    environment.insert('COUNTER_DESKTOP_TOKEN', token)
    worker = QProcess()
    worker.setProcessEnvironment(environment)
    worker.setProgram(sys.executable)
    worker.setArguments(['--worker', str(documents), *(['--production'] if production else [])])
    worker.start()
    channel = None
    try:
        require(worker.waitForStarted(5000) and ready.waitForNewConnection(12000)[0],
                'The billing engine could not start. Check access to the selected data folder.')
        channel = ready.nextPendingConnection()
        require(channel.bytesAvailable() or channel.waitForReadyRead(16000), 'The billing engine did not respond.')
        address = bytes(channel.readAll()).decode('ascii')
        url = QUrl(address)
        require(url.scheme() == 'http' and url.host() == '127.0.0.1' and url.port() > 0 and url.path() == '/',
                'The billing engine could not open its data store. Check its database and permissions.')
        ready.close()
        app.setWindowIcon(QIcon(str(Path(sys._MEIPASS) / 'counter-mark.ico')))
        window = Window(documents, address, token.encode('ascii'))

        def activate():
            while activator.hasPendingConnections():
                request = activator.nextPendingConnection()
                request.abort()
                request.deleteLater()
            window.focus()

        activator.newConnection.connect(activate)
        if activator.hasPendingConnections():
            activate()
        return show_window(app, window, fullscreen=True)
    finally:
        if channel:
            channel.abort()
        if not worker.waitForFinished(6000):
            worker.terminate()
            if not worker.waitForFinished(1500):
                worker.kill()
                worker.waitForFinished(2000)
        lock.unlock()


def launch(root, port):
    app = QApplication([sys.argv[0]])
    app.setApplicationName('COUNTER-037')
    worker = QProcess()
    worker.setProgram(sys.executable)
    worker.setArguments(['-m', 'counter.web', '--port', str(port), '--data-dir', str(root)])
    worker.start()
    try:
        require(worker.waitForStarted(5000) and worker.waitForReadyRead(8000),
                bytes(worker.readAllStandardError()).decode(errors='replace').strip() or 'Could not start the local billing engine.')
        url = bytes(worker.readLine()).decode().strip()
        require(url.startswith('http://127.0.0.1:'), 'The local billing engine did not return a preview address.')
        print(url, flush=True)
        window = Window(root, url)
        return show_window(app, window)
    finally:
        worker.terminate()
        if not worker.waitForFinished(3000):
            worker.kill()
            worker.waitForFinished(3000)
