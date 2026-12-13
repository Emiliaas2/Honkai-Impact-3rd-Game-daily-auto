"""舰团次数、打工饭团、减负体力的局部数字识别。"""

from .digits import columns, recognize
from .expedition import STAMINA, _decode


# 每列一个位掩码。列表、顶部余额和确认框分别使用不同的字号。
COMMISSION = {
    # 0、1 按同字形的上下笔画推算，尚无实机末两次样本。
    "0": [(2016, 8188, 8190, 14342, 14342, 8190, 8188, 2016)],
    "1": [(24, 28, 8190, 8190, 8190), (24, 28, 16382, 16382)],
    "2": [(4120, 7230, 7742, 8070, 7150, 6654, 6268)],
    "3": [(1544, 7708, 15902, 14406, 14566, 8190, 8188, 1816)],
    "4": [(1536, 1984, 2040, 1086, 8190, 8190, 8190, 3584),
          (1536, 4032, 4092, 3710, 8190, 16382, 16382, 3584)],
    "5": [(1536, 7934, 7934, 14446, 14438, 16358, 8166, 1920)],
    "6": [(992, 8188, 8190, 14534, 14534, 16334, 8158, 3976)],
    "7": [(4102, 7942, 8174, 1022, 126, 14)],
    "8": [(1816, 8190, 8190, 14566, 14566, 16382, 8190, 3864),
          (4028, 8190, 16382, 14566, 16382, 8190, 8188)],
    "/": [(7680, 8160, 4094, 255, 15), (4096, 7936, 8176, 2046, 127, 6)],
}

FOOD = {
    "0": [(392, 2046, 4095, 3091, 3335, 4094, 2046, 48)],
    "1": [(12, 12, 3534, 4095, 1790), (12, 12, 462, 4095, 1790, 16)],
    "2": [(8, 3870, 3999, 4035, 3311, 3198, 1086)],
    "3": [(1796, 3855, 3591, 3171, 4095, 2046, 532), (256, 1806, 3591, 3075, 3583, 2046, 2046),
          (256, 1806, 3847, 3591, 3427, 4094, 2046, 16)],
    "4": [(384, 960, 892, 799, 4047, 4095, 1910), (256, 960, 1020, 831, 1935, 4095, 2046, 512)],
    "5": [(265, 1855, 3647, 3123, 3507, 2035, 2034), (256, 1855, 3647, 3123, 3379, 4083, 2034)],
    "6": [(256, 2044, 4095, 3703, 3171, 4070, 2030, 512), (384, 2044, 4095, 3187, 3427, 4078, 2022)],
    "7": [(2306, 4034, 751, 127, 22), (1, 3459, 1986, 126, 62, 2), (1, 3331, 4035, 751, 63, 22)],
    "8": [(1996, 4095, 3703, 3187, 4094, 2046, 532), (392, 2014, 4095, 3699, 3447, 4094, 2046, 16)],
    "9": [(1660, 3711, 3703, 3171, 4078, 2046, 624),
          (8, 1663, 3711, 3187, 3567, 2046, 2046, 16)],
}

DIALOG = {
    "0": [(1020, 2046, 1542, 2046, 1020), (1020, 2046, 1542, 1542, 2046, 1020)],
    "1": [(6, 6, 2047, 2047), (4, 6, 2046, 2047, 1023), (12, 12, 2046, 2046)],
    "2": [(1822, 1926, 1766, 1662, 1564), (1548, 1934, 1990, 1662, 1598),
          (1806, 1935, 2019, 1663, 1598), (1548, 1950, 1990, 1782, 1662, 540)],
    "3": [(900, 1926, 1574, 2046, 1022), (260, 1934, 1542, 1654, 2046, 988),
          (900, 1934, 1574, 1654, 1022, 392), (902, 1927, 1799, 1587, 2047, 1022)],
    "4": [(256, 496, 446, 414, 2046, 2046, 256), (384, 504, 286, 1022, 2046, 924),
          (384, 496, 318, 926, 2046, 1022)],
    "5": [(927, 1983, 1567, 1563, 2043, 1011), (256, 1982, 1598, 1558, 2038, 994),
          (958, 1982, 1590, 1590, 2038, 992), (958, 1854, 1558, 2038, 1010)],
    "6": [(504, 2046, 1638, 1638, 2030, 964), (224, 1022, 2046, 1634, 2022, 996)],
    "7": [(2, 1986, 1014, 62, 6), (2, 1990, 510, 30)],
    "8": [(988, 2046, 1590, 1654, 2046, 460), (392, 1022, 2046, 1590, 2046, 1020)],
}

# 打工弹窗的白字与红字分别匹配，避免窄字形影响减负费用识别。
WORK_BEFORE = DIALOG | {"9": [(24, 1918, 1662, 1638, 2046, 1020)]}
WORK_AFTER = WORK_BEFORE | {"1": DIALOG["1"] + [(12, 1022, 2046)]}

MATERIAL = STAMINA | {
    "3": STAMINA["3"] + [(900, 1926, 1794, 1782, 1022, 280)],
    "6": STAMINA["6"] + [(128, 1022, 2046, 1850, 2022, 998, 256)],
    "7": STAMINA["7"] + [(2, 1990, 1014, 62, 14)],
    "9": STAMINA["9"] + [(828, 1918, 1914, 1766, 1022, 376)],
}


def commissions_left(frame):
    text = recognize(columns(frame, 619, 348, 27, 14), COMMISSION)
    if text and len(text) == 3 and text.endswith("/8") and text[0].isdigit():
        return int(text[0])
    return None


def _amount(line, font):
    ink = [i for i, col in enumerate(line) if col]
    if not ink or any(b - a > 3 for a, b in zip(ink, ink[1:])):
        return None
    text = recognize(line, font)
    if not text or len(text) > 3 or (len(text) > 1 and text.startswith("0")):
        return None
    return int(text)


def food_balance(frame):
    line = columns(frame, 300, 9, 36, 12, True, threshold=190)
    # 左对齐，余额和斜线之间有至少三列空白。要求斜线存在，避免截断读数。
    start = next((i for i in range(3) if line[i]), None)
    if start is None:
        return None
    line = line[start:]
    for i in range(4, 26):
        if not any(line[i:i + 3]):
            slash = next((j for j in range(i + 3, i + 6) if line[j]), None)
            if slash is None or not (line[slash] & 3072 and line[slash + 3] & 28):
                return None
            return _amount(line[:i], FOOD)
    return None


def work_readings(frame):
    before = _amount(columns(frame, 121, 72, 24, 11), WORK_BEFORE)
    # 红色预计余额后有一段空白和括号提示。
    line = columns(frame, 145, 72, 37, 11, red=True)
    start = next((i for i, col in enumerate(line) if col), None)
    if start is None or start > 15:
        return before, None
    end = next((i for i in range(start, len(line) - 3) if not any(line[i:i + 4])), None)
    after = _amount(line[start:end], WORK_AFTER) if end else None
    return before, after


def work_projection(frame):
    before, after = work_readings(frame)
    if before is None or after is None or before <= after:
        return None
    return before, after


def material_stamina(frame):
    return _decode(columns(frame, 348, 15, 64, 11, True), MATERIAL)


def sweep_cost(frame):
    line = columns(frame, 368, 223, 23, 11)
    ink = [i for i, col in enumerate(line) if col]
    # 消耗量和乘号整体居中，拒绝只剩后两位的读数。
    if not ink or abs(ink[0] + ink[-1] - 18) > 3:
        return None
    return _amount(line, DIALOG)
