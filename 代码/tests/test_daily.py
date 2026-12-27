"""仅使用仓库样本和模拟输入，不连接游戏。"""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from bh3.automation.daily import Daily
from bh3.automation.expedition import Reading, read_expedition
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

    def test_expedition_samples(self):
        before, after = map(read_expedition, (self.before, self.after))
        self.assertEqual(before, Reading(240, 480))
        self.assertEqual(after, Reading(208, 480))
        self.assertEqual(before.spent(after), 32)
        self.assertIsNone(after.spent(before))
        self.assertIsNone(before.spent(before))
        self.assertEqual(before.spent(Reading(0, 480)), 240)
        self.assertIsNone(before.spent(Reading(208, 490)))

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

    def test_unreadable_expedition_does_not_spend(self):
        for x, y, width, height in ((346, 15, 68, 11), (335, 62, 6, 10)):
            covered = bytearray(self.before)
            for row in range(y, y + height):
                start = (row * 680 + x) * 3
                covered[start:start + width * 3] = bytes(width * 3)
            self.assertEqual(read_expedition(covered), Reading(240, 480) if y == 15 else None)

        # 38 号仅保留派遣按钮和页面特征，读数已遮挡。
        frame = self.vision.read(38)
        self.assertIsNone(read_expedition(frame))
        daily = self.daily("expedition_dispatch")
        daily.wait = Mock(return_value=(0, frame))
        with self.assertRaisesRegex(RuntimeError, "未点击"):
            daily.expedition_dispatch()
        daily.tap.assert_not_called()

    def test_expedition_requires_quota_drop_with_optional_new_rows(self):
        for increased, quota in ((False, 208), (True, 208), (True, 240), (True, 241), (True, None)):
            with self.subTest(increased=increased, quota=quota):
                daily = self.daily("expedition_dispatch")
                daily.confirm_resource = Mock(return_value=True)
                daily.v = Mock(wraps=self.vision)
                daily.v.has.side_effect = lambda image, name, dy: (
                    name == "expedition_new" or (increased and image is self.after and dy == 0)
                )
                readings = {self.before: Reading(240, 480),
                            self.after: Reading(quota, 480) if quota is not None else None}

                def wait(label, condition, **kwargs):
                    frame = self.before if label == "远征派遣状态" else self.after
                    if condition(frame):
                        if frame is self.after:
                            self.assertEqual(kwargs["stable_for"](frame), 0.45 if increased else 0.9)
                        return 0, frame
                    raise RuntimeError("等待超时")

                daily.wait = wait
                with patch("bh3.automation.home.read_expedition", side_effect=readings.get):
                    if quota != 208:
                        with self.assertRaisesRegex(RuntimeError, "待核对"):
                            daily.expedition_dispatch()
                    else:
                        daily.expedition_dispatch()
                entry = daily.trace.record.call_args.kwargs
                self.assertEqual(entry["结果"], "已完成" if quota == 208 else "待核对")
                self.assertIn("远征中 0 → " + str(int(increased)), entry["原因"])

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
