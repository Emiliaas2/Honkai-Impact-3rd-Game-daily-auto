"""记忆战场的局部字形、选中框和进度环，坐标基于 680×382。"""

from dataclasses import dataclass
from math import cos, sin, tau

from bh3.windows.win32 import WIDTH

from .digits import columns, recognize
from .vision import yellow


# 从推荐卡片、今日剩余、挑战进度和难度开启提示提取的逐列掩码。
CARD = (
    16383, 14271, 12339, 15359, 15359, 12339, 14131, 14259, 14259, 14211, 12679, 16383,
    16319, 16271, 12291, 16335, 12767, 12535, 14135, 14231, 14279, 13287, 12799, 16383,
    12415, 12927, 15107, 12911, 12399, 15327, 14595, 14351, 12891, 14087, 15359, 16383,
    15311, 14339, 14815, 14783, 15387, 13075, 12419, 13859, 14259, 12351, 16383, 16383,
)
REMAINING = (
    16, 144, 136, 140, 150, 1190, 1668, 392, 144, 16, 0, 0, 0, 2046, 1126, 1090,
    1090, 1090, 1126, 1638, 2044, 0, 0, 0, 746, 394, 2046, 266, 746, 0, 64, 1024,
    2046, 0, 0, 1040, 664, 152, 1172, 1266, 2034, 148, 152, 664, 1040,
)
RESULT = (
    0, 2048, 3968, 248, 2206, 2312, 1944, 496, 56, 3840, 2288, 3230, 16, 0, 3840, 1152,
    64, 3324, 1932, 1032, 1024, 2032, 3518, 2192, 1104, 20, 2048, 1024, 4064, 2148, 2052,
    2688, 2504, 2300, 2060, 3016, 2296, 78, 8, 2048, 768, 240, 284, 2836, 3956, 3420,
    3348, 3862, 2932, 316, 20, 4,
)
UNLOCK = (
    124, 7292, 8176, 4728, 4684, 8136, 5112, 4700, 72, 8, 6144, 1792, 240, 4156, 5636,
    7796, 2172, 6148, 6662, 5670, 4732, 60, 4, 4100, 4352, 3984, 504, 4510, 6400, 3352,
    944, 240, 7182, 5056, 4604, 2352, 16, 4096, 7936, 2432, 2240, 6396, 3998, 2056, 3088,
    3616, 8184, 4926, 6544, 1236, 20, 0, 7168, 8128, 4324, 4164, 4164, 4164, 4164, 4164,
    4164, 6212, 3196, 60, 0, 4096, 4224,
)

# 右下角斜体数字，缺少的字形由同页积分、排名和结算进度补充。
ATTEMPTS = {
    "0": [(784, 8184, 7676, 6188, 6668, 8188, 4092, 32), (784, 8184, 7676, 6156, 6940, 8188, 3576)],
    "1": [(24, 536, 8188, 8188, 1124), (24, 536, 8188, 8188, 96)],
    "2": [(4112, 7740, 7982, 7558, 6620, 6396, 40), (16, 6680, 7742, 7942, 6622, 6396, 6268),
          (6168, 7740, 7982, 7558, 6364, 6268, 32)],
    "3": [(512, 3592, 7694, 6150, 6342, 8188, 4092, 32), (2568, 7692, 7182, 6342, 7164, 4092, 1064),
          (512, 7692, 7182, 6214, 7166, 4092, 1468)],
    "4": [(512, 1920, 1776, 1596, 7964, 8188, 3820, 1024), (512, 1920, 1272, 1084, 8092, 8188, 3180)],
    "5": [(3610, 7806, 7278, 6182, 8166, 4068, 1220), (7704, 7420, 6252, 4204, 8172, 4044, 1024)],
    "6": [(512, 4088, 8190, 6374, 6854, 8140, 4044), (512, 4088, 8190, 7398, 6342, 8140, 4044, 1024)],
    "7": [(4, 6, 8070, 8070, 4094, 126, 62), (6, 6, 8062, 2046, 126, 14)],
    "8": [(3992, 8190, 7406, 6246, 8190, 4092, 1064), (512, 3996, 8190, 7398, 6374, 8188, 4092, 1056)],
    "9": [(2136, 7422, 7406, 6342, 8158, 4092, 1248), (3320, 7422, 6374, 6854, 8188, 4092, 96)],
}


def _matches(image, mask, x, y, height, threshold, limit):
    for dy in (0, -1, 1):
        for dx in (0, -1, 1):
            line = columns(image, x + dx, y + dy, len(mask), height, threshold=threshold)
            if sum((a ^ b).bit_count() for a, b in zip(mask, line)) <= limit:
                return True
    return False


