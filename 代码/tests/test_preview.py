"""在单张图片上验证任务顺序、点击保护及补充样本。"""

import struct
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import main
from bh3.automation.interaction import Interaction
from bh3.automation.preview import Action, preview_action
from bh3.automation.regression import ACTION_FRAMES, TASK_BY_FRAME, check_samples
from bh3.automation.steps import STEP_BY_KEY
from bh3.automation.vision import FULL_GOLD_MASK
from bh3.automation.vision import BENEFIT_CLAIMS, SIGN_REWARD_CONFIRM, SIGN_TITLE_SEARCH_RADIUS, Vision
from bh3.paths import DEFAULT_FRAMES
from bh3.windows.win32 import HEIGHT, WIDTH, Images


class PreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        images = Images()
        images.__enter__()
        cls.addClassCleanup(images.__exit__, None, None, None)
        cls.vision = Vision(DEFAULT_FRAMES)

    def test_selected_route(self):
        for number, keys, point in (
            (10, {"early_tasks", "fleet_pool"}, (34, 63)),
            (10, {"fleet_pool", "home_gold"}, (458, 347)),
            (10, {"home_gold", "material_sweep"}, (573, 347)),
            (10, {"material_sweep", "daily_rewards"}, (626, 179)),
            (10, {"sign", "month"}, None),
            (15, {"fleet_contribution"}, (499, 353)),
            (15, {"fleet_contribution", "fleet_pool"}, (266, 353)),
            (16, {"fleet_pool"}, (636, 123)),
            (16, {"commissions", "fleet_pool"}, None),  # 次数已遮挡
            (33, {"work_dispatch"}, (514, 354)),
            (35, {"work_dispatch"}, (514, 354)),
            (43, {"work_dispatch"}, (514, 354)),
            (33, {"home_gold", "work_dispatch"}, (190, 75)),
            (35, {"home_gold", "expedition_rewards"}, (430, 354)),
            (35, {"home_gold"}, (31, 18)),
            (44, {"work_rewards"}, (625, 361)),
            (46, {"work_dispatch"}, (534, 361)),
            (47, {"work_dispatch"}, (534, 361)),
            (48, {"work_dispatch"}, (433, 329)),
            (49, {"work_dispatch"}, (433, 329)),
            (49, {"work_rewards"}, None),
            (46, {"work_rewards"}, (31, 18)),
            (50, {"work_dispatch"}, (242, 329)),
            (50, {"work_rewards"}, None),
            (68, {"material_sweep"}, (612, 351)),  # 体力栏遮挡不影响减负
            (68, {"daily_rewards"}, None),
            (77, {"early_tasks"}, (122, 18)),
            (77, {"daily_rewards"}, (646, 339)),
            (11, {"early_tasks"}, (74, 72)),
            (3, {"month"}, None),
            (5, {"month"}, (396, 350)),
            (6, {"month"}, (340, 289)),
            ("06a", {"month"}, (643, 274)),
            ("06a", {"home_gold"}, None),
            ("06b", {"month"}, (340, 289)),
            ("06b", {"home_gold"}, None),
            (38, {"expedition_dispatch"}, (616, 353)),
            (39, {"expedition_dispatch"}, (616, 353)),
            ("40a", {"expedition_dispatch"}, (446, 336)),
            (42, {"expedition_dispatch"}, (31, 18)),
            ("42a", {"expedition_dispatch"}, None),
        ):
            with self.subTest(number=number, keys=keys):
                action = preview_action(self.vision, self.vision.read(number), keys)
                self.assertEqual(action.point, point, action.label)

    def test_full_gold_needs_red_background_and_coin_outline(self):
        image = bytearray(self.vision.read(35))
        keys = {"home_gold", "expedition_rewards"}
        for color, point in ((bytes((80, 60, 30)), (430, 354)), (bytes((35, 48, 176)), (190, 75))):
            for y, mask in enumerate(FULL_GOLD_MASK, 65):
                for col in range(25):
                    offset = (y * WIDTH + 178 + col) * 3
                    image[offset:offset + 3] = bytes((220, 220, 220)) if mask & (1 << col) else color
            self.assertEqual(preview_action(self.vision, image, keys).point, point)

    def test_sign_with_two_digit_day_count(self):
        original = self.vision.read(2)
        image = bytearray(original)
        x, y, width, height = self.vision.sign_header_box
        for row in range(y, y + height):
            start = ((row * WIDTH) + x - 3) * 3
            end = start + width * 3
            # 模拟标题向左移动半个数字宽度及像素插值。
            image[start:end] = bytes((a + b) // 2 for a, b in
                                     zip(original[start + 6:end + 6], original[start + 9:end + 9]))
        self.assertFalse(self.vision.has(image, "sign_header"))
        self.assertEqual(preview_action(self.vision, image, {"sign"}).point, BENEFIT_CLAIMS["sign"])
        for row in range(y, y + height):
            start = ((row * WIDTH) + x - 3) * 3
            image[start:start + width * 3] = bytes(width * 3)
        self.assertFalse(self.vision.page(image, "sign"))

    def test_sign_title_moves_as_month_and_day_count_change(self):
        original = self.vision.read(2)
        x, y, width, height = self.vision.sign_header_box
        radius = SIGN_TITLE_SEARCH_RADIUS
        for offset in range(-radius, radius + 1):
            with self.subTest(offset=offset):
                image = bytearray(original)
                for row in range(y, y + height):
                    start = (row * WIDTH + x - radius) * 3
                    end = start + (width + 2 * radius) * 3
                    source = (row * WIDTH + x) * 3
                    target = source + offset * 3
                    image[start:end] = bytes(end - start)
                    image[target:target + width * 3] = original[source:source + width * 3]
                self.assertTrue(self.vision.page(image, "sign"))
                self.assertEqual(self.vision.benefit_state(image, "sign"), "claim")
                if offset == -1:  # 实机「11」的偏移无法通过原颜色模板。
                    self.assertFalse(self.vision.has(image, "sign_header"))

    def test_sign_confirmation_ignores_message_and_reward_contents(self):
        image = bytearray(self.vision.read(3))
        # 清空弹窗正文，保留「领取签到奖励」标题和确认按钮。
        for row in range(115, 247):
            start = (row * WIDTH + 160) * 3
            image[start:start + 360 * 3] = bytes(360 * 3)
        self.assertEqual(preview_action(self.vision, image, {"sign"}).point, SIGN_REWARD_CONFIRM)
        x, y = SIGN_REWARD_CONFIRM
        for row in range(y - 16, y + 17):
            start = (row * WIDTH + x - 48) * 3
            image[start:start + 96 * 3] = bytes(96 * 3)
        self.assertFalse(self.vision.page(image, "sign_reward"))
        self.assertFalse(self.vision.page(self.vision.read(6), "sign_reward"))

    def test_month_bonus_requires_days_hint_and_amount(self):
        bonus = self.vision.read("06a")
        for n in self.vision.files:
            self.assertEqual(self.vision.page(self.vision.read(n), "month_bonus"), n == "06a", n)
        for x, y, w, h in ((136, 294, 7, 12), (326, 347, 142, 18), (626, 294, 40, 18)):
            frame = bytearray(bonus)
            for row in range(y, y + h):
                offset = (row * WIDTH + x) * 3
                frame[offset:offset + w * 3] = bytes(w * 3)
            self.assertFalse(self.vision.page(frame, "month_bonus"))

    def test_month_reward_requires_matching_title_and_amount(self):
        for n in self.vision.files:
            image = self.vision.read(n)
            self.assertEqual(self.vision.page(image, "month_reward"), n == 6, n)
            self.assertEqual(self.vision.page(image, "month_bonus_reward"), n == "06b", n)
        daily, bonus = self.vision.read(6), self.vision.read("06b")
        for x, y, w, h in ((303, 72, 73, 22), (324, 201, 33, 17)):
            mixed = bytearray(bonus)
            for row in range(y, y + h):
                start = (row * WIDTH + x) * 3
                mixed[start:start + w * 3] = daily[start:start + w * 3]
            self.assertFalse(self.vision.page(mixed, "month_reward"))
            self.assertFalse(self.vision.page(mixed, "month_bonus_reward"))

    def test_tasks_confirmation_with_occluded_button_center(self):
        image = bytearray(self.vision.read(76))
        for row in range(284, 297):
            start = (row * WIDTH + 294) * 3
            image[start:start + 93 * 3] = bytes((52, 222, 255)) * 93
            center = (row * WIDTH + 330) * 3
            image[center:center + 21 * 3] = bytes(21 * 3)
        self.assertEqual(preview_action(self.vision, image, {"early_tasks"}).point, (340, 290))
        self.assertIsNone(preview_action(self.vision, image, {"sign"}).point)

    def test_preview_never_uses_real_input_or_capture(self):
        with patch.object(Interaction, "tap", side_effect=AssertionError("实机点击")), \
                patch.object(Interaction, "read", side_effect=AssertionError("实机截图")), \
                patch.object(Interaction, "wait_key", side_effect=AssertionError("等待按键")):
            for n in self.vision.files:
                action = preview_action(self.vision, self.vision.read(n), set(STEP_BY_KEY))
                self.assertTrue(action.label)

    def test_frame_inventory_and_action_coverage(self):
        self.assertEqual(main.FIXTURES.keys(), self.vision.files.keys())
        self.assertEqual(ACTION_FRAMES.keys(), STEP_BY_KEY.keys())
        self.assertEqual(sum(map(len, ACTION_FRAMES.values())), len(TASK_BY_FRAME))
        self.assertLessEqual(TASK_BY_FRAME.keys(), main.FIXTURES.keys())
        for number, path in self.vision.files.items():
            with self.subTest(number=number), path.open("rb") as stream:
                self.assertTrue(path.name.startswith(str(number).zfill(2) + " "))
                self.assertEqual(stream.read(8), b"\x89PNG\r\n\x1a\n")
                stream.seek(16)
                self.assertEqual(struct.unpack(">II", stream.read(8)), (WIDTH, HEIGHT))

    def test_missing_readings_or_button_edges_never_authorize_spending(self):
        for task, numbers in (("commissions", (16, 17, 21)), ("expedition_dispatch", (40,)),
                              ("material_sweep", (70,))):
            for number in numbers:
                with self.subTest(number=number):
                    result = preview_action(self.vision, self.vision.read(number), {task})
                    self.assertIsNone(result.point, result.label)

    @patch("builtins.print")
    def test_offline_checks_actions_and_samples_even_on_monday(self, output):
        args = SimpleNamespace(preview_frames=None, check_frames=True)
        with patch("bh3.automation.arena.datetime") as clock:
            clock.now.return_value.weekday.return_value = 0
            main.offline(args, self.vision)
            clock.now.assert_not_called()
        output.assert_called_with(f"已验证 {len(main.FIXTURES)} 张关键帧，其中 {len(TASK_BY_FRAME)} 张已核对下一步操作")

    @patch("builtins.print")
    def test_offline_rejects_wrong_click_on_recognized_page(self, output):
        args = SimpleNamespace(preview_frames=None, check_frames=True)
        with patch.dict(main.FIXTURES, {"61b": main.FIXTURES["61b"]}, clear=True), \
                patch("main.sample_action", return_value=Action("误选第三位", (85, 193))), \
                self.assertRaisesRegex(RuntimeError, "61b"):
            main.offline(args, self.vision)
        self.assertIn("(85, 135)", output.call_args.args[0])
        self.assertIn("(85, 193)", output.call_args.args[0])

    def test_missing_supplement_is_an_error(self):
        with patch.dict(self.vision.files), self.assertRaisesRegex(FileNotFoundError, "04"):
            del self.vision.files[4]
            check_samples(self.vision)
