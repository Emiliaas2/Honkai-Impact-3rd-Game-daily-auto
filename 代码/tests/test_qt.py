"""离屏验证主窗口，所有文件和任务均使用临时目录或模拟对象。"""

import importlib.util
import os
from pathlib import Path
from queue import SimpleQueue
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import call, patch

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
    @patch("bh3.desktop.qt_run.allow_foreground")
    def test_restart_does_not_restore_completed_unsaved_resume(self, foreground, worker):
        from bh3.desktop.qt_gui import DailyWindow
        from bh3.storage.debug_trace import DebugTrace
        from bh3.storage.run_history import select_run

        trace = DebugTrace(self.root)
        trace.record("本轮计划", "", 模式="debug", 任务=["commissions"], 委托上限=2)
        trace.record("中止", "")
        settings = self.root / "游戏设置.json"
        window = DailyWindow(self.root, settings, no_history=False)
        self.addCleanup(window.close)
        window.save_history_check.setChecked(False)
        worker.return_value.stopping = False
        window.resume_run()
        self.assertEqual(worker.call_args.args, ("debug", ["commissions"], 2))
        self.assertTrue(worker.call_args.kwargs["no_history"])
        select_run(self.root, None)
        window.update_screenshot([{"事件": "本轮计划", "模式": "debug", "任务": ["commissions"], "委托上限": 2},
                                  {"事件": "任务结果", "任务键": "commissions", "结果": "已完成"},
                                  {"事件": "完成", "步骤": "返回舰桥"}])
        window.finish(0)
        window.save_history_check.setChecked(True)
        window.close()
        restarted = DailyWindow(self.root, settings)
        self.addCleanup(restarted.close)
        self.assertTrue(restarted.save_history_check.isChecked())
        self.assertFalse(restarted.resume_button.isEnabled())

    @patch("bh3.desktop.qt_run.Worker")
    @patch("bh3.desktop.qt_run.allow_foreground")
    def test_finish_matches_task_summary(self, foreground, worker):
        w = self.window
        w.set_selection(["commissions"])
        plan = {"事件": "本轮计划", "模式": "run", "委托上限": 2, "任务": ["commissions"]}
        for result, status, count in (("待核对", "有待核对", 0), ("已跳过", "有跳过项", 1),
                                      ("部分完成", "部分完成", 1), ("已完成", "已完成", 1),
                                      ("中止", "运行中止", 0), ("停止", "已停止", 0)):
            with self.subTest(result=result):
                worker.return_value.stopping = False
                w.start("run")
                failed = result in ("中止", "停止")
                worker.return_value.stopping = result == "停止"
                w.update_screenshot([plan, {"事件": "任务结果", "任务键": "commissions", "结果": result},
                                     {"事件": "中止" if failed else "完成", "步骤": "返回舰桥" if count else ""}])
                w.finish(int(failed))
                self.assertEqual(w.status.text(), status)
                self.assertIn(f"已处理 {count} 项", w.history_text.text())
                self.assertIn(f"{count} / 1", w.progress_text.text())
                self.assertEqual("已返回舰桥" in w.stage.text(), bool(count))

    @patch("bh3.desktop.qt_run.Worker")
    @patch("bh3.desktop.qt_run.allow_foreground")
    def test_failed_dispatch_is_named_and_not_resumable(self, foreground, worker):
        w = self.window
        worker.return_value.stopping = False
        w.set_selection(["expedition_dispatch"])
        w.start("run")
        w.update_screenshot([
            {"事件": "本轮计划", "模式": "run", "委托上限": 1, "任务": ["expedition_dispatch"]},
            {"事件": "准备确认资源", "任务键": "expedition_dispatch"},
            {"事件": "任务结果", "任务键": "expedition_dispatch", "步骤": "家园远征派遣",
             "结果": "失败", "原因": "未检测到成功按钮。"},
        ])
        self.assertEqual(w.overlay.tone, "warning_text")
        w.update_screenshot([{"事件": "中止", "步骤": "远征派遣结果"}])
        w.finish(1)
        self.assertEqual(w.status.text(), "任务失败")
        self.assertIn("家园远征派遣", w.stage.text())
        self.assertIn("失败 1 项", w.history_text.text())
        self.assertIn("失败 · 家园远征派遣", w.history_text.toolTip())
        self.assertIn("失败 · 家园远征派遣", w.logs.toPlainText())
        self.assertEqual(w.progress.value(), 0)
        self.assertFalse(w.resume_button.isEnabled())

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
        self.assertFalse(window.timer.isActive())
        self.assertEqual(len(window.selected()), 15)
        self.assertIn("arena_sweep", window.selected())
        window.set_selection(["work_dispatch"])
        fake = worker.return_value
        fake.messages = SimpleQueue()
        fake.stopping = False
        window.preview_button.click()
        self.assertTrue(window.timer.isActive())
        self.assertEqual(worker.call_args.args[:2], ("preview", ["work_dispatch"]))
        self.assertFalse(window.cleanup_button.isEnabled())
        fake.messages.put(("finished", 0))
        window.timer.timeout.emit()
        self.assertFalse(window.timer.isActive())
        self.assertEqual(window.stage.text(), "预演完成")
        self.assertTrue(window.cleanup_button.isEnabled())

    def test_weekly_shop_defaults_and_saved_selection(self):
        from bh3.storage.task_presets import TaskSelection

        window = self.window
        self.assertEqual(window.checks["shop_reward"].text(), "商城奖励")
        self.assertEqual(window.selected()[2:5], ["early_tasks", "shop_reward", "commissions"])
        window.saved_presets = {"原有选择": TaskSelection(("sign", "daily_rewards"))}
        window.refresh_presets()
        for name in ("只领奖", "完整日常（含消耗）"):
            window.clear.click()
            window.use_preset(window.preset_box.findText(name))
            self.assertIn("shop_reward", window.selected())
        window.use_preset(window.preset_box.findText("原有选择"))
        self.assertEqual(window.selected(), ["sign", "daily_rewards"])
        window.clear.click()
        window.checks["shop_reward"].click()
        self.assertEqual(window.selected(), ["shop_reward"])
        self.assertTrue(window.run_button.isEnabled())

    @patch("bh3.desktop.qt_run.Worker")
    def test_replay_loads_latest_usable_image_per_poll(self, worker):
        window = self.window
        fake = worker.return_value
        fake.stopping = False
        fake.messages = SimpleQueue()
        window.start("replay", replay=self.root)
        with patch.object(window.screenshot, "load", side_effect=[True, False, True]) as load:
            for line in ("等待 · 任务", "回放图：1.png", "匹配 · 任务", "回放图：2.png"):
                fake.messages.put(("line", line))
            window.poll()
            load.assert_called_once_with(Path("2.png"))
            self.assertEqual(window.stage.text(), "任务")
            self.assertEqual(window.logs.toPlainText(), "等待 · 任务\n匹配 · 任务")
            load.reset_mock()
            fake.messages.put(("line", "回放图：3.png"))
            fake.messages.put(("line", "回放图：4.png"))
            fake.messages.put(("finished", 0))
            window.timer.timeout.emit()
            self.assertEqual(load.call_args_list, [call(Path("4.png")), call(Path("3.png"))])
            self.assertEqual(window.screenshot_kind.text(), "回放截图")
            self.assertEqual(window.status.text(), "回放完成")
            self.assertFalse(window.timer.isActive())

    @patch("bh3.desktop.game_overlay.time")
    @patch("bh3.desktop.game_overlay.foreground", return_value=0)
    @patch("bh3.desktop.qt_run.allow_foreground")
    @patch("bh3.desktop.qt_run.Worker")
    def test_timer_keeps_overlay_alive_for_six_seconds(self, worker, allow, foreground, clock):
        window = self.window
        fake = worker.return_value
        fake.stopping = False
        fake.messages = SimpleQueue()
        window.start("run")
        fake.messages.put(("trace", {"事件": "游戏窗口", "窗口句柄": 123, "进程号": 456}))
        fake.messages.put(("finished", 0))
        clock.monotonic.return_value = 10
        window.timer.timeout.emit()
        self.assertIsNone(window.worker)
        self.assertTrue(window.timer.isActive())
        foreground.assert_called_once()
        clock.monotonic.return_value = 15.9
        window.timer.timeout.emit()
        self.assertTrue(window.timer.isActive())
        clock.monotonic.return_value = 16
        window.timer.timeout.emit()
        self.assertFalse(window.timer.isActive())
        self.assertFalse(window.overlay.isVisible())

    @patch("bh3.desktop.qt_run.allow_foreground")
    @patch("bh3.desktop.qt_run.Worker")
    def test_pointer_preview_keeps_waiting_for_confirmation(self, worker, allow):
        window = self.window
        worker.return_value.stopping = False
        window.start("debug")
        with patch.object(window.screenshot, "load_data", return_value=True):
            for event, expected in (("等待资源确认", "等待确认"), ("运行暂停", "已暂停"),
                                    ("恢复运行", "等待确认"), ("指向目标", "等待确认"),
                                    ("指向失败", "等待确认"), ("界面匹配", "运行中")):
                entry = {"事件": event, "步骤": "远征派遣"}
                if event == "恢复运行":
                    entry["等待确认"] = True
                elif event != "运行暂停":
                    entry["截图数据"] = "AA=="
                window.update_screenshot([entry])
                self.assertEqual(window.status.text(), expected, event)
        window.finish(1)

    @patch("bh3.desktop.qt_run.allow_foreground")
    @patch("bh3.desktop.qt_run.Worker")
    def test_closing_during_run_does_not_reopen_overlay(self, worker, allow):
        window = self.window
        fake = worker.return_value
        fake.stopping = False
        fake.messages = SimpleQueue()
        window.start("run")
        window.close()
        fake.stop.assert_called_once()
        self.assertTrue(window.timer.isActive())
        fake.stopping = True
        fake.messages.put(("trace", {"事件": "游戏窗口", "窗口句柄": 123, "进程号": 456}))
        fake.messages.put(("finished", 1))
        with patch.object(window.overlay, "sync") as sync:
            window.timer.timeout.emit()
            sync.assert_not_called()
        self.assertIsNone(window.worker)
        self.assertFalse(window.timer.isActive())

    @patch("bh3.desktop.qt_run.Worker")
    def test_cleanup_failure_does_not_block_next_run(self, worker):
        window = self.window
        fake = worker.return_value
        fake.stopping = False
        fake.cleanup.side_effect = PermissionError("目录被占用")
        window.start("preview")
        window.finish(0)
        self.assertIn("目录被占用", window.logs.toPlainText())
        self.assertEqual(window.stage.text(), "预演完成")
        self.assertTrue(window.run_button.isEnabled())

    @patch("bh3.desktop.game_path_dialog.Thread")
    @patch("bh3.desktop.game_path_dialog.GamePathDialog.restore")
    def test_path_lookup_only_polls_while_searching(self, restore, thread):
        from bh3.desktop.game_path_dialog import GamePathDialog

        dialog = GamePathDialog(self.root / "游戏设置.json", self.window)
        self.addCleanup(dialog.reject)
        self.assertFalse(dialog.timer.isActive())
        dialog.search()
        self.assertTrue(dialog.timer.isActive())
        dialog.search()
        self.assertTrue(dialog.cancel.is_set())
        dialog.results.put((None, None))
        dialog.timer.timeout.emit()
        self.assertFalse(dialog.timer.isActive())
        dialog.search()
        self.assertTrue(dialog.timer.isActive())
        dialog.results.put((None, "读取失败"))
        dialog.timer.timeout.emit()
        self.assertFalse(dialog.timer.isActive())
        self.assertIn("读取失败", dialog.feedback.text())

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