def arena_card(image):
    matches = [(x + 95, 297) for x in (33, 244, 455)
               if _matches(image, CARD, x, 331, 14, 142, 100)]
    return matches[0] if len(matches) == 1 else None


def arena_result(image):
    return (yellow(image, (294, 280)) and yellow(image, (386, 280))
            and _matches(image, RESULT, 438, 169, 14, 90, 110))


def arena_unlock(image):
    return _matches(image, UNLOCK, 304, 203, 14, 90, 140)


def arena_page(image):
    # 单位数时整段文字会右移。次数耗尽时不依赖「战斗开始」的颜色。
    return (yellow(image, (122, 18)) and yellow(image, (31, 18))
            and any(_matches(image, REMAINING, x, 324, 12, 150, 95) for x in (545, 548, 551)))


def attempts_left(image):
    line = columns(image, 640, 322, 24, 14, True, threshold=185)
    ink = [i for i, col in enumerate(line) if col]
    if not ink or not 18 <= ink[-1] <= 21 or any(b - a > 3 for a, b in zip(ink, ink[1:])):
        return None
    text = recognize(line, ATTEMPTS)
    if not text or len(text) > 2 or (len(text) == 2 and text.startswith("0")):
        return None
    return int(text)


def _rgb(image, x, y):
    i = (y * WIDTH + x) * 3
    return image[i:i + 3][::-1]


def _cyan(rgb):
    r, g, b = rgb
    return r < 130 and g > 170 and b > 210


# 左侧三张卡片的分母。选中框会使进度环变大并向右移动约两像素。
DENOMINATORS = {
    6: ((0, 256, 960, 124, 22, 256, 1020, 1788, 1900, 1004, 704, 0),
        (256, 960, 764, 60, 0, 488, 1020, 868, 1004, 704, 0, 0),
        (256, 960, 124, 22, 0, 508, 1020, 822, 1004, 228, 0, 0),
        (0, 256, 1984, 764, 28, 256, 1000, 1788, 1644, 1996, 728, 0)),
    5: ((0, 896, 744, 60, 0, 264, 1916, 1596, 2028, 736, 0, 0),
        (0, 1280, 1984, 760, 60, 0, 1896, 1656, 1144, 2024, 1984, 0),
        (256, 960, 764, 60, 256, 812, 1660, 1852, 1004, 736, 0, 0)),
}


def _progress(image, row, active):
    x, y = (140 if active else 138), (87, 145, 203)[row]
    line = columns(image, x - 1, y - 6, 12, 12, True, threshold=170)
    error, total = min((sum((a ^ b).bit_count() for a, b in zip(line, glyph)), n)
                       for n, variants in DENOMINATORS.items() for glyph in variants)
    if error > 13:
        return None
    # 从十二点顺时针采样。每格至少十个点，拒绝动画中或被遮挡的非连续进度。
    radius = 13 if active else 12.4
    arc = []
    for i in range(60):
        angle = tau * i / 60
        r, g, b = _rgb(image, round(x + radius * sin(angle)), round(y - radius * cos(angle)))
        arc.append(r > 150 and g > 110 and b < 110)
    done = round(sum(arc) * total / 60)
    if sum(lit != (i < 60 * done / total) for i, lit in enumerate(arc)) > 3:
        return None
    return done, total


@dataclass(frozen=True)
class Arena:
    left: int
    selected: int
    progress: tuple[tuple[int, int], ...]
    enabled: bool

    def target(self):
        if self.left:
            for row, (done, total) in enumerate(self.progress):
                if done < total - 1:
                    return row
        return None

    def verified(self, after):
        row = self.selected
        spent = self.left - after.left
        done, total = self.progress[row]
        expected = list(self.progress)
        expected[row] = done + spent, total
        return 0 < spent < total - done and after.progress == tuple(expected)


def read_arena(image):
    if not arena_page(image):
        return None
    selected = [i for i, y in enumerate((50, 108, 166))
                if sum(_cyan(_rgb(image, x, y)) for x in range(25, 101, 5)) >= 12]
    left = attempts_left(image)
    if len(selected) != 1 or left is None:
        return None
    row = selected[0]
    progress = tuple(_progress(image, i, i == row) for i in range(3))
    if None in progress:
        return None
    colors = [_rgb(image, x, 349) for x in (458, 471, 490, 502, 520)]
    enabled = sum(map(_cyan, colors)) >= 4
    if not enabled and sum(125 <= min(c) and max(c) < 190 and max(c) - min(c) < 15 for c in colors) < 4:
        return None
    return Arena(left, row, progress, enabled)
