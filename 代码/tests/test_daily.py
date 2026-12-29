"""仅使用仓库样本和模拟输入，不连接游戏。"""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from bh3.automation.daily import Daily
from bh3.automation.expedition import expedition_buttons
from bh3.automation.targets import F7, F8, F9, LOGIN_TIMEOUT
from bh3.automation.vision import Vision
from bh3.paths import DEFAULT_FRAMES
from bh3.storage.run_history import RunProgress
from bh3.windows.win32 import Images, WindowNotReady


class DailyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        images = Images()
        images.__enter__()
        cls.addClassCleanup(images.__exit__, None, None, None)
        cls.vision = Vision(DEFAULT_FRAMES)
        cls.before, cls.after = cls.vision.read(39), cls.vision.read(42)

    def daily(self, *steps):
        args = SimpleNamespace(steps=steps, commissions=2)
        daily = Daily(self.vision, None, None, args, Mock())
        daily.tap = Mock()
        return daily

    def work_run(self, *numbers):
        daily = self.daily("work_dispatch")
        frames = iter(self.vision.read(n) for n in numbers)

        def wait(label, *checks, **kwargs):
            daily.last = next(frames)
            for index, check in enumerate(checks):
                if check(daily.last):
                    return index, daily.last
            raise RuntimeError("等待" + label + "超时")

        def tap(label, point, condition, **kwargs):
            self.assertTrue(condition(daily.last), label)
            if kwargs.get("spends"):
                daily.resource_attempted = True

        daily.wait = wait
        daily.tap.side_effect = tap
        return daily

    def test_work_succeeds_with_banner_or_new_clocks(self):
        self.assertEqual(self.vision.work_clocks(self.vision.read(47)), 0)
        self.assertEqual(self.vision.work_clocks(self.vision.read(53)), 5)
        for dialog, result in ((48, 52), (49, 53)):
            with self.subTest(dialog=dialog, result=result):
                daily = self.work_run(47, dialog, result, 53)
                daily.execute_step("work_dispatch", daily.work_dispatch)
                self.assertEqual(daily.results["work_dispatch"], "已完成")
                self.assertEqual([c.args[1] for c in daily.tap.call_args_list], [(534, 361), (433, 329)])

    def test_work_no_dispatch_cancels_without_spending(self):
        daily = self.work_run(46, 50, 51)
        daily.execute_step("work_dispatch", daily.work_dispatch)
        self.assertFalse(daily.resource_attempted)
        self.assertEqual(daily.results["work_dispatch"], "已跳过")
        self.assertEqual([c.args[1] for c in daily.tap.call_args_list], [(534, 361), (242, 329)])

    def test_work_debug_cancel(self):
        daily = self.work_run(47, 49, 49)
        daily.single_step = True
        daily.wait_key = Mock(return_value=F9)
        daily.execute_step("work_dispatch", daily.work_dispatch)
        self.assertFalse(daily.resource_attempted)
        self.assertEqual(daily.results["work_dispatch"], "已跳过")
        self.assertEqual(daily.tap.call_args.args[1], (242, 329))

    def test_work_no_evidence_after_confirmation_does_not_retry(self):
        for result in (47, 49):
            daily = self.work_run(47, 49, result)
            with self.assertRaisesRegex(RuntimeError, "新增倒计时"):
                daily.execute_step("work_dispatch", daily.work_dispatch)
            self.assertEqual(daily.results["work_dispatch"], "待核对")
            self.assertEqual(daily.tap.call_count, 2)

    def test_work_existing_clocks_do_not_count_as_new(self):
        daily = self.work_run(47, 49, 53)
        daily.v = Mock(wraps=self.vision)
        daily.v.work_clocks.return_value = 5
        with self.assertRaisesRegex(RuntimeError, "新增倒计时"):
            daily.execute_step("work_dispatch", daily.work_dispatch)
        self.assertEqual(daily.results["work_dispatch"], "待核对")

    def test_expedition_buttons_and_success_banner(self):
        for frame, new, active in ((self.before, 4, 0), (self.after, 0, 4), (self.vision.read(41), 0, 1)):
            self.assertEqual(expedition_buttons(self.vision, frame, "expedition_new"), new)
            self.assertEqual(expedition_buttons(self.vision, frame, "expedition_active"), active)
        for n in self.vision.files:
            self.assertEqual(self.vision.has(self.vision.read(n), "expedition_success"), n == "42a", n)

    def test_resource_button_guards_in_both_modes(self):
        daily = self.daily("commissions")
        frame = self.vision.read(17)
        daily.wait = Mock(return_value=(0, frame))
        daily.wait_key = Mock(return_value=F8)
        for single_step in (False, True):
            daily.single_step = single_step
            self.assertTrue(daily.confirm_commission())
            check = daily.tap.call_args.args[2]
            with patch("bh3.automation.interaction.yellow", return_value=True):
                self.assertTrue(check(frame))
                self.assertFalse(check(self.vision.read(10)))
            with patch("bh3.automation.interaction.yellow", return_value=False):
                self.assertFalse(check(frame))
        daily.wait_key.return_value = F9
        with patch("bh3.automation.interaction.yellow", return_value=False):
            self.assertFalse(daily.confirm_commission())
            self.assertTrue(daily.tap.call_args.args[2](frame))
            self.assertFalse(daily.tap.call_args.kwargs.get("spends"))

    @patch("bh3.automation.interaction.PromptKeys")
    def test_discard_hotkey_if_focus_lost_after_capture(self, keyboard):
        for stale, fresh in ((F7, F9), (F8, F9), (F9, F8)):
            with self.subTest(stale=stale):
                daily = self.daily("commissions")
                daily.window = Mock()
                daily.read = Mock(return_value=self.vision.read(17))
                daily.wait_for_game_window = Mock()
                daily.preview_pointer = Mock()
                lost = WindowNotReady("失去焦点")
                daily.window.checked_bounds.side_effect = [None, lost, None, None]
                keyboard.return_value.__enter__.return_value.poll.side_effect = [{stale}, {fresh}]
                key = daily.wait_key("委托", daily.guard("recycle_confirm"), (429, 298),
                                     keys=(F7, F8, F9), timeout=1)
                self.assertEqual(key, fresh)
                daily.wait_for_game_window.assert_called_once_with(lost, waiting_for_key=True)
                daily.preview_pointer.assert_not_called()
                self.assertEqual(daily.read.call_count, 2)

    @patch("bh3.automation.interaction.PromptKeys")
    def test_disabled_f8_still_accepts_cancel(self, keyboard):
        daily = self.daily("commissions")
        daily.window = Mock()
        daily.read = Mock(return_value=self.vision.read(17))
        keyboard.return_value.__enter__.return_value.poll.side_effect = [{F8}, {F9}]
        self.assertEqual(daily.wait_key("委托", lambda _: True, (0, 0), keys=(F8, F9), timeout=1,
                                        can_confirm=lambda _: False), F9)
        with patch("bh3.automation.interaction.pressed", return_value=True):
            with self.assertRaisesRegex(RuntimeError, "Esc"):
                daily.check_stop()

    def expedition_run(self, result, *, before=None, expected="已完成"):
        window = Mock()
        window.capture.return_value = self.before if before is None else before
        daily = Daily(self.vision, window, None, SimpleNamespace(steps=["expedition_dispatch"]), Mock())
        daily.log = Mock()
        frames = iter([self.vision.read("40a"), result])
        clicks = []

        def click(point, **kwargs):
            clicks.append(clock.monotonic())
            frame = next(frames)
            if isinstance(frame, Exception) or callable(frame):
                window.capture.side_effect = frame
            else:
                window.capture.return_value = frame

        window.click.side_effect = click
        with patch("bh3.automation.interaction.time") as clock, \
                patch("bh3.automation.interaction.uniform", return_value=1.0), \
                patch("bh3.automation.interaction.pressed", return_value=False):
            clock.monotonic.return_value = 0.0

            def advance(seconds):
                clock.monotonic.return_value += seconds

            clock.sleep.side_effect = advance
            try:
                daily.execute_step("expedition_dispatch", daily.expedition_dispatch)
            finally:
                self.assertEqual([call.args[0] for call in window.click.call_args_list],
                                 [(616, 353), (446, 336)])
                self.assertEqual(daily.trace.record.call_args.args[0], "任务结果")
                self.assertEqual(daily.results["expedition_dispatch"], expected)
            self.assertGreaterEqual(clock.monotonic() - clicks[-1], 1.0 - 1e-9)
        return daily

    def test_expedition_succeeds_without_numeric_readings(self):
        for n in (42, "42a"):
            with self.subTest(n=n):
                daily = self.expedition_run(self.vision.read(n))
                self.assertEqual(daily.results["expedition_dispatch"], "已完成")
                self.assertIn("远征中" if n == 42 else "远征成功", daily.trace.record.call_args.kwargs["原因"])

    def test_expedition_brief_banner_during_delay(self):
        banner = self.vision.read("42a")
        for hits in (1, 2):
            with self.subTest(hits=hits):
                frames = iter([banner] * hits)

                def capture():
                    return next(frames, self.before)

                if hits == 1:
                    with self.assertRaisesRegex(RuntimeError, "远征派遣失败"):
                        self.expedition_run(capture, expected="失败")
                else:
                    daily = self.expedition_run(capture)
                    matches = [call.args for call in daily.trace.record.call_args_list
                               if call.args[:2] == ("界面匹配", "远征派遣结果")]
                    self.assertEqual(len(matches), 1)
                    self.assertIs(matches[0][2], banner)

    def test_expedition_missing_success_fails_without_retry(self):
        for n in (39, "40a"):
            with self.subTest(n=n), self.assertRaisesRegex(RuntimeError, "远征派遣失败"):
                self.expedition_run(self.vision.read(n), expected="失败")

    def test_expedition_banner_across_delay_boundary(self):
        # 0.88 和 1.10 秒各出现一次，跨过 1 秒点击间隔仍是连续两帧。
        frames = iter([self.before] * 4 + [self.vision.read("42a")] * 2)
        self.expedition_run(lambda: next(frames, self.before))

    def test_expedition_focus_loss_breaks_banner_streak(self):
        banner = self.vision.read("42a")
        frames = iter([banner, WindowNotReady("已切出游戏"), banner])

        def capture():
            frame = next(frames, self.before)
            if isinstance(frame, WindowNotReady):
                raise frame
            return frame

        with self.assertRaisesRegex(RuntimeError, "远征派遣失败"):
            self.expedition_run(capture, expected="失败")

    def test_expedition_existing_button_does_not_prove_success(self):
        # 模拟第一行原本就在远征，其他行仍可派遣。确认后列表不变。
        frame = bytearray(self.before)
        for y in range(115, 150):
            start = (680 * y + 460) * 3
            frame[start:start + 83 * 3] = self.after[start:start + 83 * 3]
        self.assertEqual(expedition_buttons(self.vision, frame, "expedition_active"), 1)
        with self.assertRaisesRegex(RuntimeError, "远征派遣失败"):
            self.expedition_run(frame, before=frame, expected="失败")

    def test_expedition_stop_is_not_button_timeout(self):
        with self.assertRaisesRegex(RuntimeError, "^已按 Esc 中止"):
            self.expedition_run(RuntimeError("已按 Esc 中止。"), expected="待核对")

    def test_expedition_debug_cancel_does_not_confirm(self):
        daily = self.daily("expedition_dispatch")
        daily.single_step = True
        daily.wait = Mock(side_effect=[(0, self.before), (0, self.vision.read("40a"))])
        daily.wait_key = Mock(return_value=F9)
        daily.execute_step("expedition_dispatch", daily.expedition_dispatch)
        self.assertEqual(daily.results["expedition_dispatch"], "已跳过")
        self.assertEqual([call.args[1] for call in daily.tap.call_args_list], [(616, 353), (222, 336)])
        self.assertFalse(daily.resource_attempted)

    def test_unselected_popups_wait_for_manual_input(self):
        for number in (2, 3, 5, 6, "06a", "06b"):
            with self.subTest(number=number):
                daily = self.daily("home_gold")
                frames = iter([self.vision.read(number), self.vision.read(10)])

                def wait(label, *conditions, timeout, **kwargs):
                    self.assertEqual(timeout, LOGIN_TIMEOUT)
                    daily.last = next(frames)
                    return next(i for i, check in enumerate(conditions) if check(daily.last)), daily.last

                daily.wait = wait
                self.assertTrue(daily.start())
                daily.tap.assert_not_called()

    def test_month_only_can_switch_tab(self):
        daily = self.daily("month")
        daily.last = self.vision.read(2)
        daily.wait = Mock(return_value=(1, daily.last))
        daily.login_month = Mock()
        daily.login_sign()
        daily.tap.assert_called_once()
        daily.login_month.assert_called_once_with()

    def test_month_bonus_after_daily_crystals_and_on_resume(self):
        claim, reward, bonus, popup, event, bridge = map(self.vision.read, (5, 6, "06a", "06b", 9, 10))
        for start, expected in (
            ([claim, reward, bonus, popup], [(396, 350), (340, 289), (643, 274), (340, 289)]),
            ([bonus, popup], [(643, 274), (340, 289)]),
            ([popup], [(340, 289)]),
            ([claim, reward], [(396, 350), (340, 289)]),
            ([claim, reward, self.vision.read("08a")], [(396, 350), (340, 289), (235, 25)]),
        ):
            daily = self.daily("month")
            daily.args.resume = start[0] != claim
            frames = start + [event, bridge]

            def wait(label, *checks, **kwargs):
                daily.last = frames[0]
                return next(i for i, check in enumerate(checks) if check(daily.last)), daily.last

            def tap(label, point, condition, **kwargs):
                self.assertTrue(condition(frames.pop(0)), label)

            daily.wait = wait
            daily.tap.side_effect = tap
            self.assertFalse(daily.start())
            self.assertEqual(daily.results["month"], "已完成")
            self.assertEqual([c.args[1] for c in daily.tap.call_args_list], expected + [(658, 20)])
            self.assertEqual(frames, [bridge])

    def test_month_bonus_rejects_stale_page_and_does_not_retry(self):
        daily = self.daily("month")
        bonus = self.vision.read("06a")
        daily.wait = Mock(return_value=(1, bonus))

        def tap(label, point, condition, **kwargs):
            if point == (643, 274):
                self.assertTrue(condition(bonus))
                self.assertFalse(condition(self.vision.read(7)))
            else:
                self.assertFalse(condition(bonus))
                raise RuntimeError("等待累计奖励超时")

        daily.tap.side_effect = tap
        with self.assertRaisesRegex(RuntimeError, "累计奖励超时"):
            daily.execute_step("month", daily.claim_month)
        self.assertEqual(daily.results["month"], "中止")
        self.assertEqual([c.args[1] for c in daily.tap.call_args_list], [(643, 274), (340, 289)])

    def test_weekly_settlement_requires_title_and_reward_row(self):
        for number in self.vision.files:
            image = self.vision.read(number)
            weekly = number in (8, "08a")
            self.assertEqual(self.vision.page(image, "weekly_settlement"), weekly, number)
            if weekly:
                for top, bottom in ((59, 88), (297, 317)):
                    masked = bytearray(image)
                    masked[top * 680 * 3:bottom * 680 * 3] = bytes((bottom - top) * 680 * 3)
                    self.assertFalse(self.vision.page(masked, "weekly_settlement"), (number, top))

    def test_weekly_settlement_in_login_flow(self):
        weekly, three_rewards, event, bridge = map(self.vision.read, (8, "08a", 9, 10))
        for frames, points in (
            ([weekly, event, bridge], [(235, 25), (658, 20)]),
            ([weekly, bridge], [(235, 25)]),
            ([three_rewards, event, bridge], [(235, 25), (658, 20)]),
            ([three_rewards, bridge], [(235, 25)]),
            ([event, bridge], [(658, 20)]),
            ([bridge], []),
        ):
            daily = self.daily("month", "early_tasks")
            daily.last = frames[0]
            self.assertTrue(daily.month_received(daily.last))

            def wait(label, *checks, **kwargs):
                daily.last = frames.pop(0)
                return next(i for i, check in enumerate(checks) if check(daily.last)), daily.last

            daily.wait = wait
            daily.tap.side_effect = lambda label, point, condition, **kwargs: self.assertTrue(condition(daily.last))
            self.assertTrue(daily.start())
            self.assertEqual([call.args[1] for call in daily.tap.call_args_list], points)
            self.assertFalse(frames)

    def test_commission_results(self):
        ready = self.vision.read(16)
        missing = self.vision.read(20)
        for frames, confirmations, result in (
            ([missing], [], "待核对"),
            ([ready] * 2, [False], "已跳过"),
            ([ready] * 4, [True, False], "部分完成"),
            ([ready] * 4, [True, True], "已完成"),
        ):
            with self.subTest(result=result):
                daily = self.daily("commissions")
                daily.wait = Mock(side_effect=[(0, frame) for frame in frames])
                daily.confirm_resource = Mock(side_effect=confirmations)
                # 16 号图遮挡了剩余次数，独立模拟两次提交前的可用次数。
                with patch("bh3.automation.fleet.commissions_left", side_effect=[8, 7]):
                    daily.execute_step("commissions", daily.commissions)
                entry = daily.trace.record.call_args.kwargs
                self.assertEqual(entry["结果"], result)
                progress = RunProgress()
                progress.consume([{"事件": "本轮计划", "模式": "run", "任务": ["commissions"], "委托上限": 2},
                                  {"事件": "任务结果", **entry}, {"事件": "中止"}])
                self.assertEqual(progress.results["commissions"], result)
                self.assertFalse(progress.remaining)

    def test_unavailable_commission(self):
        daily = self.daily("commissions")
        daily.wait = Mock(return_value=(0, self.vision.read(16)))
        with patch("bh3.automation.fleet.yellow", return_value=False):
            daily.execute_step("commissions", daily.commissions)
        daily.tap.assert_not_called()
        self.assertEqual(daily.trace.record.call_args.kwargs["结果"], "已跳过")

    def test_expedition_limit_only_rechecks_list(self):
        for count in (0, 11, 12, 13, "未知页"):
            with self.subTest(count=count):
                daily = self.daily("expedition_rewards")
                daily.log = Mock()
                daily.dismiss_reward = Mock()
                claim, empty = self.vision.read(36), self.vision.read(38)
                frames = iter([claim] * (12 if isinstance(count, str) else count)
                              + [self.vision.read(13) if isinstance(count, str) else empty])

                def wait(label, check):
                    frame = next(frames)
                    if not check(frame):
                        raise RuntimeError("等待远征列表超时")
                    return 0, frame

                daily.wait = Mock(side_effect=wait)
                if count in (13, "未知页"):
                    with self.assertRaisesRegex(RuntimeError, "超时" if count == "未知页" else "上限"):
                        daily.execute_step("expedition_rewards", daily.expedition_rewards)
                    self.assertEqual(daily.results["expedition_rewards"], "中止")
                else:
                    daily.execute_step("expedition_rewards", daily.expedition_rewards)
                    self.assertEqual(daily.results["expedition_rewards"], "已完成")
                claimed = 12 if count in (13, "未知页") else count
                self.assertEqual(daily.wait.call_count, claimed + 1)
                self.assertEqual(daily.tap.call_count, claimed)
                self.assertEqual(daily.dismiss_reward.call_count, claimed)

    @patch("bh3.automation.interaction.pressed", return_value=False)
    def test_unexpected_login_is_redacted_on_timeout(self, pressed):
        daily = self.daily("shop_reward")
        frame = b"ABC" + self.vision.read(1)[3:]
        self.assertTrue(self.vision.page(frame, "login"))
        daily.window = Mock()
        daily.window.capture.return_value = frame
        with self.assertRaisesRegex(RuntimeError, "超时"):
            daily.wait("商城", daily.guard("shop_free"), timeout=0.1, sample_at=(0,))
        self.assertEqual(daily.last[:3], bytes(3))
        self.assertEqual(daily.trace.record.call_args.args[2][:3], bytes(3))
