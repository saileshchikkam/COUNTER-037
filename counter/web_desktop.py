"""Windows desktop host for the same local Material Web build."""

from pathlib import Path
import sys

from PySide6.QtCore import QProcess, QTimer, QUrl
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineUrlRequestInterceptor
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QMainWindow

from .domain import require


class LocalRequests(QWebEngineUrlRequestInterceptor):
    def __init__(self, url, parent):
        super().__init__(parent)
        self.local = QUrl(url)

    def interceptRequest(self, request):
        url = request.requestUrl()
        if url.scheme() in ('data', 'blob') or self.matches(url):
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
    def __init__(self, root, url):
        super().__init__()
        self.setWindowTitle('COUNTER-037 | Billing Studio')
        self.allow_close = False
        self.closing = False
        self.profile = QWebEngineProfile(self)
        self.requests = LocalRequests(url, self.profile)
        self.profile.setUrlRequestInterceptor(self.requests)
        self.profile.downloadRequested.connect(lambda download: self.download(root, download))
        self.view = QWebEngineView(self)
        self.page = Page(self.profile, self.requests, self.view)
        self.view.setPage(self.page)
        self.setCentralWidget(self.view)
        self.view.load(QUrl(url))

    def download(self, root, download):
        folder = root / 'downloads'
        folder.mkdir(exist_ok=True)
        download.setDownloadDirectory(str(folder))
        download.setDownloadFileName(Path(download.downloadFileName()).name)
        download.accept()

    def closeEvent(self, event):
        if self.allow_close:
            event.accept()
            return
        event.ignore()
        if not self.closing:
            self.closing = True
            self.page.runJavaScript("document.dispatchEvent(new Event('counter:flush'))")
            QTimer.singleShot(100, self.check_close)

    def check_close(self):
        self.page.runJavaScript("document.documentElement.dataset.closeState || ''", self.close_when_saved)

    def close_when_saved(self, state):
        if state == 'pending':
            QTimer.singleShot(150, self.check_close)
        elif state == 'failed':
            self.closing = False
        else:
            self.allow_close = True
            self.close()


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
        screen = app.primaryScreen()
        if screen:
            bounds = screen.availableGeometry()
            window.resize(min(1440, bounds.width() - 24), min(900, bounds.height() - 48))
        window.show()
        result = app.exec()
        window.view.setPage(None)
        return result
    finally:
        worker.terminate()
        if not worker.waitForFinished(3000):
            worker.kill()
            worker.waitForFinished(3000)
