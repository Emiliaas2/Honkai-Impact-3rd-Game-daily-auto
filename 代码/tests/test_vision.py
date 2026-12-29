"""模板装载、颜色差与文字轮廓的边界条件。"""

import unittest
from unittest.mock import patch

from bh3.automation.targets import TIER_OFFSETS
from bh3.automation.vision import REGIONS, Pattern, Vision, tab_ink
from bh3.paths import DEFAULT_FRAMES
from bh3.windows.win32 import WIDTH, Images


class VisionTests(unittest.TestCase):
    def test_contribution_top_reward_and_four_lower_checks(self):
        with Images():
            vision = Vision(DEFAULT_FRAMES)
            ready, done = vision.read("28a"), vision.read(31)
        for i, offset in enumerate(TIER_OFFSETS):
            with self.subTest(offset=offset):
                self.assertTrue(vision.tier_reached(ready, offset))
                self.assertEqual(vision.tier_done(ready, offset), i != 0)
                self.assertEqual(vision.tier_available(ready, offset), i == 0)
                self.assertTrue(vision.tier_reached(done, offset))
                self.assertTrue(vision.tier_done(done, offset))
                self.assertFalse(vision.tier_available(done, offset))

    def test_top_reward_requires_contribution_title_progress_and_bright_crystal(self):
        with Images():
            vision = Vision(DEFAULT_FRAMES)
            ready, done = vision.read("28a"), vision.read(31)
        top = TIER_OFFSETS[0]
        for state, source in (("contribution", ready), ("tier_top_reached", ready),
                              ("tier_top_ready", ready), ("tier_top_done", done)):
            with self.subTest(occluded=state):
                frame = bytearray(source)
                _, x, y, width, height, _ = REGIONS[state]
                for row in range(y, y + height):
                    start = (row * WIDTH + x) * 3
                    frame[start:start + width * 3] = bytes(width * 3)
                self.assertFalse(vision.tier_available(frame, top))
                self.assertFalse(vision.tier_done(frame, top))

    def test_shared_frames_are_decoded_once_including_non_adjacent_regions(self):
        with Images(), patch.object(Images, "from_file", wraps=Images.from_file) as read:
            vision = Vision(DEFAULT_FRAMES)
        self.assertCountEqual([call.args[1] for call in read.call_args_list], {r[0] for r in REGIONS.values()})
        self.assertEqual(list(vision.patterns), list(REGIONS))
        self.assertTrue(all(isinstance(pattern, Pattern) for pattern in vision.patterns.values()))

    def test_quick_match_accepts_limit_but_diagnostics_find_best_offset(self):
        # 左上角的单行模板，只允许原位、向右和向下偏移。
        row = WIDTH * 3
        pattern = Pattern(bytes(row * 3), (1, 0, 0, 42, 1, 10))
        frame = bytearray([11]) * (row * 3)
        self.assertFalse(pattern.matches(frame))
        self.assertEqual(pattern.error(frame), 11)
        frame[:row] = bytes([10]) * row
        frame[2 * row:] = bytes([3]) * row
        self.assertEqual(pattern.error(frame, quick=True), 10)
        self.assertEqual(pattern.error(frame), 3)
        self.assertFalse(pattern.matches(frame, dx=WIDTH))
        self.assertEqual(pattern.error(frame, dx=WIDTH), float("inf"))

    def test_tab_ink_uses_shifted_edges_and_inclusive_contrast_threshold(self):
        # 上下边缘是同一背景。中间一行的三点色差为 80、43 和 44，阈值为 44。
        frame = bytearray(WIDTH * 5 * 3)
        for y in (1, 3):
            start = (y * WIDTH + 4) * 3
            frame[start:start + 9] = bytes((10, 20, 30)) * 3
        start = (2 * WIDTH + 4) * 3
        frame[start:start + 9] = bytes((90, 20, 30, 10, 63, 30, 10, 20, 74))
        self.assertEqual(tab_ink(frame, (3, 2, 3, 3), dx=1, dy=-1), {3, 5})
        self.assertEqual(tab_ink(frame, (10, 1, 3, 3)), set())


if __name__ == "__main__":
    unittest.main()
