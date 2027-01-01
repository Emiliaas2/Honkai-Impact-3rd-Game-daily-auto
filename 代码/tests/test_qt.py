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
        self.assertEqual(w.screenshot.text(), "本轮未取得截图")
        self.assertIn("未检测到成功按钮", w.result_detail.toPlainText())
        self.assertIn("核对", w.result_detail.toPlainText())
        self.assertIn("失败 1 项", w.history_text.text())
        self.assertIn("失败 · 家园远征派遣", w.history_text.toolTip())
        self.assertIn("失败 · 家园远征派遣", w.logs.toPlainText())
        self.assertEqual(w.progress.value(), 0)
        self.assertFalse(w.resume_button.isEnabled())

    @patch("bh3.desktop.qt_run.Worker")
    @patch("bh3.desktop.qt_run.allow_foreground")
    def test_arena_failure_stays_visible_after_material_sweep(self, foreground, worker):
        w = self.window
        worker.return_value.stopping = False
        tasks = ["fleet_contribution", "arena_sweep", "material_sweep"]
        w.set_selection(tasks)
        w.start("run")
        reason = "未识别到记忆战场入口，未执行减负。"
        w.update_screenshot([
            {"事件": "本轮计划", "模式": "run", "任务": tasks, "委托上限": 1},
            {"事件": "任务结果", "任务键": tasks[0], "结果": "已跳过", "原因": "本周舰团贡献最高档已领取。"},
            {"事件": "任务结果", "任务键": tasks[1], "步骤": "记忆战场减负", "结果": "失败", "原因": reason},
            {"事件": "执行项目", "任务键": tasks[2], "步骤": "材料远征减负"},
        ])
        self.assertIn(reason, w.result_detail.toPlainText())
        w.update_screenshot([
            {"事件": "任务结果", "任务键": tasks[2], "步骤": "材料远征减负", "结果": "已完成"},
            {"事件": "完成", "步骤": "返回舰桥"},
        ])
        w.finish(0)
        self.assertEqual(w.status.text(), "任务失败")
        self.assertFalse(w.result_detail.isHidden())
        self.assertIn("记忆战场减负", w.result_detail.toPlainText())
        self.assertIn(reason, w.result_detail.toPlainText())
        self.assertNotIn("舰团", w.result_detail.toPlainText())
        self.assertEqual(w.overlay.action, "失败 · 记忆战场减负")
        self.assertEqual(w.overlay.phase, reason)
        self.assertEqual(w.overlay.tone, "warning_text")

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

    def test_selection_cost_order_and_keyboard_safety(self):
        from bh3.storage.task_presets import TaskSelection
        w = self.window
        w.resize(940, 660)
        w.show()
        w.saved_presets = {"自定义": TaskSelection(("commissions", "shop_reward"), 7)}
        w.refresh_presets()
        self.assertEqual(w.plan_summary.text(), "已选 15 项 · 5 项涉及消耗")
        self.assertEqual(w.order["shop_reward"].text(), "04")
        self.assertIn("自动运行会确认消耗", w.plan_note.text())
        self.assertNotIn("F9", w.plan_note.text())
        for button in (w.run_button, w.resume_button):
            self.assertFalse(button.autoDefault())
            self.assertFalse(button.isDefault())
        w.clear.click()
        self.assertFalse(w.run_button.isEnabled())
        self.assertEqual(w.order["shop_reward"].text(), "")
        w.use_preset(w.preset_box.findText("只领奖"))
        self.assertEqual(w.plan_summary.text(), "已选 9 项 · 无消耗项")
        self.assertNotIn("确认消耗", w.plan_note.text())
        self.assertEqual(w.order["shop_reward"].text(), "03")
        w.use_preset(w.preset_box.findText("自定义"))
        self.assertEqual(w.order["shop_reward"].text(), "01")
        self.assertIn("委托上限 7 次", w.plan_note.text())
        w.commissions.setValue(3)
        self.assertIn("委托上限 3 次", w.plan_note.text())
        w.set_selection(["arena_sweep"])
        self.assertEqual(w.plan_summary.text(), "已选 1 项 · 1 项涉及消耗")
        self.assertNotIn("委托", w.plan_note.text())
        for n in range(615):
            w.append_log(str(n))
        self.assertEqual(w.logs.blockCount(), 600)
        self.assertTrue(w.logs.toPlainText().startswith("15\n"))

    @patch("bh3.desktop.qt_run.Worker")
    @patch("bh3.desktop.qt_run.allow_foreground")
    def test_incomplete_history_and_abnormal_exit(self, foreground, worker):
        from bh3.desktop.qt_gui import DailyWindow
        from bh3.storage.debug_trace import DebugTrace
        trace = DebugTrace(self.root)
        trace.record("本轮计划", "本轮任务", 模式="run", 任务=["commissions", "home_gold"], 委托上限=1)
        trace.record("准备确认资源", "自动确认回收", 任务键="commissions")
        w = DailyWindow(self.root, self.root / "settings.json", no_history=False)
        self.addCleanup(w.close)
        self.assertIn("待核对 1 项", w.history_text.text())
        self.assertIn("记录不完整", w.result_detail.toPlainText())
        self.assertIn("舰团委托回收", w.result_detail.toPlainText())
        self.assertFalse(w.resume_button.isEnabled())
        worker.return_value.stopping = False
        w.save_history_check.setChecked(False)
        w.start("run")
        w.update_screenshot([dict(事件="本轮计划", 模式="run", 任务=w.selected(), 委托上限=1),
                             dict(事件="准备确认资源", 任务键="commissions")])
        self.assertNotIn("记录不完整", w.result_detail.toPlainText())
        self.assertNotIn("待核对 1 项", w.history_text.text())
        w.finish(1)
        self.assertIn("待核对 1 项", w.history_text.text())
        self.assertIn("记录不完整", w.result_detail.toPlainText())
        self.assertFalse(w.resume_button.isEnabled())

    @patch("bh3.desktop.qt_run.Worker")
    @patch("bh3.desktop.qt_run.allow_foreground")
    def test_source_content_is_checked_before_resuming(self, foreground, worker):
        from bh3.storage.debug_trace import DebugTrace
        from bh3.storage.run_history import latest_progress
        trace = DebugTrace(self.root)
        trace.record("本轮计划", "", 模式="run", 任务=["commissions", "home_gold"], 委托上限=3)
        trace.record("中止", "")
        w = self.window
        w.run_result = latest_progress(self.root)
        w.refresh_run_result()
        w.set_selection([])
        self.assertIn("自动", w.resume_note.text())
        self.assertIn("1 项涉及消耗", w.resume_note.text())
        self.assertIn("委托上限 3 次", w.resume_note.text())
        trace.log.write_text("{bad}\n" + trace.log.read_text(encoding="utf-8"), encoding="utf-8")
        w.resume_run()
        worker.assert_not_called()
        self.assertFalse(w.resume_button.isEnabled())
        self.assertIn("损坏", w.result_detail.toPlainText())

    @patch("bh3.desktop.qt_run.Worker")
    @patch("bh3.desktop.qt_run.allow_foreground")
    def test_pause_shortcuts_and_stop_are_contextual(self, foreground, worker):
        w = self.window
        worker.return_value.stopping = False
        worker.return_value.stop.side_effect = lambda: setattr(worker.return_value, "stopping", True)
        w.start("debug")
        for event, show in (("等待单步", False), ("等待资源确认", True), ("指向目标", True),
                            ("运行暂停", False), ("恢复运行", True), ("准备确认资源", False)):
            w.update_screenshot([dict(事件=event, 步骤="当前操作", 等待确认=event == "恢复运行")])
            self.assertEqual("F9" in w.plan_note.text(), show, event)
            if event == "运行暂停":
                self.assertIn("切回", w.stage.text())
        w.stop()
        w.stop()
        w.update_screenshot([dict(事件="等待资源确认", 步骤="旧消息")])
        self.assertEqual(w.status.text(), "正在停止")
        self.assertFalse(w.stop_button.isEnabled())
        self.assertNotIn("F9", w.plan_note.text())
        worker.return_value.stop.assert_called_once()
        w.finish(1)

    @patch("bh3.desktop.qt_run.Worker")
    @patch("bh3.desktop.qt_run.allow_foreground")
    def test_bad_event_does_not_lose_finished(self, foreground, worker):
        w = self.window
        fake = worker.return_value
        fake.stopping = False
        fake.messages = SimpleQueue()
        for entry in ([], dict(事件="界面匹配", 截图数据="A"), dict(事件="等待单步", 截图="不存在")):
            w.start("run")
            fake.messages.put(("trace", entry))
            fake.messages.put(("finished", 1))
            w.poll()
            self.assertIsNone(w.worker)
            self.assertTrue(w.run_button.isEnabled())

    @patch("bh3.desktop.qt_run.Worker")
    @patch("bh3.desktop.qt_run.allow_foreground")
    def test_replay_hides_old_selection_and_preserves_warning(self, foreground, worker):
        w = self.window
        worker.return_value.stopping = False
        w.run_result.consume([dict(事件="本轮计划", 任务=["commissions"], 模式="run", 委托上限=2),
                              dict(事件="准备确认资源", 任务键="commissions")])
        w.refresh_run_result()
        worker.return_value.messages = SimpleQueue()
        w.start("replay", replay=self.root)
        self.assertTrue(w.history_text.isHidden())
        self.assertTrue(w.result_detail.isHidden())
        self.assertNotIn("已选", w.plan_summary.text())
        w.finish(0)
        self.assertIn("上轮", w.history_text.text())
        self.assertFalse(w.result_detail.isHidden())
        self.assertIn("舰团委托回收", w.result_detail.toPlainText())

    @patch("bh3.desktop.qt_run.Worker")
    @patch("bh3.desktop.qt_run.allow_foreground")
    def test_long_reason_and_abnormal_exit_do_not_hide_stop(self, foreground, worker):
        w = self.window
        w.resize(940, 660)
        w.show()
        worker.return_value.stopping = False
        worker.return_value.messages = SimpleQueue()
        for theme in ("light", "dark"):
            w.toggle_theme()
            self.assertEqual(w.theme, theme)
            w.start("run")
            w.update_screenshot([dict(事件="本轮计划", 模式="run", 任务=w.selected(), 委托上限=1),
                                 dict(事件="任务结果", 任务键="commissions", 结果="待核对", 原因="异常" * 500)])
            self.app.processEvents()
            self.assertTrue(w.stop_button.isVisible() and w.stop_button.isEnabled())
            self.assertEqual((w.width(), w.height()), (940, 660))
            self.assertGreater(w.result_detail.verticalScrollBar().maximum(), 0)
            w.finish(1)
            self.assertEqual(w.status.text(), "有待核对")
            self.assertIn("舰团委托回收", w.stage.text())
            self.assertFalse(w.resume_button.isEnabled())

    def test_focus_only_changes_button_edge_after_menu_click_or_tab(self):
        from PySide6.QtCore import Qt, QTimer
        from PySide6.QtTest import QTest
        from bh3.desktop.qt_theme import apply_theme

        w = self.window
        w.show()
        w.activateWindow()
        for theme in ("light", "dark"):
            apply_theme(self.app, theme)
            self.app.processEvents()
            for control in (w.history_menu, w.run_button, w.debug_button):
                with self.subTest(theme=theme, control=control.text()):
                    w.clear.setFocus()
                    before = control.grab().toImage()
                    if control is w.history_menu:
                        QTimer.singleShot(30, control.menu().close)
                        QTest.mouseClick(control, Qt.MouseButton.LeftButton)
                        w.activateWindow()
                    else:
                        control.setFocus(Qt.FocusReason.TabFocusReason)
                    self.app.processEvents()
                    self.assertTrue(control.hasFocus())
                    focused = control.grab().toImage()
                    self.assertNotEqual(before, focused)
                    # 跳过外侧圆角，文字与下拉箭头所在区域不应多出矩形。
                    margin = round(4 * focused.devicePixelRatio())
                    inner = focused.rect().adjusted(margin, margin, -margin, -margin)
                    self.assertEqual(before.copy(inner), focused.copy(inner))

    def test_long_paths_overlay_and_keyboard(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from bh3.desktop.game_path_dialog import GamePathDialog

        w = self.window
        w.resize(940, 660)
        w.show()
        self.assertTrue(w.overlay.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus)
        self.assertTrue(w.overlay.windowFlags() & Qt.WindowType.WindowTransparentForInput)
        with patch("bh3.desktop.game_path_dialog.GamePathDialog.search"):
            dialog = GamePathDialog(w.settings_file, w)
            dialog.show()
            dialog.path.setText("C:/" + "folder/" * 90 + "BH3.exe")
            self.app.processEvents()
            self.assertEqual(dialog.width(), 650)
            self.assertTrue(dialog.save_button.isEnabled())
            dialog.reject()
        w.activateWindow()
        w.run_button.setFocus()
        self.app.processEvents()
        with patch("bh3.desktop.qt_run.Worker") as worker, patch("bh3.desktop.qt_run.allow_foreground"):
            QTest.keyClick(w.run_button, Qt.Key.Key_Return)
            worker.assert_not_called()
        QTest.keyClick(w.run_button, Qt.Key.Key_Tab)
        self.assertIs(w.focusWidget(), w.history_menu)

    @patch("bh3.desktop.qt_run.Worker")
    @patch("bh3.desktop.qt_run.allow_foreground")
    def test_stop_before_binding_has_no_resume_source(self, foreground, worker):
        w = self.window
        worker.return_value.stopping = False
        w.set_selection(["commissions"])
        w.start("run")
        w.update_screenshot([dict(事件="开始", 步骤="连接崩坏3"),
                             dict(事件="本轮计划", 模式="run", 任务=w.selected(), 委托上限=1),
                             dict(事件="中止", 原因="未找到游戏窗口")])
        w.finish(1)
        self.assertFalse(w.resume_button.isEnabled())
        self.assertIn("可续跑 0 项", w.history_text.text())
        self.assertIn("重新运行", w.result_detail.toPlainText())
        w.resume_run()
        worker.assert_called_once()

    @patch("bh3.desktop.qt_run.Worker")
    @patch("bh3.desktop.qt_run.allow_foreground")
    def test_cancel_wait_removes_f9_before_next_capture(self, foreground, worker):
        w = self.window
        worker.return_value.stopping = False
        w.start("debug")
        w.update_screenshot([dict(事件="等待资源确认", 步骤="提交当前委托")])
        self.assertIn("F9", w.plan_note.text())
        w.update_screenshot([dict(事件="等待界面", 步骤="取消 提交当前委托")])
        self.assertNotIn("F9", w.plan_note.text())
        self.assertNotEqual(w.status.text(), "等待确认")
        w.finish(1)

    @patch("bh3.desktop.qt_run.Worker")
    @patch("bh3.desktop.qt_run.allow_foreground")
    def test_live_resume_uses_current_marker_and_fresh_plan(self, foreground, worker):
        from bh3.storage.run_history import marker_token, select_run
        w = self.window
        worker.return_value.stopping = False
        w.set_selection(["commissions", "home_gold"])
        w.start("run")
        select_run(self.root, None, live=True)
        token = marker_token(self.root)
        w.update_screenshot([dict(事件="开始"), dict(事件="本轮计划", 模式="run", 任务=w.selected(), 委托上限=6),
                             dict(事件="游戏窗口", 续跑标识=token),
                             dict(事件="准备确认资源", 任务键="commissions"),
                             dict(事件="中止", 原因="用户停止")])
        w.finish(1)
        w.set_selection([])
        self.assertTrue(w.resume_button.isEnabled())
        self.assertIn("无消耗项", w.resume_note.text())
        w.resume_run()
        self.assertEqual(worker.call_args.kwargs["resume_source"], token)
        self.assertEqual(worker.call_args.args, ("run", ["home_gold"], 6))
        self.assertIn("无消耗项", w.plan_summary.text())
        self.assertEqual(w.order["home_gold"].text(), "01")
        w.finish(1)

    def test_record_menu_and_group_order(self):
        from bh3.desktop.qt_layout import GROUPS
        w = self.window
        actions = [a for a in w.history_menu.menu().actions() if not a.isSeparator()]
        self.assertEqual(actions, [w.replay_button, w.records, w.cleanup_button])
        for _, keys in GROUPS:
            positions = [int(w.order[key].text()) for key in keys]
            self.assertEqual(positions, sorted(positions))
