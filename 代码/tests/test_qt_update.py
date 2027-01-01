"""更新对话框离屏验收。模拟下载、GitHub 请求和安装程序，不访问网络或启动进程。"""

import importlib.util
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
import unittest
from unittest.mock import Mock, patch

from bh3.storage.game_settings import read_settings, save_setting
from bh3.updates.github import RELEASES, Release, UpdateCancelled, UpdateError


os.environ["QT_QPA_PLATFORM"] = "offscreen"
deps = Path(__file__).resolve().parents[1] / ".gui-deps"
if deps.is_dir():
    sys.path.insert(0, str(deps))

RELEASE = Release("2027.1.2.1", "<b>说明</b>\n第二行", 1024 * 1024, RELEASES + "/tag/v2027.1.2.1")


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "请先安装 requirements-gui.txt")
class UpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from bh3.desktop.qt_gui import QApplication, application
        cls.app = QApplication.instance() or application()

    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.settings = self.root / "游戏设置.json"
        self.check = self.enter_mock("check_latest", RELEASE)
        self.prepare = self.enter_mock("prepare_update", Mock())

    def enter_mock(self, name, result):
        stub = patch("bh3.desktop.qt_update." + name, return_value=result)
        self.addCleanup(stub.stop)
        return stub.start()

    def window(self, version="2027.1.1.1"):
        from bh3.desktop.qt_gui import DailyWindow
        with patch("bh3.desktop.qt_update.current_version", return_value=version):
            window = DailyWindow(self.root, self.settings, no_history=True)
        self.addCleanup(window.close)
        window.resize(940, 660)
        window.show()
        self.app.processEvents()
        if window.updates:
            window.updates.timer.setInterval(5)
        return window

    def wait(self, condition):
        deadline = monotonic() + 3
        while not condition():
            self.assertLess(monotonic(), deadline, "更新窗口未按预期完成")
            self.app.processEvents()
            sleep(0.005)

    def test_source_links_only_to_releases(self):
        window = self.window(None)
        self.assertIsNone(window.updates)
        with patch("bh3.desktop.qt_update.QDesktopServices.openUrl") as show:
            window.update_button.click()
        self.assertEqual(show.call_args.args[0].toString(), RELEASES)
        self.check.assert_not_called()

    def test_manual_adopts_startup_check_and_remembers_preferences(self):
        window = self.window()
        dialog = window.updates
        dialog.startup_check()
        window.update_button.click()
        dialog.startup_check()
        self.wait(lambda: not dialog.timer.isActive())
        self.check.assert_called_once_with("2027.1.1.1")
        self.assertTrue(dialog.isVisible())
        self.assertEqual(dialog.notes.toPlainText(), RELEASE.notes)
        self.assertIn(RELEASE.version, dialog.heading.text())
        dialog.auto_check.click()
        dialog.skip.click()
        self.assertFalse(dialog.isVisible())
        self.assertEqual(read_settings(self.settings), {"check_updates": False, "skip_version": RELEASE.version})
        self.assertEqual(window.update_button.text(), "检查更新")
        self.prepare.assert_not_called()
        other = self.window()
        other.updates.startup_check()
        self.assertFalse(other.updates.timer.isActive())
        other.update_button.click()
        self.wait(lambda: not other.updates.timer.isActive())
        self.assertTrue(other.updates.action.isVisible())
        other.updates.reject()

    def test_skip_and_task_do_not_interrupt_user(self):
        save_setting(self.settings, "skip_version", RELEASE.version)
        window = self.window()
        dialog = window.updates
        dialog.startup_check()
        self.wait(lambda: not dialog.timer.isActive())
        self.assertEqual(window.update_button.text(), "检查更新")
        self.assertFalse(dialog.isVisible())

        save_setting(self.settings, "skip_version", "")
        busy = self.window()
        dialog = busy.updates
        dialog.startup_check()
        busy.worker = Mock(stopping=False)
        try:
            busy.refresh_selection()
            self.wait(lambda: not dialog.timer.isActive())
            self.assertEqual(busy.update_button.text(), "有新版本")
            self.assertFalse(busy.update_button.isEnabled())
            self.assertFalse(dialog.isVisible())
            self.assertEqual((busy.width(), busy.height()), (940, 660))
        finally:
            busy.worker = None

    def test_failure_and_no_update_do_not_launch_installer(self):
        self.check.side_effect = [UpdateError("请求失败"), None]
        window = self.window()
        dialog = window.updates
        window.update_button.click()
        self.wait(lambda: not dialog.timer.isActive())
        self.assertEqual(dialog.status.text(), "请求失败")
        dialog.action.click()
        self.wait(lambda: not dialog.timer.isActive())
        self.assertEqual(dialog.heading.text(), "已是最新版本")
        self.assertFalse(dialog.action.isVisible())
        self.prepare.assert_not_called()

    def test_cancel_download_and_retry_handoff(self):
        def download(release, progress, cancelled):
            progress(512, 1024)
            deadline = monotonic() + 3
            while not cancelled() and monotonic() < deadline:
                sleep(0.005)
            raise UpdateCancelled("已取消")

        window = self.window()
        dialog = window.updates
        window.update_button.click()
        self.wait(lambda: not dialog.timer.isActive())
        self.prepare.side_effect = download
        dialog.action.click()
        self.wait(lambda: dialog.progress.value() == 50)
        with patch("bh3.desktop.qt_run.Worker") as worker:
            window.start("run")
            worker.assert_not_called()
        dialog.later.click()
        self.wait(lambda: not dialog.timer.isActive())
        self.assertEqual(dialog.heading.text(), "下载已取消")
        self.assertTrue(window.isVisible())

        self.prepare.side_effect = None
        handoff = self.prepare.return_value
        handoff.launch.side_effect = [UpdateError("交接失败"), None]
        dialog.action.click()
        self.wait(lambda: not dialog.timer.isActive())
        handoff.cleanup.assert_called_once()
        self.assertEqual(dialog.status.text(), "交接失败")
        self.assertTrue(window.isVisible())
        dialog.action.click()
        self.wait(lambda: not window.isVisible())
        self.assertEqual(handoff.launch.call_count, 2)
        handoff.cleanup.assert_called_once()

    def test_close_during_preparation_cleans_verified_files_without_launching(self):
        ready, handoff = Event(), Mock()
        self.addCleanup(ready.set)
        self.prepare.side_effect = lambda *_: ready.wait(3) and handoff
        window = self.window()
        dialog = window.updates
        window.update_button.click()
        self.wait(lambda: not dialog.timer.isActive())
        dialog.action.click()
        self.assertFalse(window.close())
        ready.set()
        self.wait(lambda: not window.isVisible())
        handoff.cleanup.assert_called_once()
        handoff.launch.assert_not_called()
