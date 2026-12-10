"""远征页的两个数字计数器。只依赖 680×382 的 BGR 画面。"""

from dataclasses import dataclass
from functools import lru_cache

from bh3.windows.win32 import WIDTH


# 从远征页面样本提取的白字掩码，每个整数是一列，最低位为最上面的像素。
# 同一数字保留不同亚像素位置的字形。体力为斜体，额度为直体。
# 额度样本中未出现 9，使用 6 旋转 180 度的字形。
STAMINA = {
    "/": [(640, 992, 382, 31), (960, 1012, 382, 31), (640, 992, 1022, 63, 11)],
    "0": [
        (484, 1022, 1918, 1671, 1022, 1022, 24),
        (228, 1022, 1854, 1543, 1014, 1022, 24),
        (1022, 2046, 1802, 2022, 1022, 312),
        (448, 1022, 1918, 1802, 2038, 1022, 280),
        (1020, 2046, 1802, 1734, 1022, 312),
        (1012, 1022, 1818, 1735, 1022, 380),
        (484, 1022, 1854, 1671, 1022, 1020, 8),
        (484, 1022, 1854, 1671, 1022, 1022, 8),
    ],
    "1": [(4, 142, 2046, 1022, 8), (4, 206, 2046, 1022, 8)],
    "2": [
        (1934, 1998, 2023, 1654, 574, 8),
        (4, 1934, 1998, 1895, 1662, 542, 8),
        (1548, 1934, 1998, 1910, 1598, 24),
        (516, 1934, 1998, 1894, 1598, 536),
        (1934, 1998, 2023, 1654, 574, 136),
        (516, 1934, 1998, 1895, 1598, 540),
        (1540, 1934, 1994, 1910, 1598, 24),
        (1678, 1934, 1998, 1654, 574, 8),
        (4, 1934, 1998, 1895, 1598, 542),
        (4, 1934, 1998, 2023, 1662, 574, 136),
    ],
    "3": [
        (128, 902, 1798, 1590, 2038, 1022, 264),
        (900, 1926, 1794, 1782, 1022, 284),
        (128, 902, 1798, 1591, 1014, 1022, 264),
    ],
    "4": [
        (480, 500, 414, 1022, 2046, 280),
        (128, 480, 500, 414, 1022, 1022, 280),
        (192, 496, 446, 990, 2046, 1018, 384),
        (192, 500, 446, 1022, 2046, 954),
        (192, 480, 446, 478, 2046, 1022, 384),
        (128, 480, 446, 414, 2046, 1022, 264),
        (128, 480, 508, 414, 2046, 1022, 264),
        (480, 500, 414, 1022, 1022, 280),
    ],
    "5": [(128, 958, 1854, 1562, 2034, 1010, 256)],
    "6": [(192, 1022, 1918, 1587, 2038, 998, 260), (228, 1022, 1918, 1651, 1014, 998)],
    "7": [(646, 2022, 886, 62, 10)],
    "8": [(128, 1006, 2046, 1851, 2039, 1022, 280)],
    "9": [(4, 894, 1918, 1767, 1022, 1022, 24), (830, 1918, 1659, 2038, 1022, 312)],
}

QUOTA = {
    "/": [(256, 1008, 254, 15), (960, 508, 31), (896, 504, 63, 3)],
    "0": [
        (508, 1022, 770, 1022, 510),
        (112, 510, 774, 774, 1022, 252),
        (510, 774, 770, 1022, 252),
        (510, 1022, 770, 1022, 508),
    ],
    "1": [(4, 510, 1022)],
    "2": [(12, 910, 962, 894, 830), (782, 974, 994, 830, 798)],
    "3": [(390, 902, 818, 1022, 492), (128, 902, 774, 830, 510)],
    "4": [(192, 252, 142, 1022, 1022, 128), (224, 254, 398, 1022, 510, 128), (128, 248, 158, 510, 1022, 384)],
    "5": [(414, 926, 794, 1018, 498)],
    "6": [(508, 1022, 818, 1014, 486)],
    "7": [(898, 1014, 62, 6)],
    "8": [
        (196, 510, 830, 818, 1022, 204),
        (510, 1022, 818, 1022, 494),
        (510, 1022, 818, 1022, 510),
        (204, 1022, 830, 830, 1022, 196),
    ],
    "9": [(414, 447, 307, 511, 254)],
}


@dataclass(frozen=True)
class Reading:
    stamina: int
    stamina_limit: int
    quota: int
    quota_limit: int

    def spent(self, after):
        if self.stamina_limit != after.stamina_limit or self.quota_limit != after.quota_limit:
            return None
        amount = self.stamina - after.stamina
        return amount if amount > 0 and amount == self.quota - after.quota else None

    def __str__(self):
        return f"体力 {self.stamina}/{self.stamina_limit}，额度 {self.quota}/{self.quota_limit}"


def _columns(frame, x, y, width, height, italic):
    columns = [0] * width
    for row in range(height):
        # 反向校正斜体，避免相邻数字在水平方向上重叠。
        shift = round((5 - row) / 4) if italic else 0
        start = ((y + row) * WIDTH + x + shift) * 3
        for col in range(width):
            index = start + 3 * col
            if min(frame[index:index + 3]) >= 165:
                columns[col] |= 1 << row
    return tuple(columns)


def _decode(columns, font):
    # 计数器居中显示。拒绝缺少首位、末位或内部整位被遮住的画面。
    ink = [i for i, column in enumerate(columns) if column]
    if not ink or abs(ink[0] + ink[-1] - (len(columns) + 1.5)) > 3:
        return None
    if any(right - left > 4 for left, right in zip(ink, ink[1:])):
        return None

    # 邻近数字可能连在一起。尝试不同字宽，按整行像素差挑选切分方式。
    @lru_cache(None)
    def candidates(x):
        while x < len(columns) and not columns[x]:
            x += 1
        if x == len(columns):
            return [(0, "")]
        scores = {}
        for char, variants in font.items():
            for glyph in variants:
                end = x + len(glyph)
                if end > len(columns):
                    continue
                error = sum((a ^ b).bit_count() for a, b in zip(columns[x:end], glyph))
                if error > (7 if char == "/" else 12):
                    continue
                for rest, suffix in candidates(end):
                    text = char + suffix
                    scores[text] = min(scores.get(text, 1000), error + rest)
        return sorted((score, text) for text, score in scores.items())[:2]

    matches = candidates(0)
    if not matches:
        return None
    score, text = matches[0]
    # 平均每字最多 6 个像素差，最佳和次佳读数过于接近时放弃。
    if score > 6 * len(text) or (len(matches) > 1 and matches[1][0] - score < 3):
        return None
    value, _, limit = text.partition("/")
    if not (value.isdecimal() and limit.isdecimal() and 1 <= len(value) <= 4 and len(limit) == 3):
        return None
    if (len(value) > 1 and value.startswith("0")) or limit.startswith("0"):
        return None
    return int(value), int(limit)


def read_expedition(frame):
    stamina = _decode(_columns(frame, 348, 15, 64, 11, True), STAMINA)
    quota = _decode(_columns(frame, 329, 62, 52, 10, False), QUOTA)
    if stamina is None or quota is None or quota[0] > quota[1]:
        return None
    return Reading(*stamina, *quota)
