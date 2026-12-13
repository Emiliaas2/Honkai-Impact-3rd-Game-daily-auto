"""远征页的体力计数器。只依赖 680×382 的 BGR 画面。"""

from dataclasses import dataclass

from .digits import columns, recognize


# 从远征页面样本提取的白字掩码，每个整数是一列，最低位为最上面的像素。
# 同一数字保留不同亚像素位置的字形。体力为斜体。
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

@dataclass(frozen=True)
class Reading:
    stamina: int
    stamina_limit: int

    def spent(self, after):
        if self.stamina_limit != after.stamina_limit:
            return None
        amount = self.stamina - after.stamina
        return amount if amount > 0 else None

    def __str__(self):
        return f"体力 {self.stamina}/{self.stamina_limit}"


def _decode(columns, font):
    # 计数器居中显示。拒绝缺少首位、末位或内部整位被遮住的画面。
    ink = [i for i, column in enumerate(columns) if column]
    if not ink or abs(ink[0] + ink[-1] - (len(columns) + 1.5)) > 3:
        return None
    if any(right - left > 4 for left, right in zip(ink, ink[1:])):
        return None

    text = recognize(columns, font)
    if not text:
        return None
    value, _, limit = text.partition("/")
    if not (value.isdecimal() and limit.isdecimal() and 1 <= len(value) <= 4 and len(limit) == 3):
        return None
    if (len(value) > 1 and value.startswith("0")) or limit.startswith("0"):
        return None
    return int(value), int(limit)


def read_expedition(frame):
    stamina = _decode(columns(frame, 348, 15, 64, 11, True), STAMINA)
    return Reading(*stamina) if stamina is not None else None
