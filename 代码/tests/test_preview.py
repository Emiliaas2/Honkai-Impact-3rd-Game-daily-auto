"""在单张图片上验证任务顺序、点击保护及补充样本。"""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from bh3.automation.interaction import Interaction
from bh3.automation.preview import preview_action
from bh3.automation.regression import check_samples
from bh3.automation.steps import STEP_BY_KEY
from bh3.automation.vision import FULL_GOLD_MASK
from bh3.automation.vision import BENEFIT_CLAIMS, SIGN_REWARD_CONFIRM, SIGN_TITLE_SEARCH_RADIUS, Vision
from bh3.paths import DEFAULT_FRAMES
from bh3.windows.win32 import WIDTH, Images


class PreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        images = Images()
        images.__enter__()
        cls.addClassCleanup(images.__exit__, None, None, None)
        cls.vision = Vision(DEFAULT_FRAMES)

    def test_selected_route(self):
        for number, keys, point in (
            (7, {"early_tasks", "fleet_pool"}, (34, 63)),
            (7, {"fleet_pool", "home_gold"}, (458, 347)),
            (7, {"home_gold", "material_sweep"}, (573, 347)),
            (7, {"material_sweep", "daily_rewards"}, (626, 179)),
            (7, {"sign", "month"}, None),
            (14, {"fleet_contribution"}, (499, 353)),
            (14, {"fleet_contribution", "fleet_pool"}, (266, 353)),
            (15, {"fleet_pool"}, (636, 123)),
            (15, {"commissions", "fleet_pool"}, None),  # 次数已遮挡
            (30, {"work_dispatch"}, (514, 354)),
            (31, {"work_dispatch"}, (514, 354)),
            (37, {"work_dispatch"}, (514, 354)),
            (30, {"home_gold", "work_dispatch"}, (190, 75)),
            (31, {"home_gold", "expedition_rewards"}, (430, 354)),
            (31, {"home_gold"}, (31, 18)),
            (38, {"work_rewards"}, (625, 361)),
            (40, {"work_dispatch"}, None),  # 饭团余额已遮挡
            (40, {"work_rewards"}, (31, 18)),
            (42, {"work_dispatch"}, (242, 329)),
            (42, {"work_rewards"}, None),
            (47, {"material_sweep"}, (612, 351)),  # 体力栏遮挡不影响减负
            (47, {"daily_rewards"}, None),
            (54, {"early_tasks"}, (122, 18)),
            (54, {"daily_rewards"}, (646, 339)),
            (57, {"early_tasks"}, (74, 72)),
            (3, {"month"}, None),
            (34, {"expedition_dispatch"}, None),
        ):
            with self.subTest(number=number, keys=keys):
                action = preview_action(self.vision, self.vision.read(number), keys)
                self.assertEqual(action.point, point, action.label)

    def test_full_gold_needs_red_background_and_coin_outline(self):
        image = bytearray(self.vision.read(31))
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
        self.assertFalse(self.vision.page(self.vision.read(5), "sign_reward"))

    def test_tasks_confirmation_with_occluded_button_center(self):
        image = bytearray(self.vision.read(53))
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
            for n in (*range(1, 59), 68):
                action = preview_action(self.vision, self.vision.read(n), set(STEP_BY_KEY))
                self.assertTrue(action.label)

    def test_supplemental_samples(self):
        self.assertEqual(check_samples(self.vision, DEFAULT_FRAMES / "补充样本"), [])

    def test_missing_supplement_is_an_error(self):
        with TemporaryDirectory() as folder, self.assertRaisesRegex(RuntimeError, "59"):
            check_samples(self.vision, Path(folder))
