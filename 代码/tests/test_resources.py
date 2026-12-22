"""数字样本和模拟任务。只使用小块字形，不加载用户运行记录。"""

from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from bh3.automation.daily import Daily
from bh3.automation.resources import commissions_left
from bh3.windows.win32 import HEIGHT, WIDTH, WindowNotReady


def draw(frame, x, y, masks, height):
    for dx, mask in enumerate(masks):
        for row in range(height):
            if mask & (1 << row):
                index = ((y + row) * WIDTH + x + dx) * 3
                frame[index:index + 3] = bytes((255, 255, 255))


class ResourceTests(unittest.TestCase):
    def setUp(self):
        self.frame = bytearray(WIDTH * HEIGHT * 3)
        args = SimpleNamespace(steps=["work_dispatch", "material_sweep", "commissions"], commissions=2)
        self.daily = Daily(Mock(), None, None, args, Mock())
        self.daily.tap = Mock()
        self.daily.log = Mock()
        self.daily.dismiss_reward = Mock()

    def test_commission_digits(self):
        self.assertIsNone(commissions_left(self.frame))
        for n, glyph in [(0, [2016, 8188, 8190, 14342, 14342, 8190, 8188, 2016]),
                         (1, [24, 28, 8190, 8190, 8190]),
                         (7, [4102, 16142, 8174, 2046, 126, 14]),
                         (8, [1816, 8190, 8190, 14566, 14566, 16382, 8190, 3864])]:
            image = self.frame.copy()
            draw(image, 621, 348, glyph + [0, 7680, 8160, 4094, 255, 15, 0,
                                        1816, 8190, 16382, 14566, 14566, 8190, 8190, 1816], 14)
            self.assertEqual(commissions_left(image), n)

    def test_unknown_home_icon_skips_only_on_home(self):
        d = self.daily
        d.v.has.return_value = False
        d.v.page.side_effect = lambda frame, page: page == "home" and frame is self.frame

        def wait(label, *conditions, **kwargs):
            self.assertGreater(kwargs["stable_for"], 0)
            self.assertFalse(any(check(None) for check in conditions))
            return next(i for i, check in enumerate(conditions) if check(self.frame)), self.frame

        d.wait = wait
        d.home_gold()
        self.assertEqual(d.trace.record.call_args.kwargs["结果"], "已跳过")
        self.assertIn("未识别", d.trace.record.call_args.kwargs["原因"])
        for y in range(62, 89):
            offset = (y * WIDTH + 178) * 3
            self.frame[offset:offset + 75] = bytes((35, 48, 176)) * 25
        d.home_gold()
        self.assertEqual(d.trace.record.call_args.kwargs["结果"], "已跳过")
        d.tap.assert_not_called()

    def test_resume_cancels_old_dialog_before_rechecking(self):
        d = self.daily
        d.args.resume = True
        d.v.page.side_effect = lambda image, page: page == image
        d.v.has.return_value = True
        def wait(label, *checks, **kwargs):
            if label == "舰桥":
                return 0, "bridge"
            return next(i for i, check in enumerate(checks) if check("work_dispatch")), "work_dispatch"
        d.wait = wait
        self.assertTrue(d.start())
        self.assertEqual(d.tap.call_args_list[0].args[0], "续跑前取消旧打工确认")
        self.assertIn("work_dispatch", d.selected)
        self.assertFalse(d.resource_attempted)

    def test_sweep_requires_reward(self):
        d = self.daily
        d.wait = Mock(return_value=(0, self.frame))
        d.confirm_sweep = Mock(return_value=True)
        d.dismiss_reward.side_effect = RuntimeError("未找到奖励")
        with self.assertRaisesRegex(RuntimeError, "未找到奖励"):
            d.materials_screen()
        d.dismiss_reward.assert_called_once_with("reward_medium", "减负奖励确定")
        d.trace.record.assert_not_called()

    @patch("bh3.automation.fleet.yellow", return_value=True)
    @patch("bh3.automation.fleet.commissions_left", side_effect=lambda frame: frame)
    def test_commission_needs_exact_decrement(self, read, yellow):
        d = self.daily
        d.confirm_commission = Mock(return_value=True)

        def wait(label, check, **kwargs):
            if label == "委托剩余次数更新":
                for invalid in (8, 6, None):
                    self.assertFalse(check(invalid))
                self.assertTrue(check(7))
                return 0, 7
            return 0, 8

        d.wait = wait
        with self.assertRaisesRegex(RuntimeError, "上次结果不一致"):
            d.commissions()
        d.confirm_commission.assert_called_once()
        d.wait = Mock(return_value=(0, 0))
        d.commissions()
        d.confirm_commission.assert_called_once()

    @patch("bh3.automation.missions.exhausted_cards", side_effect=lambda frame: frame)
    def test_sweep_requires_new_exhausted_card_after_reward(self, read):
        d = self.daily
        d.confirm_sweep = Mock(return_value=True)
        d.v.page.side_effect = lambda frame, page: frame is not None

        def wait(label, check, *other, **kwargs):
            if label == "材料活动":
                return 0, 1
            d.dismiss_reward.assert_called_once_with("reward_medium", "减负奖励确定")
            self.assertEqual(kwargs["stable_for"], 0.45)
            for invalid in (None, 0, 1):
                self.assertFalse(check(invalid))
            self.assertTrue(check(2))
            return 0, 2

        d.wait = wait
        d.materials_screen()
        self.assertEqual(d.trace.record.call_args.kwargs["结果"], "已完成")
        d.confirm_sweep.return_value = False
        d.materials_screen()
        self.assertEqual(d.trace.record.call_args.kwargs["结果"], "已跳过")
        d.dismiss_reward.assert_called_once()

    def test_exhausted_card_positions(self):
        from bh3.automation.vision import EXHAUSTED_LABEL, exhausted_cards

        self.assertEqual(exhausted_cards(self.frame), 0)
        for count, x in enumerate((100, 436, 604), 1):
            for y, row in enumerate(EXHAUSTED_LABEL, 264):
                for i in range(64):
                    if not row & (1 << i):
                        offset = (y * WIDTH + x + i) * 3
                        self.frame[offset:offset + 3] = bytes((240, 240, 240))
            self.assertEqual(exhausted_cards(self.frame), count)

    def test_wait_stability_after_flicker_pause_and_timeout(self):
        d = self.daily
        with patch("bh3.automation.interaction.time") as clock:
            now = 0

            def advance(delay):
                nonlocal now
                now += delay

            clock.monotonic.side_effect = lambda: now
            clock.sleep.side_effect = advance
            d.read = Mock(side_effect=[76, 76, 77, 76, 76, WindowNotReady("暂停"), 76, 76, 76, 76])

            def pause(error):
                advance(5)
                d.paused_seconds += 5

            d.wait_for_game_window = pause
            d.wait("连续匹配", lambda value: value == 76, timeout=2, stable_for=0.45)
            self.assertEqual(d.read.call_count, 10)
            d.read = Mock(return_value=False)
            with self.assertRaisesRegex(RuntimeError, "超时"):
                d.wait("未匹配", bool, timeout=0.5)
            self.assertEqual(d.read.call_count, 3)
