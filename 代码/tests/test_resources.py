"""数字样本和模拟任务。只使用小块字形，不加载用户运行记录。"""

from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from bh3.automation.daily import Daily
from bh3.automation.resources import commissions_left, food_balance, sweep_cost, work_projection
from bh3.windows.win32 import HEIGHT, WIDTH, WindowNotReady


def draw(frame, x, y, masks, height, *, red=False, italic=False):
    for dx, mask in enumerate(masks):
        for row in range(height):
            if mask & (1 << row):
                shift = round((height // 2 - row) / 4) if italic else 0
                index = ((y + row) * WIDTH + x + dx + shift) * 3
                frame[index:index + 3] = bytes((0, 70, 240) if red else (255, 255, 255))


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

    def test_work_digits(self):
        draw(self.frame, 301, 9, [384, 960, 892, 799, 4047, 4095, 1910, 0, 256, 960, 1020, 831,
                                  1935, 4095, 2046, 512, 0, 1996, 4095, 3703, 3187, 4094, 2046, 532,
                                  0, 0, 0, 0, 2048, 1920, 104, 60], 12, italic=True)
        self.assertEqual(food_balance(self.frame), 448)
        draw(self.frame, 123, 72, [256, 496, 446, 414, 2046, 2046, 256, 384, 504, 286, 1022, 2046,
                                  924, 0, 988, 2046, 1590, 1654, 2046, 460], 11)
        self.assertIsNone(work_projection(self.frame))
        draw(self.frame, 157, 72, [1822, 1926, 1766, 1662, 1564, 0, 900, 1926, 1574, 2046, 1022], 11, red=True)
        self.assertEqual(work_projection(self.frame), (448, 23))

    def test_sweep_cost_rejects_missing_digits(self):
        draw(self.frame, 374, 223, [4, 6, 2046, 2047, 1023, 0, 927, 1983, 1567, 1563, 2043, 1011], 11)
        self.assertIsNone(sweep_cost(self.frame))
        draw(self.frame, 369, 223, [6, 6, 2047, 2047], 11)
        self.assertEqual(sweep_cost(self.frame), 115)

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

    @patch("bh3.automation.home.food_balance", side_effect=lambda value: value)
    @patch("bh3.automation.home.work_projection", return_value=(85, 0))
    def test_work_checks_projection_and_balance(self, projection, balance):
        d = self.daily
        d.confirm_resource = Mock(return_value=True)
        d.wait = Mock(return_value=(0, None))
        d.work_dialog(0)
        d.confirm_resource.assert_not_called()
        d.wait.return_value = (1, None)
        for invalid in (84, None):
            with self.assertRaisesRegex(RuntimeError, "未确认"):
                d.work_dialog(invalid)
        d.confirm_resource.assert_not_called()
        d.work_dialog(85)
        check = d.wait.call_args_list[-2].args[1]
        self.assertTrue(check(0))
        for invalid in (85, 1, None):
            self.assertFalse(check(invalid))
        d.confirm_resource.return_value = False
        d.work_dialog(85)
        self.assertEqual(d.trace.record.call_args.kwargs["结果"], "已跳过")

    @patch("bh3.automation.missions.material_stamina", side_effect=lambda frame: frame)
    @patch("bh3.automation.missions.sweep_cost", return_value=115)
    def test_sweep_checks_exact_cost_and_limit(self, cost, read):
        d = self.daily
        d.confirm_sweep = Mock(return_value=True)
        d.wait = Mock(return_value=(0, (191, 240)))
        d.materials_screen()
        check = d.wait.call_args.args[1]
        self.assertTrue(check((76, 240)))
        for invalid in (None, (191, 240), (77, 240), (76, 241)):
            self.assertFalse(check(invalid))
        d.confirm_sweep.return_value = False
        d.materials_screen()
        self.assertEqual(d.trace.record.call_args.kwargs["结果"], "已跳过")
        for invalid_cost in (0, None, 192):
            cost.return_value = invalid_cost
            with self.assertRaisesRegex(RuntimeError, "未确认"):
                d.materials_screen()
        self.assertEqual(d.confirm_sweep.call_count, 2)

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
