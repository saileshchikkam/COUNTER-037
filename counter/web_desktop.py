"""Windows desktop host for the same local Material Web build."""

from pathlib import Path
from hashlib import sha256
from secrets import token_hex
import sys
from time import monotonic

from PySide6.QtCore import QLockFile, QProcess, QProcessEnvironment, QTimer, QUrl
from PySide6.QtGui import QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineUrlRequestInterceptor
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox

from .documents import Documents
from .domain import BillingError, require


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
    def __init__(self, profile, requests, parent):
        super().__init__(profile, parent)
        self.requests = requests

    def acceptNavigationRequest(self, url, navigation_type, main_frame):
        return self.requests.matches(url)


class Window(QMainWindow):
    def __init__(self, root, url, token=None):
        super().__init__()
        self.setWindowTitle('COUNTER-037 | Billing Studio')
        self.allow_close = False
        self.closing = False
        self.profile = QWebEngineProfile(self)
        self.requests = LocalRequests(url, self.profile, token)
        self.profile.setUrlRequestInterceptor(self.requests)
        self.profile.downloadRequested.connect(lambda download: self.download(root, download))
        self.view = QWebEngineView(self)
        self.page = Page(self.profile, self.requests, self.view)
        self.view.setPage(self.page)
        self.setCentralWidget(self.view)
        self.view.load(QUrl(url))

    def download(self, root, download):
        try:
            folder = Documents(root).folder('downloads', create=True)
            name = Path(download.downloadFileName()).name
            require(name not in ('', '.', '..') and ':' not in name and (folder / name).resolve() == folder / name,
                    'The download path is redirected or invalid.')
            download.setDownloadDirectory(str(folder))
            download.setDownloadFileName(name)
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
            self.closing = True
            self.close_deadline = monotonic() + 12
            self.page.runJavaScript("delete document.documentElement.dataset.closeState; "
                                    "document.dispatchEvent(new Event('counter:flush'))", self.check_close)

    def check_close(self, *_):
        self.page.runJavaScript("document.documentElement.dataset.closeState || ''", self.close_when_saved)

    def close_when_saved(self, state):
        if state == 'pending' and monotonic() < self.close_deadline:
            QTimer.singleShot(150, self.check_close)
        else:
            if state not in ('', 'ready'):
                result = QMessageBox.warning(self, 'Draft not saved', 'Stay open to retry saving, or close with unsaved changes.',
                                             QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                                             QMessageBox.StandardButton.Cancel)
                if result != QMessageBox.StandardButton.Discard:
                    self.closing = False
                    return
            self.allow_close = True
            self.close()

    def focus(self):
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()


def show_window(app, window):
    screen = app.primaryScreen()
    if screen:
        bounds = screen.availableGeometry()
        window.resize(min(1440, bounds.width() - 24), min(900, bounds.height() - 48))
    window.show()
    result = app.exec()
    window.view.setPage(None)
    return result


def release_desktop(app, root, documents):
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
    worker.setArguments(['--worker', str(documents)])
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
                'The billing engine could not open its test store. Check its database and permissions.')
        ready.close()
        app.setWindowIcon(QIcon(str(Path(sys._MEIPASS) / 'ganesha.ico')))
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
        return show_window(app, window)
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
