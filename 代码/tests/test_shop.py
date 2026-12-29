"""商城领取使用实机遮罩图，仅模拟没有实机样本的限购已满分支。"""

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch, sentinel

from bh3.automation.daily import Daily
from bh3.automation.preview import preview_action
from bh3.automation.replay import replay_run
from bh3.automation.steps import DEFAULT_STEPS, STEP_BY_KEY
from bh3.automation.targets import BRIDGE, CONFIRM, MAIN, SHOP_CONFIRM, SHOP_FREE, SHOP_GIFTS, SHOP_PERIOD
from bh3.automation.vision import Vision, yellow
from bh3.paths import DEFAULT_FRAMES
from bh3.storage.debug_trace import DebugTrace
from bh3.storage.shop_reward import claimed, mark_claimed
from bh3.windows.win32 import Images, WIDTH


class ShopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        images = Images()
        images.__enter__()
        cls.addClassCleanup(images.__exit__, None, None, None)
        cls.v = Vision(DEFAULT_FRAMES)
        cls.bridge, cls.hot, cls.gifts, cls.period = (cls.v.read("13" + suffix) for suffix in "abcd")
        cls.details = cls.v.read("13e")
        cls.reward, cls.after = cls.v.read("13f"), cls.v.read("13g")

    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.path = self.root / "商城奖励.json"
        self.week = "2026-12-28"
        self.clicks = []
        self.trace = Mock()

    def run_shop(self, frames, week_clock=None):
        # 实机领取后宝箱移至第二排，没有同卡直接显示 1/1 的实机截图。
        vision = Mock(wraps=self.v)
        real_page = self.v.page

        def page(frame, name):
            if frame is sentinel.taken:
                return name in {"shop_period", "shop", "shop_taken"}
            return real_page(frame, name)

        vision.page.side_effect = page
        vision.shop_reward_dialog.side_effect = lambda f: f is not sentinel.taken and self.v.shop_reward_dialog(f)
        window = Mock()
        sequence = iter(frames)
        window.capture.return_value = next(sequence)

        def click(point, **_kwargs):
            self.clicks.append(point)
            frame = next(sequence)
            if isinstance(frame, Exception) or callable(frame):
                window.capture.side_effect = frame
            else:
                window.capture.return_value = frame

        window.click.side_effect = click
        args = SimpleNamespace(steps=["shop_reward"])
        self.daily = Daily(vision, window, self.root, args, self.trace)
        self.daily.shop_record = self.path
        self.daily.log = Mock()
        with patch("bh3.automation.interaction.time") as clock, \
                patch("bh3.automation.interaction.pressed", return_value=False), \
                patch("bh3.automation.interaction.yellow",
                      side_effect=lambda f, p: p == MAIN if f is sentinel.taken else yellow(f, p)), \
                patch("bh3.automation.shop.shop_week", return_value=self.week, side_effect=week_clock):
            clock.monotonic.return_value = 0.0

            def advance(seconds):
                clock.monotonic.return_value += seconds

            clock.sleep.side_effect = advance
            self.daily.run()
        return self.daily.results["shop_reward"]

    def test_selection_and_preview(self):
        self.assertIn("shop_reward", DEFAULT_STEPS)
        self.assertFalse(STEP_BY_KEY["shop_reward"].spends)
        keys = {"early_tasks", "shop_reward", "commissions"}
        self.assertEqual(preview_action(self.v, self.bridge, keys).point, BRIDGE["任务"])
        keys.remove("early_tasks")
        self.assertEqual(preview_action(self.v, self.bridge, keys).point, BRIDGE["商城"])
        self.assertEqual(preview_action(self.v, self.bridge, keys, shop_claimed=True).point, BRIDGE["舰团"])
        self.assertEqual(preview_action(self.v, self.period, keys, shop_claimed=True).point, MAIN)
        self.assertEqual(preview_action(self.v, self.details, keys).point, (340, 313))
        self.assertIsNone(preview_action(self.v, self.details, keys, shop_claimed=True).point)
        self.assertEqual(preview_action(self.v, self.reward, keys).point, CONFIRM)
        self.assertEqual(preview_action(self.v, self.after, keys).point, MAIN)
        for frame in (self.hot, self.gifts, self.period, self.details, self.reward, self.after):
            self.assertIsNone(preview_action(self.v, frame, {"daily_rewards"}).point)

    def test_only_verified_card_can_be_clicked(self):
        for number in self.v.files:
            frame = self.v.read(number)
            self.assertEqual(self.v.page(frame, "shop_free"), number == "13d", number)
            self.assertEqual(self.v.page(frame, "shop_confirm"), number == "13e", number)
            self.assertFalse(self.v.page(frame, "shop_taken"), number)
            self.assertEqual(self.v.shop_reward_dialog(frame), number == "13f", number)
        for x, y, w, h in ((84, 181, 31, 15), (172, 168, 54, 14), (168, 184, 43, 13),
                           (215, 186, 18, 9), (181, 208, 36, 19), (145, 205, 34, 28)):
            frame = bytearray(self.period)
            for row in range(y, y + h):
                start = (row * WIDTH + x) * 3
                frame[start:start + w * 3] = bytes(w * 3)
            self.assertNotEqual(preview_action(self.v, frame, {"shop_reward"}).point, SHOP_FREE, (x, y))
            self.assertFalse(self.v.page(frame, "shop_taken"))

    def test_confirmation_requires_free_item_limit_and_enabled_button(self):
        for x, y, w, h in ((304, 44, 72, 21), (279, 91, 125, 19), (321, 157, 68, 22),
                           (144, 245, 65, 20), (217, 249, 6, 11), (323, 303, 34, 20),
                           (245, 300, 42, 27), (395, 300, 42, 27)):
            frame = bytearray(self.details)
            color = bytes((40, 222, 255)) if x == 323 else bytes(3)
            for row in range(y, y + h):
                start = (row * WIDTH + x) * 3
                frame[start:start + w * 3] = color * w
            self.assertFalse(self.v.page(frame, "shop_confirm"), (x, y))

    def test_claim_once_then_skip_until_reset(self):
        frames = [self.bridge, self.hot, self.gifts, self.period, self.details, self.reward,
                  self.after, self.bridge]
        self.assertEqual(self.run_shop(frames), "已完成")
        self.assertEqual(self.clicks, [BRIDGE["商城"], SHOP_GIFTS, SHOP_PERIOD, SHOP_FREE,
                                      SHOP_CONFIRM, CONFIRM, MAIN])
        self.assertTrue(claimed(self.week, self.path))
        self.clicks.clear()
        self.trace = None
        self.assertEqual(self.run_shop([self.bridge]), "已跳过")
        self.assertEqual(self.clicks, [])
        self.week = "2027-01-04"
        self.assertEqual(self.run_shop(frames), "已完成")
        self.assertEqual(self.clicks.count(SHOP_FREE), 1)
        self.assertEqual(self.clicks.count(SHOP_CONFIRM), 1)

    def test_confirmation_alone_does_not_prove_success_or_repeat(self):
        with self.assertRaisesRegex(RuntimeError, "商城奖励超时"):
            self.run_shop([self.period, self.details, self.details])
        self.assertEqual(self.clicks, [SHOP_FREE, SHOP_CONFIRM])
        self.assertEqual(self.daily.results["shop_reward"], "待核对")
        self.assertFalse(self.path.exists())

    def test_confirmation_rechecks_before_click(self):
        # 初次观察和确认前的等待各匹配两帧，点击前最后一帧的按钮文字已变化。
        changed = bytearray(self.details)
        for row in range(303, 323):
            start = (row * WIDTH + 323) * 3
            changed[start:start + 34 * 3] = bytes((40, 222, 255)) * 34
        frames = iter([self.details] * 4)
        with self.assertRaisesRegex(RuntimeError, "点击前界面已变化"):
            self.run_shop([self.period, lambda: next(frames, changed)])
        self.assertEqual(self.clicks, [SHOP_FREE])
        self.assertFalse(self.path.exists())

    def test_stop_after_confirmation_does_not_mark_claimed(self):
        with self.assertRaisesRegex(RuntimeError, "停止运行"):
            self.run_shop([self.period, self.details, RuntimeError("已从界面停止运行。")])
        self.assertEqual(self.clicks, [SHOP_FREE, SHOP_CONFIRM])
        self.assertFalse(self.path.exists())
        self.assertEqual(self.daily.results["shop_reward"], "待核对")

    def test_unknown_result_is_sampled_but_not_confirmed_or_persisted(self):
        with self.assertRaisesRegex(RuntimeError, "商城奖励超时"):
            self.run_shop([self.bridge, self.hot, self.gifts, self.period, self.period])
        self.assertEqual(self.clicks, [BRIDGE["商城"], SHOP_GIFTS, SHOP_PERIOD, SHOP_FREE])
        self.assertEqual(self.daily.results["shop_reward"], "待核对")
        self.assertFalse(self.path.exists())
        self.assertEqual(sum(call.args[0] == "结果取样" for call in self.trace.record.call_args_list), 3)

    def test_limit_reached_before_or_after_free_click(self):
        self.assertEqual(self.run_shop([self.period, sentinel.taken, self.bridge]), "已完成")
        self.assertEqual(self.clicks, [SHOP_FREE, MAIN])
        self.assertTrue(claimed(self.week, self.path))
        self.week = "2027-01-04"
        self.clicks.clear()
        self.assertEqual(self.run_shop([self.bridge, self.gifts, sentinel.taken, self.bridge]), "已跳过")
        self.assertEqual(self.clicks, [BRIDGE["商城"], SHOP_PERIOD, MAIN])
        self.assertTrue(claimed(self.week, self.path))

    def test_unknown_card_is_not_cached(self):
        card = bytearray(self.period)
        for row in range(205, 233):
            start = (row * WIDTH + 180) * 3
            card[start:start + 40 * 3] = bytes((40, 222, 255)) * 40
        self.assertEqual(self.run_shop([card, self.bridge]), "已跳过")
        self.assertEqual(self.clicks, [MAIN])
        self.assertFalse(self.path.exists())

    def test_return_after_claim_is_independent_of_products_and_prices(self):
        # 13g 只保留导航，避免把版本限定商品、价格和排列固化为返回条件。
        for row in range(42, 382):
            start = (row * WIDTH + 125) * 3
            self.assertEqual(self.after[start:start + (WIDTH - 125) * 3], bytes((43, 31, 26)) * (WIDTH - 125))
        for color in (None, (40, 222, 255), (42, 77, 240)):
            card = bytearray(self.after)
            if color:
                for row in range(204, 234):
                    start = (row * WIDTH + 141) * 3
                    card[start:start + 116 * 3] = bytes(color) * 116
            self.clicks.clear()
            self.assertEqual(self.run_shop([card, self.bridge]), "已跳过")
            self.assertEqual(self.clicks, [MAIN])
            self.assertFalse(self.path.exists())

    def test_limit_uses_two_glyphs_from_the_reference(self):
        self.assertEqual(self.v.shop_count(self.period), 0)
        for digit, count in ((self.v.shop_one, 1), (set(), None)):
            with patch("bh3.automation.vision.shop_digits", return_value=digit | self.v.shop_suffix):
                self.assertEqual(self.v.shop_count(self.period), count)
                self.assertFalse(self.v.page(self.period, "shop_free"))

    def test_cached_skip_replay_is_independent_of_real_state(self):
        mark_claimed(self.week, self.path)
        self.trace = DebugTrace(self.root, kind="运行")
        self.trace.record("本轮计划", "本轮任务", 模式="run", 任务=["shop_reward"], 委托上限=1)
        self.assertEqual(self.run_shop([self.bridge]), "已跳过")
        self.trace.record("完成", "返回舰桥")
        with patch("bh3.automation.shop.claimed", side_effect=AssertionError("回放读取周记录")), \
                patch("bh3.automation.shop.mark_claimed", side_effect=AssertionError("回放写入周记录")), \
                redirect_stdout(StringIO()):
            self.assertEqual(replay_run(self.v, self.trace.directory), 0)

    def test_week_change_before_limit_and_after_free_click(self):
        for frames, threshold, expected in (
                ([self.bridge, self.gifts, sentinel.taken, self.bridge], 2, [BRIDGE["商城"], SHOP_PERIOD]),
                ([self.period, self.details, self.reward], 1, [SHOP_FREE]),
                ([self.period, self.reward, self.after, self.bridge], 1, [SHOP_FREE])):
            with self.subTest(threshold=threshold, details=frames[1] is self.details):
                self.clicks.clear()

                def week_clock():
                    return self.week if len(self.clicks) < threshold else "2027-01-04"

                with self.assertRaisesRegex(RuntimeError, "刷新"):
                    self.run_shop(frames, week_clock)
                self.assertEqual(self.clicks, expected)
                self.assertFalse(self.path.exists())
                self.assertEqual(self.daily.results["shop_reward"], "待核对" if threshold == 1 else "中止")

    def test_log_failure_after_free_click_cannot_resume(self):
        for error in (OSError("记录失败"), KeyboardInterrupt()):
            with self.subTest(error=type(error)):
                self.clicks.clear()

                def record(event, *args, **kwargs):
                    if event == "已点击":
                        raise error

                self.trace.record.side_effect = record
                with self.assertRaises(type(error)):
                    self.run_shop([self.period, self.details])
                self.assertEqual(self.clicks, [SHOP_FREE])
                self.assertEqual(self.daily.results["shop_reward"], "待核对")
                self.assertFalse(self.path.exists())

    def test_replay_distinguishes_same_point_but_accepts_legacy_labels(self):
        self.trace = DebugTrace(self.root, kind="运行")
        self.trace.record("本轮计划", "本轮任务", 模式="run", 任务=["shop_reward"], 委托上限=1)
        self.run_shop([self.bridge, self.hot, self.gifts, self.period, self.details,
                       self.reward, self.after, self.bridge])
        self.trace.record("完成", "返回舰桥")
        data = self.trace.log.read_text(encoding="utf-8")
        with patch("bh3.automation.shop.claimed", side_effect=AssertionError("读取周记录")), \
                patch("bh3.automation.shop.mark_claimed", side_effect=AssertionError("写入周记录")), \
                redirect_stdout(StringIO()):
            for name, expected in (("商城返回舰桥", 0), ("任务主菜单", 2), ("舰团主菜单", 2),
                                   ("旧版返回", 0), ("", 0)):
                with self.subTest(name=name):
                    self.trace.log.write_text(data.replace("商城返回舰桥", name), encoding="utf-8")
                    self.assertEqual(replay_run(self.v, self.trace.directory), expected)

    def test_replay_does_not_certify_broken_log(self):
        mark_claimed(self.week, self.path)
        self.trace = DebugTrace(self.root, kind="运行")
        self.trace.record("本轮计划", "本轮任务", 模式="run", 任务=["shop_reward"], 委托上限=1)
        self.run_shop([self.bridge])
        self.trace.record("完成", "返回舰桥")
        data = self.trace.log.read_bytes()
        with redirect_stdout(StringIO()):
            for broken in (b"{invalid}\n" + data, data.split(b"\n", 1)[1], data[:-3]):
                self.trace.log.write_bytes(broken)
                self.assertEqual(replay_run(self.v, self.trace.directory), 3)

    def test_replay_checks_known_boss_and_reward_actions(self):
        from bh3.automation.arena import SWEEP
        from bh3.automation.replay import ReplayDaily, ReplayDifference
        from bh3.automation.targets import BACK

        for old, current, point, changed in (
                ("自动确认 战场减负 · 首领 1", "自动确认 战场减负 · 首领 2", SWEEP, True),
                ("战场减负 · 首领 2", "自动确认 战场减负 · 首领 2", SWEEP, False),
                ("每日签到奖励确定", "吼姆秘宝奖励确定", CONFIRM, True),
                ("远征返回家园", "打工返回家园", BACK, True),
                ("从打工返回家园", "打工返回家园", BACK, False)):
            with self.subTest(old=old), redirect_stdout(StringIO()):
                args = SimpleNamespace(steps=["arena_sweep"])
                entries = [dict(事件="已点击", 步骤=old, 点击坐标=list(point))]
                daily = ReplayDaily(self.v, self.root, args, entries, {})
                daily.wait = Mock()
                if changed:
                    with self.assertRaises(ReplayDifference):
                        daily.tap(current, point, Mock())
                else:
                    daily.tap(current, point, Mock())
