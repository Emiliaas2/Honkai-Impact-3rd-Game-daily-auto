"""远征额度识别。只依赖 680×382 的 BGR 画面。"""

from dataclasses import dataclass

from .digits import columns, recognize


# 从远征页面样本提取的白字掩码，每个整数是一列，最低位为最上面的像素。
# 额度样本中未出现 9，使用 6 旋转 180 度的字形。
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
    quota: int
    quota_limit: int

    def spent(self, after):
        if self.quota_limit != after.quota_limit:
            return None
        amount = self.quota - after.quota
        return amount if amount > 0 else None

    def __str__(self):
        return f"额度 {self.quota}/{self.quota_limit}"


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
    quota = _decode(columns(frame, 329, 62, 52, 10, False), QUOTA)
    if quota is None or quota[0] > quota[1]:
        return None
    return Reading(*quota)
