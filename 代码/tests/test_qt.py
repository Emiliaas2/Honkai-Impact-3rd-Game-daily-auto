"""离屏验证主窗口，所有文件和任务均使用临时目录或模拟对象。"""

import importlib.util
import os
from pathlib import Path
from queue import SimpleQueue
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_cleanup import make_record


os.environ["QT_QPA_PLATFORM"] = "offscreen"
deps = Path(__file__).resolve().parents[1] / ".gui-deps"
if deps.is_dir():
    sys.path.insert(0, str(deps))


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "请先安装 requirements-gui.txt")
class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from bh3.desktop.qt_gui import application
        cls.app = application()

    def setUp(self):
        from bh3.desktop.qt_gui import DailyWindow
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.window = DailyWindow(self.root, self.root / "游戏设置.json", no_history=True)
        self.addCleanup(self.window.close)

    @patch("bh3.desktop.qt_run.Worker")
    def test_preview_and_replay_preserve_resume(self, worker):
        window = self.window
        worker.return_value.stopping = False
        window.run_result.consume([{"事件": "本轮计划", "模式": "run", "委托上限": 2,
                                    "任务": ["commissions"]}, {"事件": "中止"}])
        for mode in ("preview", "replay"):
            window.start(mode)
            window.update_screenshot([{"事件": "完成"}])
            window.finish(0)
            self.assertTrue(window.resume_button.isEnabled())
            self.assertEqual(window.run_result.remaining, ("commissions",))

    @patch("bh3.desktop.qt_run.Worker")
    def test_preview_disables_cleanup_until_finished(self, worker):
        window = self.window
        self.assertEqual(len(window.selected()), 13)
        window.set_selection(["work_dispatch"])
        fake = worker.return_value
        fake.messages = SimpleQueue()
        fake.stopping = False
        window.preview_button.click()
        self.assertEqual(worker.call_args.args[:2], ("preview", ["work_dispatch"]))
        self.assertFalse(window.cleanup_button.isEnabled())
        fake.messages.put(("finished", 0))
        window.poll()
        self.assertEqual(window.stage.text(), "预演完成")
        self.assertTrue(window.cleanup_button.isEnabled())

    @patch("bh3.desktop.qt_run.QFile")
    @patch("bh3.desktop.qt_run.QInputDialog.getInt", return_value=(30, True))
    @patch("bh3.desktop.qt_run.QMessageBox")
    def test_cleanup_requires_confirmation(self, message, days, files):
        folder = make_record(self.root, "预演-20000101-000000-abcdefgh", "预演")
        files.supportsMoveToTrash.return_value = True
        files.moveToTrash.return_value = (True, "")
        prompt = message.return_value
        prompt.clickedButton.return_value = None
        self.window.cleanup_records()
        files.moveToTrash.assert_not_called()
        prompt.clickedButton.return_value = prompt.addButton.return_value
        self.window.cleanup_records()
        files.moveToTrash.assert_called_once_with(str(folder))
        self.assertIn("已将 1 份旧记录移入回收站", self.window.logs.toPlainText())
