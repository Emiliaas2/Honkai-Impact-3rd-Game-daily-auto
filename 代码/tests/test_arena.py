"""记忆战场离线测试，不连接游戏或发送输入。"""

from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from bh3.automation.arena import BOSSES, CONFIRM_RESULT, DISMISS_UNLOCK, SWEEP
from bh3.automation.arena_vision import (
    Arena, arena_card, arena_page, arena_result, arena_unlock, challenge_arena_card, read_arena,
)
from bh3.automation.daily import Daily
from bh3.automation.preview import preview_action
from bh3.automation.replay import replay_args
from bh3.automation.steps import STEP_BY_KEY, selected_steps
from bh3.automation.targets import F9, MAIN
from bh3.automation.vision import Vision
from bh3.paths import DEFAULT_FRAMES
from bh3.windows.win32 import Images, WIDTH


FIRST = Arena(0, (0, 0, 0), True)
LAST = Arena(0, (49, 51, 48), False)
ARENA_BRANCHES = {"60a", "61a", "61b", "62a", "63a", "63b"}


class ArenaTests(unittest.TestCase):
    def setUp(self):
        args = SimpleNamespace(steps=["arena_sweep"], replay_time=datetime(2026, 12, 20))
        self.daily = Daily(Mock(), None, None, args, Mock())
        self.daily.log = Mock()

    def test_weekdays_and_selection(self):
        d = self.daily
        d.bridge = Mock()
        d.arena_entry = Mock()
        for day in range(14, 21):
            d.args.replay_time = datetime(2026, 12, day)
            d.arena()
            self.assertEqual(d.bridge.call_count, day - 14)
            self.assertEqual(d.arena_entry.call_count, day - 14)
        self.assertEqual(d.results["arena_sweep"], "已跳过")
        args = SimpleNamespace(early_tasks=False, spend=False, commissions=0)
        self.assertNotIn("arena_sweep", selected_steps(args))
        args.spend = True
        self.assertIn("arena_sweep", selected_steps(args))
        args = replay_args(DEFAULT_FRAMES / "运行-20261214-100000-test", [
            {"事件": "本轮计划", "模式": "run", "任务": ["arena_sweep"], "委托上限": 1}], None)
        self.assertEqual(args.replay_time.weekday(), 0)

    def test_ignores_attempts_and_unselected_unreadable_boss(self):
        with Images():
            frame = bytearray(Vision(DEFAULT_FRAMES).read(58))
            self.assertEqual(read_arena(frame), FIRST)
            for y in range(320, 340):
                start = (y * WIDTH + 540) * 3
                frame[start:start + 140 * 3] = b"\xff" * (140 * 3)
            self.assertEqual(read_arena(frame), FIRST)
            for y in range(130, 161):
                start = (y * WIDTH + 123) * 3
                frame[start:start + 33 * 3] = bytes(33 * 3)
            self.assertEqual(read_arena(frame).target(), 0)
            self.assertIsNone(read_arena(frame).progress[1])

    def test_limits_and_verification(self):
        self.assertIsNone(LAST.target())
        self.assertIsNone(replace(LAST, enabled=True).target())
        self.assertEqual(replace(FIRST, selected=2).target(), 2)
        self.assertEqual(replace(FIRST, progress=(50, 40, 0)).target(), 1)
        self.assertEqual(replace(FIRST, progress=(60, 50, 36)).target(), 2)
        self.assertTrue(FIRST.verified(Arena(0, (20, 0, 0), True)))
        for wrong in (FIRST, Arena(1, (0, 20, 0), True), Arena(0, (60, 0, 0), False),
                      Arena(0, (2, 0, 0), True), Arena(1, (None, 0, 0), True)):
            self.assertFalse(FIRST.verified(wrong))

    def test_unselected_ring_without_digits_still_targets_second_boss(self):
        with Images(), patch.object(Daily, "arena_open", return_value=True):
            vision = Vision(DEFAULT_FRAMES)
            for number in ("61b", "63b"):
                frame = vision.read(number)
                self.assertEqual(read_arena(frame).progress[1], 10)
                self.assertEqual(preview_action(vision, frame, {"arena_sweep"}).point, BOSSES[1])
            for before, after in (("60a", "61a"), ("63a", "63b")):
                frame = vision.read(before)
                self.assertEqual(preview_action(vision, frame, {"arena_sweep"}).point, SWEEP)
                self.assertTrue(read_arena(frame).verified(read_arena(vision.read(after))))

    def test_obscured_selected_ring_is_not_empty(self):
        with Images():
            frame = bytearray(Vision(DEFAULT_FRAMES).read("60a"))
        for fill in (bytes(3), frame[:3]):
            for y in range(72, 103):
                start = (y * WIDTH + 123) * 3
                frame[start:start + 33 * 3] = fill * 33
            self.assertTrue(arena_page(frame))
            self.assertIsNone(read_arena(frame))

    def test_switch_to_second_boss_with_existing_progress(self):
        with Images():
            vision = Vision(DEFAULT_FRAMES)
            first, second = (read_arena(vision.read(n)) for n in ("61b", "62a"))
        clicks = self.simulate([first, second, "bridge"])
        self.daily.execute_step("arena_sweep", self.daily.arena_screen)
        self.assertEqual(clicks, [BOSSES[1], MAIN])
        self.assertEqual(self.daily.results["arena_sweep"], "已完成")
        self.assertFalse(self.daily.resource_attempted)

    def simulate(self, states):
        d = self.daily
        current = iter(states)
        screen = next(current)
        clicks = []

        def wait(label, *checks, **kwargs):
            for index, check in enumerate(checks):
                if check(screen):
                    return index, screen
            raise RuntimeError("等待" + label + "超时")

        def tap(label, point, check, **kwargs):
            nonlocal screen
            self.assertTrue(check(screen), label)
            clicks.append(point)
            if kwargs.get("spends"):
                d.resource_attempted = True
            screen = next(current)

        d.wait, d.tap = wait, tap
        d.v.page.side_effect = lambda im, name: im == name
        for func, check in (("read_arena", lambda im: im if isinstance(im, Arena) else None),
                            ("arena_page", lambda im: isinstance(im, Arena)),
                            ("arena_result", lambda im: im == "result"),
                            ("arena_unlock", lambda im: im == "unlock")):
            mock = patch("bh3.automation.arena." + func, side_effect=check)
            mock.start()
            self.addCleanup(mock.stop)
        return clicks

    def test_repeat_then_switch_boss_and_stop_at_highest(self):
        a = Arena(0, (20, 0, 0), True)
        b = Arena(0, (49, 0, 0), False)
        c = Arena(1, (51, 49, 0), False)
        clicks = self.simulate([FIRST, "result", a, "result", "unlock", b, replace(b, selected=1, enabled=True),
                                "unlock", c, replace(c, selected=2, enabled=True), "result", LAST, "bridge"])
        self.daily.execute_step("arena_sweep", self.daily.arena_screen)
        self.assertEqual(clicks, [SWEEP, CONFIRM_RESULT, SWEEP, CONFIRM_RESULT, DISMISS_UNLOCK,
                                  BOSSES[1], SWEEP, DISMISS_UNLOCK, BOSSES[2], SWEEP, CONFIRM_RESULT, MAIN])
        self.assertEqual(self.daily.results["arena_sweep"], "已完成")

    def test_mismatch_never_retries(self):
        clicks = self.simulate([FIRST, "result", FIRST])
        with self.assertRaisesRegex(RuntimeError, "本次战场首领进度增加"):
            self.daily.execute_step("arena_sweep", self.daily.arena_screen)
        self.assertEqual(clicks, [SWEEP, CONFIRM_RESULT])
        self.assertEqual(self.daily.results["arena_sweep"], "待核对")

    def test_lingering_result_reconfirms_only_the_dialog(self):
        after = Arena(0, (30, 0, 0), False)
        clicks = self.simulate([FIRST, "result", "result", after, "bridge"])
        self.daily.execute_step("arena_sweep", self.daily.arena_screen)
        self.assertEqual(clicks, [SWEEP, CONFIRM_RESULT, CONFIRM_RESULT, MAIN])
        self.assertEqual(self.daily.results["arena_sweep"], "已完成")

    def test_result_and_unlock_in_either_order_allow_one_reconfirmation(self):
        for screens, expected in (
            (["unlock", "result", "result"], [DISMISS_UNLOCK, CONFIRM_RESULT, CONFIRM_RESULT]),
            (["result", "result", "unlock"], [CONFIRM_RESULT, CONFIRM_RESULT, DISMISS_UNLOCK]),
            (["result", "unlock", "result"], [CONFIRM_RESULT, DISMISS_UNLOCK, CONFIRM_RESULT]),
        ):
            with self.subTest(screens=screens):
                clicks = self.simulate([*screens, LAST])
                self.daily.arena_feedback()
                self.assertEqual(clicks, expected)

    def test_result_stuck_after_reconfirmation_stops_without_spending_again(self):
        clicks = self.simulate([FIRST, "result", "result", "result"])
        with self.assertRaisesRegex(RuntimeError, "记忆战场减负结果"):
            self.daily.execute_step("arena_sweep", self.daily.arena_screen)
        self.assertEqual(clicks, [SWEEP, CONFIRM_RESULT, CONFIRM_RESULT])
        self.assertEqual(self.daily.results["arena_sweep"], "待核对")

    def test_disabled_sweep_completes_without_spending(self):
        clicks = self.simulate([replace(FIRST, enabled=False), "bridge"])
        self.daily.execute_step("arena_sweep", self.daily.arena_screen)
        self.assertEqual(clicks, [MAIN])
        self.assertEqual(self.daily.results["arena_sweep"], "已完成")
        self.assertFalse(self.daily.resource_attempted)

    def test_disabled_after_progress_returns_without_retry(self):
        after = Arena(0, (20, 0, 0), False)
        clicks = self.simulate([FIRST, "result", after, "bridge"])
        self.daily.execute_step("arena_sweep", self.daily.arena_screen)
        self.assertEqual(clicks, [SWEEP, CONFIRM_RESULT, MAIN])
        self.assertEqual(self.daily.results["arena_sweep"], "已完成")

    def test_gray_at_limit_switches_boss_then_gray_below_limit_finishes_today(self):
        with Images():
            vision = Vision(DEFAULT_FRAMES)
            first, second, exhausted = (read_arena(vision.read(n)) for n in ("61a", 62, "62a"))
        clicks = self.simulate([first, second, "result", exhausted, "bridge"])
        d = self.daily
        d.execute_step("arena_sweep", d.arena_screen)
        self.assertEqual(clicks, [BOSSES[1], SWEEP, CONFIRM_RESULT, MAIN])
        self.assertEqual(d.results["arena_sweep"], "已完成")

        # 单跑战场不关游戏，只有完整日常通过且回到舰桥才关闭。
        d.args.run, d.args.resume = True, False
        d.stage = "返回舰桥"
        d.window = Mock()
        d.check_stop = Mock()
        d.read = Mock(return_value="bridge")
        d.close_after_full_run()
        d.window.close_game.assert_not_called()
        d.args.steps = list(STEP_BY_KEY)
        d.results.update(dict.fromkeys(STEP_BY_KEY.keys() - {"arena_sweep"}, "已完成"))
        d.close_after_full_run()
        d.window.close_game.assert_called_once_with()

    def test_highest_difficulty_never_clicks_even_when_lit(self):
        clicks = self.simulate([replace(LAST, enabled=True), "bridge"])
        self.daily.execute_step("arena_sweep", self.daily.arena_screen)
        self.assertEqual(clicks, [MAIN])
        self.assertFalse(self.daily.resource_attempted)

    def run_frames(self, frames, *, materials=False):
        d = self.daily
        if materials:
            d.selected |= {"material_sweep"}
        clicks = []
        with Images(), patch("bh3.automation.interaction.time") as clock:
            d.v = Vision(DEFAULT_FRAMES)
            sequence = iter(d.v.read(n) for n in frames)
            d.window = Mock()
            d.window.capture.return_value = next(sequence)

            def advance(point, **kwargs):
                clicks.append(point)
                d.window.capture.return_value = next(sequence)

            def sleep(seconds):
                clock.monotonic.return_value += seconds

            d.window.click.side_effect = advance
            d.check_stop = Mock()
            clock.monotonic.return_value = 0
            clock.sleep.side_effect = sleep
            d.run()
            self.assertIsNone(next(sequence, None))
        return clicks

    def test_recommended_arena_goes_straight_to_bosses(self):
        self.assertEqual(self.run_frames([55, 56, 64, 55]), [(626, 179), (339, 297), MAIN])
        self.assertEqual(self.daily.results["arena_sweep"], "已完成")

    def test_challenge_fallback_then_materials_from_remembered_tab(self):
        clicks = self.run_frames([55, "57a", "57b", 62, 59, "62a", 55, "57b", "57a", 73, 55], materials=True)
        self.assertEqual(clicks, [(626, 179), (387, 56), (237, 205), SWEEP, CONFIRM_RESULT, MAIN,
                                  (626, 179), (197, 55), (129, 310), MAIN])
        self.assertEqual(self.daily.results, {"arena_sweep": "已完成", "material_sweep": "已跳过"})

    def test_starts_on_challenge_when_only_arena_selected(self):
        self.assertEqual(self.run_frames(["57b", 64, 55]), [(237, 205), MAIN])
        self.assertEqual(self.daily.results["arena_sweep"], "已完成")

    def test_missing_challenge_tab_reports_failure(self):
        self.assertEqual(self.run_frames([55, 66, 55]), [(626, 179), (108, 21)])
        self.assertEqual(self.daily.results["arena_sweep"], "失败")
        self.assertFalse(self.daily.resource_attempted)

    def test_missing_challenge_title_never_clicks_another_card(self):
        with patch("bh3.automation.arena.challenge_arena_card", return_value=None):
            self.assertEqual(self.run_frames([55, "57a", "57b", 55]), [(626, 179), (387, 56), (108, 21)])
        self.assertEqual(self.daily.results["arena_sweep"], "失败")
        self.assertFalse(self.daily.resource_attempted)

    def test_challenge_requires_unique_title_and_selected_task(self):
        with Images():
            vision = Vision(DEFAULT_FRAMES)
            frame = bytearray(vision.read("57b"))
            when = self.daily.args.replay_time
            self.assertEqual(preview_action(vision, frame, {"material_sweep"}, replay_time=when).point, (197, 55))
            self.assertIsNone(preview_action(vision, frame, {"month"}, replay_time=when).point)
            # 用原图标题重复、遮挡来验证拒绝歧义和缺失的输入。
            for y in range(314, 330):
                start = (y * WIDTH + 179) * 3
                other = start + 137 * 3
                frame[other:other + 156] = frame[start:start + 156]
            self.assertIsNone(challenge_arena_card(frame))
            for y in range(314, 330):
                start = (y * WIDTH + 179) * 3
                frame[start:start + 156] = bytes(156)
            self.assertEqual(challenge_arena_card(frame), (374, 205))
            for y in range(314, 330):
                start = (y * WIDTH + 316) * 3
                frame[start:start + 156] = bytes(156)
            self.assertIsNone(challenge_arena_card(frame))

    def test_debug_cancel_does_not_spend(self):
        d = self.daily
        d.single_step = True
        d.wait_key = Mock(return_value=F9)
        clicks = self.simulate([FIRST, "bridge"])
        d.execute_step("arena_sweep", d.arena_screen)
        self.assertEqual(clicks, [MAIN])
        self.assertEqual(d.results["arena_sweep"], "已跳过")
        self.assertFalse(d.resource_attempted)

    def test_other_pages_do_not_match(self):
        with Images():
            vision = Vision(DEFAULT_FRAMES)
            for n in vision.files.keys() - set(range(58, 65)) - ARENA_BRANCHES:
                image = vision.read(n)
                self.assertFalse(arena_page(image) or arena_result(image) or arena_unlock(image), n)
                self.assertEqual(vision.page(image, "challenge"), n == "57b", n)
                if n in (65, 66, 67):
                    self.assertIsNone(arena_card(image))

    def test_marked_frames(self):
        with Images(), patch.object(Daily, "arena_open", return_value=True):
            vision = Vision(DEFAULT_FRAMES)
            for n, target in ((56, (339, 297)), (57, (550, 297)), ("61a", BOSSES[1]), ("62a", MAIN)):
                self.assertEqual(preview_action(vision, vision.read(n), {"arena_sweep"}).point, target)
            frames = [vision.read(n) for n in range(58, 65)]
            pages = [read_arena(frames[i]) for i in (0, 2, 4, 5, 6)]
            self.assertEqual(pages[0], FIRST)
            self.assertEqual([page.target() for page in pages], [0, 0, 1, 2, None])
            self.assertEqual(pages[-1], LAST)
            for before, after in zip(pages, pages[1:]):
                self.assertTrue(before.verified(after))
            for frame, point in zip(frames, (SWEEP, CONFIRM_RESULT, SWEEP, DISMISS_UNLOCK, SWEEP, SWEEP, MAIN)):
                self.assertEqual(preview_action(vision, frame, {"arena_sweep"}).point, point)
                self.assertIsNone(preview_action(vision, frame, {"material_sweep"}).point)
