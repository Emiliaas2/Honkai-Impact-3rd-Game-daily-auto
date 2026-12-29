"""用实机遮罩图检查舰团贡献的领取、跳过和周记录隔离。"""

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from bh3.automation.daily import Daily
from bh3.automation.interaction import WaitTimeout
from bh3.automation.preview import preview_action
from bh3.automation.replay import replay_run
from bh3.automation.targets import BACK, BRIDGE, CONFIRM, MAIN
from bh3.automation.vision import Vision
from bh3.paths import DEFAULT_FRAMES
from bh3.storage.debug_trace import DebugTrace
from bh3.storage.weekly_reward import claimed, mark_claimed
from bh3.windows.win32 import Images


class FleetWeeklyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        images = Images()
        images.__enter__()
        cls.addClassCleanup(images.__exit__, None, None, None)
        cls.v = Vision(DEFAULT_FRAMES)

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "舰团贡献奖励.json"
        self.week = "2026-12-28"
        self.clicks = []

    def run_fleet(self, *frames, extra=(), trace=None):
        args = SimpleNamespace(steps=[*extra, "fleet_contribution"], commissions=1)
        seq = iter(frames)
        window = Mock()
        window.capture.return_value = self.v.read(next(seq))
        self.clicks.clear()

        def click(point, **kwargs):
            self.clicks.append(point)
            window.capture.return_value = self.v.read(next(seq))

        window.click.side_effect = click
        daily = Daily(self.v, window, self.root, args, trace)
        daily.fleet_record = self.path
        daily.log = Mock()
        with patch("bh3.automation.interaction.time") as clock, \
                patch("bh3.automation.interaction.pressed", return_value=False), \
                patch("bh3.automation.fleet.reward_week", return_value=self.week):
            clock.monotonic.return_value = 0.0

            def advance(seconds):
                clock.monotonic.return_value += seconds

            clock.sleep.side_effect = advance
            daily.run()
        return daily.results

    def test_top_crystals_then_skip_until_next_week(self):
        result = self.run_fleet(14, 27, "28a", 29, 31, 14)
        self.assertEqual(self.clicks, [BRIDGE["舰团"], (499, 353), (39, 107), CONFIRM, MAIN])
        self.assertEqual(result["fleet_contribution"], "已完成")
        self.assertTrue(claimed(self.week, self.path))
        self.assertEqual(self.run_fleet(14)["fleet_contribution"], "已跳过")
        self.assertEqual(self.clicks, [])
        self.week = "2027-01-04"
        self.run_fleet(14, 27, "28a", 31, 14)
        self.assertEqual(self.clicks, [BRIDGE["舰团"], (499, 353), (39, 107), MAIN])
        self.assertTrue(claimed(self.week, self.path))

    def test_existing_green_check_only_on_top_completes_week(self):
        self.run_fleet(14, 27, 30, 14)
        self.assertFalse(self.path.exists())
        self.run_fleet(14, 27, 31, 14)
        self.assertEqual(self.clicks, [BRIDGE["舰团"], (499, 353), MAIN])
        self.assertTrue(claimed(self.week, self.path))

    def test_unconfirmed_claim_does_not_skip_future_checks(self):
        with self.assertRaises(WaitTimeout):
            self.run_fleet(14, 27, "28a", 29, "28a")
        self.assertEqual(self.clicks.count((39, 107)), 1)
        self.assertFalse(self.path.exists())

    def test_pool_and_commissions_are_independent(self):
        mark_claimed(self.week, self.path)
        result = self.run_fleet(14, 15, 23, 26, 27, 14, extra=("fleet_pool",))
        self.assertEqual(self.clicks, [BRIDGE["舰团"], (266, 353), (636, 123), BACK, MAIN])
        self.assertEqual(result, {"fleet_pool": "已完成", "fleet_contribution": "已跳过"})
        with patch.object(Daily, "commissions", autospec=True) as submit:
            self.run_fleet(14, 15, 23, 14, extra=("commissions",))
            submit.assert_called_once()
            self.assertEqual(self.clicks, [BRIDGE["舰团"], (266, 353), MAIN])

    def test_preview_and_replay_do_not_change_local_records(self):
        keys = ["fleet_contribution"]
        mark_claimed(self.week, self.path)
        trace = DebugTrace(self.root, kind="运行")
        trace.record("本轮计划", "本轮任务", 模式="run", 任务=keys, 委托上限=1)
        self.run_fleet(14, trace=trace)
        trace.record("完成", "返回舰桥")
        with patch("bh3.automation.fleet.claimed", side_effect=AssertionError("读取了周记录")), \
                patch("bh3.automation.fleet.mark_claimed", side_effect=AssertionError("写入了周记录")), \
                redirect_stdout(StringIO()):
            self.assertEqual(replay_run(self.v, trace.directory), 0)
            for n, point in ((14, None), (27, MAIN), ("28a", MAIN), (31, MAIN)):
                self.assertEqual(preview_action(self.v, self.v.read(n), keys, fleet_claimed=True).point, point)
            self.assertEqual(preview_action(self.v, self.v.read(31), keys).point, MAIN)
            self.assertEqual(preview_action(self.v, self.v.read("28a"), keys).point, (39, 107))
