"""临时日志、模拟输入及跨进程互斥测试。"""

import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import main
from bh3.automation.daily import Daily
from bh3.automation.interaction import Interaction
from bh3.automation.steps import STEP_BY_KEY
from bh3.storage.debug_trace import DebugTrace, create_record_directory
from bh3.storage.run_history import SOURCE, latest_progress, select_run
from bh3.windows.game_lock import GameBusy, exclusive_game
from bh3.windows.win32 import GameWindow


class SafetyTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.game = Mock(pid=os.getpid())
        self.args = SimpleNamespace(debug=False, run=True, no_history=True, live_events=False,
                                    output=self.root, launch_game=True, game_settings=None, wait=0)

    @patch("bh3.automation.interaction.time")
    @patch("bh3.automation.interaction.uniform")
    def test_post_click_delay_and_log(self, uniform, clock):
        def advance(seconds):
            clock.monotonic.return_value += seconds

        clock.sleep.side_effect = advance
        for debug, delay in ((False, 1.0), (True, 2.0)):
            with self.subTest(debug=debug):
                clock.monotonic.return_value = 0.0
                uniform.reset_mock()
                uniform.return_value = delay
                args = SimpleNamespace(steps=["early_tasks"], debug=debug)
                action = Interaction(None, self.game, self.root, args, Mock())
                action.wait = Mock(return_value=(0, b"frame"))
                action.wait_key = Mock()
                action.check_stop = Mock()
                action.tap("舰桥 任务", (34, 63), lambda _: True)
                uniform.assert_called_once_with(1, 2)
                self.assertAlmostEqual(clock.monotonic.return_value, delay)
                action.trace.record.assert_called_with("已点击", "舰桥 任务", point=(34, 63),
                                                       点击后等待毫秒=round(delay * 1000))

    @patch("bh3.storage.debug_trace.datetime")
    def test_record_names_with_ascii_only_time_format(self, clock):
        def format_time(pattern):
            pattern.encode("ascii")
            return "20261213-132457"

        clock.now.return_value.strftime.side_effect = format_time
        for kind in ("运行", "调试", "预演"):
            folder = create_record_directory(self.root, kind)
            self.assertTrue(folder.is_dir())
            self.assertTrue(folder.name.startswith(f"{kind}-20261213-132457-"))

    def saved_run(self):
        trace = DebugTrace(self.root)
        trace.record("本轮计划", "", 模式="debug", 任务=["commissions"], 委托上限=2)
        trace.record("中止", "")
        return trace.directory

    def test_close_only_after_full_automatic_run(self):
        def completed(**options):
            args = SimpleNamespace(run=True, debug=False, resume=False, steps=list(STEP_BY_KEY))
            vars(args).update(options)
            daily = Daily(Mock(), Mock(), self.root, args)
            daily.check_stop = Mock()
            daily.log = Mock()
            daily.stage = "返回舰桥"
            daily.results = dict.fromkeys(STEP_BY_KEY, "已完成")
            return daily

        for already, month in ((False, "已完成"), (False, "已跳过"), (True, "已跳过")):
            daily = completed()
            daily.results["month"] = month
            if already:
                daily.wait = Mock(return_value=(1, None))
                daily.claim_sign()
            daily.close_after_full_run()
            daily.window.close_game.assert_called_once_with()

        for key, flag in (("shop_reward", "shop_claimed"), ("fleet_contribution", "fleet_claimed")):
            for claimed in (False, True):
                daily = completed()
                daily.results[key] = "已跳过"
                setattr(daily, flag, claimed)
                daily.close_after_full_run()
                self.assertEqual(daily.window.close_game.called, claimed)

        for options in (dict(resume=True), dict(run=False, debug=True), dict(run=False),
                        dict(steps=["sign"]), dict(steps=list(STEP_BY_KEY)[:-1])):
            daily = completed(**options)
            daily.close_after_full_run()
            daily.window.close_game.assert_not_called()
        for key, result in (("sign", "已跳过"), ("month", "待核对"), ("work_dispatch", "中止"),
                            ("commissions", "部分完成"), ("home_gold", "已跳过"), ("daily_rewards", None)):
            daily = completed()
            daily.results[key] = result
            daily.close_after_full_run()
            daily.window.close_game.assert_not_called()
        daily = completed()
        daily.v.page.return_value = False
        daily.close_after_full_run()
        daily.window.close_game.assert_not_called()
        daily.v.page.return_value = True
        daily.check_stop.side_effect = RuntimeError("已停止")
        daily.close_after_full_run()
        daily.window.close_game.assert_not_called()

    @patch("bh3.windows.win32.post_message", return_value=True)
    @patch("bh3.windows.win32.running_games")
    def test_close_targets_bound_game_only(self, games, post):
        game = GameWindow.__new__(GameWindow)
        game.handle, game.pid = 123, 456
        games.return_value = [Mock(pid=789)]
        with self.assertRaises(RuntimeError):
            game.close_game()
        games.return_value = [Mock(pid=456)]
        with patch("bh3.windows.win32.window_pid", return_value=789):
            with self.assertRaises(RuntimeError):
                game.close_game()
        post.assert_not_called()
        with patch.object(game, "checked_bounds"), patch("bh3.windows.win32.window_pid", return_value=0):
            self.assertTrue(game.close_game())
        post.assert_called_once_with(123, 0x0010, 0, 0)

    def test_history_toggle_and_new_saved_plan(self):
        old = self.saved_run()
        self.assertEqual(latest_progress(self.root).remaining, ("commissions",))
        with patch("main.Daily") as daily, patch("main.pressed", return_value=False), \
                patch("bh3.runtime.game_launch.launch_or_attach", return_value=self.game):
            main.interact(self.args, None)
            daily.return_value.run.assert_called_once()
        self.assertFalse(latest_progress(self.root).remaining)
        self.assertEqual(set(self.root.iterdir()), {old, self.root / SOURCE})
        self.assertEqual((self.root / SOURCE).read_bytes(), b"")
        new = self.saved_run()
        select_run(self.root, new)
        restored = latest_progress(self.root)
        self.assertEqual(restored.source, new)
        self.assertEqual((restored.mode, restored.selection.commissions), ("debug", 2))
        self.assertEqual(restored.remaining, ("commissions",))

    @patch("bh3.windows.win32.cursor_position", return_value=(1, 2))
    @patch("bh3.automation.interaction.pressed", return_value=False)
    def test_stop_before_down_and_release_after_down(self, pressed, position):
        for hold in (0, 0.001):
            for when in ("move", "bounds", "down", "normal"):
                with self.subTest(hold=hold, when=when):
                    flag = self.root / f"{hold}-{when}"
                    window = Mock()
                    window.checked_bounds.return_value = 1
                    window.move_pointer.return_value = (1, (1, 2))
                    window.bounds.return_value = 1
                    if when == "move":
                        window.move_pointer.side_effect = lambda point: flag.touch() or (1, point)
                    elif when == "bounds":
                        window.bounds.side_effect = lambda: flag.touch() or 1
                    elif when == "down":
                        window.send_mouse.side_effect = lambda *keys: flag.touch()
                    args = SimpleNamespace(steps=["commissions"], cancel_file=flag)
                    action = Interaction(None, window, None, args)

                    def click():
                        GameWindow.click(window, (1, 2), hold=hold, check_stop=action.check_stop)

                    if when in ("move", "bounds") or (hold and when == "down"):
                        with self.assertRaisesRegex(RuntimeError, "停止"):
                            click()
                    else:
                        click()
                    flags = [v for call in window.send_mouse.call_args_list for v in call.args]
                    self.assertEqual(flags, [] if when in ("move", "bounds") else [2, 4])

    def test_competing_process_and_release(self):
        pid = self.game.pid
        script = ("from bh3.windows.game_lock import exclusive_game, GameBusy\n"
                  "import os\ntry:\n"
                  f"    with exclusive_game({pid}): os._exit(0)\n"
                  "except GameBusy: raise SystemExit(2)")

        def competitor():
            return subprocess.run([sys.executable, "-B", "-c", script], cwd=main.HERE, timeout=10).returncode

        with exclusive_game(pid):
            self.assertEqual(competitor(), 2)
            with exclusive_game(pid + 1):
                pass
        self.assertEqual(competitor(), 0)
        with self.assertRaisesRegex(RuntimeError, "停止"):
            with exclusive_game(pid):
                raise RuntimeError("停止")
        with exclusive_game(pid):
            pass

    @patch("main.Daily")
    def test_run_and_debug_both_reject_busy_game(self, daily):
        with exclusive_game(self.game.pid), patch("main.GameWindow", return_value=self.game), \
                patch("bh3.runtime.game_launch.launch_or_attach", return_value=self.game):
            for debug in (True, False):
                self.args.debug = self.args.launch_game = debug
                self.args.run = not debug
                with self.assertRaises(GameBusy):
                    main.interact(self.args, None)
        daily.return_value.run.assert_not_called()
        self.game.require_input_access.assert_not_called()

    def test_resume_revalidates_source_inside_game_lock(self):
        from bh3.runtime.worker import worker_arguments

        old = self.saved_run()
        new = self.saved_run()
        select_run(self.root, old)
        argv = worker_arguments("debug", ["commissions"], 2, self.root / "stop", output=self.root,
                                game_settings=self.root / "settings", resume=True, no_history=True,
                                resume_source=old.name)
        with patch.object(sys, "argv", ["main.py", *argv[argv.index("--debug"):]]):
            args = main.arguments()
        self.game.require_input_access.side_effect = lambda: select_run(self.root, new)
        with patch("main.Daily") as daily, patch("main.pressed", return_value=False), \
                patch("bh3.runtime.game_launch.launch_or_attach", return_value=self.game):
            with self.assertRaisesRegex(GameBusy, "续跑"):
                main.interact(args, None)
            daily.return_value.run.assert_not_called()
            self.assertEqual(latest_progress(self.root).source, new)
            self.game.require_input_access.side_effect = None
            select_run(self.root, old)
            main.interact(args, None)
            daily.return_value.run.assert_called_once()

    @patch("main.pressed", return_value=False)
    @patch("main.Daily")
    def test_unsaved_resume_is_invalid_after_another_unsaved_run(self, daily, pressed):
        from bh3.storage.run_history import marker_token

        self.args.live_events = True
        self.args.steps, self.args.commissions, self.args.resume = ["commissions"], 2, False
        daily.return_value.stage = "返回舰桥"
        with patch("bh3.runtime.game_launch.launch_or_attach", return_value=self.game), \
                patch("main.LiveTrace") as live:
            main.interact(self.args, None)
            previous = marker_token(self.root)
            self.assertTrue(previous)
            self.assertEqual(list(self.root.iterdir()), [self.root / SOURCE])
            self.assertEqual((self.root / SOURCE).read_bytes(), b"")
            connected = next(c for c in live.return_value.record.call_args_list if c.args[0] == "游戏窗口")
            self.assertEqual(connected.kwargs["续跑标识"], previous)
            main.interact(self.args, None)
            current = marker_token(self.root)
            self.assertNotEqual(previous, current)
            self.args.resume, self.args.resume_source = True, previous
            daily.return_value.run.reset_mock()
            daily.return_value.record_frame.return_value = None
            with self.assertRaisesRegex(GameBusy, "续跑"):
                main.interact(self.args, None)
            daily.return_value.run.assert_not_called()
            self.args.resume_source = current
            main.interact(self.args, None)
            daily.return_value.run.assert_called_once()
