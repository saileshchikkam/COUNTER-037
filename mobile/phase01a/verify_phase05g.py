"""Focused Phase 05G checks on isolated synthetic stores and native handoff."""
from contextlib import closing
import ctypes
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import patch
from uuid import uuid4

from PySide6.QtGui import QGuiApplication
from PySide6.QtWebEngineCore import QWebEngineDownloadRequest

from counter.desktop_store import upgrade_guard
from counter.edition import temporary_edition
from counter.fonts import load_fonts
from counter.mobile_link import MobileLink
from counter.operating import CANDIDATE
from counter.web import Billing, open_environment
from counter.web_desktop import Window, launch_verified_update
from mobile.phase01a.verify_phase05f import PUBLIC_PROFILE, _sample_draft
from mobile.phase00.key_link import PROFILE


class Phase05GTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])
        load_fonts(cls.app)

    def test_refresh_preserves_drafts_and_authority_in_each_edition(self):
        for edition in ("public", "private"):
            with self.subTest(edition=edition), temporary_edition(edition), TemporaryDirectory() as directory:
                root = Path(directory).resolve()
                with closing(open_environment(root / "Store", CANDIDATE, create=True)) as store, MobileLink(root / "witness", lab=True, edition=edition) as link:
                    store.save_profile(PUBLIC_PROFILE if edition == "public" else PROFILE)
                    billing = Billing(store, root / "Documents", mobile_link=link)
                    draft = _sample_draft()
                    store.save_draft(draft)
                    before = store.get_draft(draft["id"])
                    with closing(link.witness.connect()) as db:
                        authority = db.execute("SELECT * FROM authority_state").fetchall()
                    link.action("link-connect", {"address": "127.0.0.1"})
                    wake = link.witness.wake_revision
                    for _ in range(3):
                        billing.action("link-refresh", {})
                        state = billing.action("refresh-state", {})
                        self.assertNotIn("record", state)
                        self.assertEqual(store.get_draft(draft["id"]), before)
                    self.assertNotEqual(link.witness.wake_revision, wake)
                    with closing(link.witness.connect()) as db:
                        self.assertEqual(db.execute("SELECT * FROM authority_state").fetchall(), authority)
                        self.assertEqual(db.execute("SELECT count(*) FROM receipts").fetchone()[0], 0)

    def test_download_feedback_requires_an_existing_completed_file(self):
        states = QWebEngineDownloadRequest.DownloadState
        with TemporaryDirectory() as directory:
            target = Path(directory).resolve() / "Invoice-001.pdf"
            messages = []
            host = SimpleNamespace(completed_downloads={}, notify_download=lambda text, **kw: messages.append((text,kw)))
            def download(state, count=3):
                return SimpleNamespace(isFinished=lambda:True, state=lambda:state, receivedBytes=lambda:count)
            Window.download_finished(host,download(states.DownloadCompleted),target)
            self.assertTrue(messages[-1][1]["error"])
            target.write_bytes(b"PDF")
            Window.download_finished(host,download(states.DownloadCompleted),target)
            self.assertEqual(list(host.completed_downloads.values()),[target])
            self.assertEqual(messages[-1][1]["token"],next(iter(host.completed_downloads)))
            size=len(messages)
            Window.download_finished(host,download(states.DownloadCancelled),target)
            self.assertEqual(len(messages),size)
            Window.download_finished(host,download(states.DownloadCompleted,8),target)
            self.assertTrue(messages[-1][1]["error"])

    def test_update_guard_and_verified_handoff(self):
        api = ctypes.windll.kernel32
        api.OpenMutexW.restype = ctypes.c_void_p
        name = "COUNTER-05G-test-" + uuid4().hex
        def held():
            handle = api.OpenMutexW(0x100000,False,ctypes.c_wchar_p("Local" + chr(92) + name))
            if handle: api.CloseHandle(ctypes.c_void_p(handle))
            return bool(handle)
        self.assertFalse(held())
        with upgrade_guard(name):
            self.assertTrue(held())
            with upgrade_guard(name): self.assertTrue(held())
            self.assertTrue(held())
        self.assertFalse(held())
        with TemporaryDirectory() as directory:
            root=Path(directory).resolve()
            store=root/"Store"
            staging=root/"update-staging"
            staging.mkdir()
            package=staging/"verified.exe"
            package.write_bytes(b"synthetic fixture")
            handoff={"path":str(package),"sha256":sha256(package.read_bytes()).hexdigest()}
            with patch("subprocess.Popen") as run, patch("counter.web_desktop.QMessageBox.warning") as warn:
                launch_verified_update(store,root,handoff,public=True)
                args=run.call_args.args[0]
                self.assertIn("/STOREMODE=reconnect",args)
                self.assertIn("/DATADIR="+str(root),args)
                launch_verified_update(store,root,handoff,public=False)
                self.assertNotIn("/STOREMODE=reconnect",run.call_args.args[0])
                package.write_bytes(b"modified")
                launch_verified_update(store,root,handoff,public=True)
                self.assertEqual(run.call_count,2)
                warn.assert_called_once()


if __name__ == "__main__":
    main()
