"""从标注图提取局部模板，识别游戏窗口中的页面与动作状态。"""

import re
from statistics import fmean, median

from bh3.windows.win32 import HEIGHT, WIDTH, Images


# 用户标记的 1920×1080 领取位置换算到识别画布。
BENEFIT_CLAIMS = {"sign": (388, 354), "month": (396, 350)}
SIGN_REWARD_CONFIRM = (340, 282)
MONTH_REWARD_CONFIRM = (340, 289)
MONTH_BONUS_CLAIM = (643, 274)
MONTH_BONUS_DAY_BOX = (136, 294, 7, 12)
REWARD_CONFIRM = (340, 290)
LOGIN_EVENT_CLOSE = (658, 20)
WEEKLY_SETTLEMENT_CLOSE = (235, 25)  # 顶部空白处，避开左侧 BP 和右侧资源栏。
WORK_DISPATCH_CANCEL = (242, 329)
TASKS_CATEGORY_POINT = (74, 72)
TASKS_TAB_POINT = (74, 115)
RECOMMEND_HOME = (108, 21)
RECOMMEND_TAB = (197, 55)
CHALLENGE_TAB = (387, 56)
RECOMMEND_MATERIAL_POINT = (129, 310)
SORTIE_MATERIAL_POINT = (417, 302)
DAILY_REWARD_POINTS = ((646, 339), (552, 339), (459, 339), (365, 339), (272, 339))
SIGN_HEADER_SHIFT = 30  # 带「返回」按钮的福利页标题比登录弹窗靠右。
SIGN_TITLE_SEARCH_RADIUS = 16  # 月份名称和累计天数变化时，允许标题横移约一个汉字的宽度。
MONTH_TAB_SHIFT = 40  # 带「分享邀请」的福利页把月卡标签排在第三行。
EXPEDITION_TAB_BOXES = ((605, 48, 36, 19), (605, 89, 36, 20))  # 碎片、材料标签文字
REDUCE_LABEL_BOX = (574, 341, 76, 18)
TOP_TIER_OFFSET = -179  # 舰团贡献 5000 档相对 1200 档的纵向偏移。


# 坐标都相对 680×382 的识别画布。编号对应工作区的标记图片。
# 格式为（参考图，左，上，宽，高，允许的平均颜色差）。
REGIONS = {
    "login": (1, 275, 271, 111, 19, 14),
    "sign": (2, 8, 47, 93, 25, 12),
    "sign_header": (2, 363, 8, 61, 19, 15),
    "sign_reward": (3, 289, 79, 102, 20, 15),
    "month_login_tab": (2, 8, 93, 67, 18, 16),
    "month": (5, 11, 94, 64, 19, 15),
    "month_offer": (5, 367, 177, 59, 23, 17),
    "month_active": (5, 134, 231, 39, 14, 15),
    "month_claim": (5, 348, 341, 31, 20, 18),
    "month_amount": (5, 415, 341, 28, 20, 18),
    "month_reward": (6, 304, 73, 71, 20, 15),
    "month_reward_crystals": (6, 311, 139, 60, 53, 18),
    "month_reward_amount": (6, 326, 202, 29, 15, 13),
    "month_reward_underlay": (6, 9, 94, 69, 19, 15),
    "month_bonus_days": ("06a", 132, 295, 37, 11, 15),
    "month_bonus_amount": ("06a", 626, 294, 40, 18, 30),
    "month_bonus_hint": ("06a", 327, 348, 142, 18, 20),
    "month_bonus_reward": ("06b", 304, 73, 71, 20, 15),
    "month_bonus_reward_amount": ("06b", 325, 202, 31, 15, 13),
    "login_event": (9, 298, 346, 84, 16, 15),
    "login_event_close_icon": (9, 647, 11, 21, 18, 16),
    "bridge_task": (10, 23, 56, 30, 16, 23),
    "bridge_attack": (55, 599, 165, 45, 25, 18),
    "tasks": (75, 44, 54, 61, 24, 14),
    "tasks_selected": (77, 45, 105, 51, 20, 14),
    "tasks_category_inactive": (11, 47, 63, 51, 17, 13),
    "tasks_claim": (75, 587, 52, 66, 21, 16),
    "tasks_done": (77, 587, 52, 66, 21, 14),
    "shop_cart": ("13a", 42, 235, 18, 16, 44),
    "shop_label": ("13a", 72, 235, 24, 14, 48),
    "shop_hot_tab": ("13b", 86, 55, 28, 17, 18),
    "shop_gifts_tab": ("13b", 86, 100, 27, 16, 18),
    "shop_gifts_selected": ("13c", 86, 100, 27, 16, 18),
    "shop_limited_tab": ("13c", 85, 140, 29, 17, 20),
    "shop_period_tab": ("13c", 85, 181, 29, 15, 18),
    "shop_period_selected": ("13d", 85, 181, 29, 15, 20),
    "shop_chest": ("13d", 172, 168, 54, 14, 20),
    "shop_weekly": ("13d", 168, 185, 42, 11, 20),
    "shop_free_text": ("13d", 182, 209, 33, 18, 15),
    "shop_detail_title": ("13e", 306, 46, 68, 18, 16),
    "shop_detail_rule": ("13e", 281, 92, 115, 16, 16),
    "shop_detail_item": ("13e", 323, 158, 64, 19, 16),
    "shop_detail_limit": ("13e", 146, 246, 65, 17, 16),
    "shop_detail_free": ("13e", 323, 303, 34, 20, 13),
    "daily_done": (79, 266, 309, 217, 25, 16),
    "mail": (84, 221, 8, 93, 23, 16),
    "mail_claim": (83, 545, 327, 109, 24, 20),
    "hall": (15, 510, 58, 144, 24, 19),
    "hall_menu": (15, 230, 337, 65, 19, 15),
    "hall_contribution": (27, 483, 346, 34, 8, 14),
    "recycle": (23, 23, 57, 61, 20, 17),
    "recycle_first_card": (16, 45, 87, 48, 1, 25),
    "recycle_first_selected": (16, 29, 101, 6, 48, 19),
    "recycle_submit": (16, 457, 330, 94, 21, 14),
    "recycle_confirm": (17, 280, 58, 121, 24, 14),
    "recycle_reward": (18, 275, 64, 124, 27, 15),
    "pool": (26, 22, 54, 77, 24, 17),
    "pool_claim": (24, 421, 324, 132, 24, 16),
    "pool_done": (26, 419, 329, 133, 20, 15),
    "pool_reward": (25, 296, 69, 93, 24, 14),
    "pool_underlay": (25, 21, 51, 83, 23, 10),
    "contribution": (30, 28, 57, 161, 20, 17),
    "contribution_reward": (29, 303, 73, 76, 20, 16),
    "contribution_underlay": (29, 43, 60, 73, 11, 8),
    "tier_top_reached": ("28a", 112, 103, 15, 13, 22),
    "tier_top_ready": ("28a", 18, 88, 46, 30, 26),
    "tier_top_done": (31, 26, 109, 29, 27, 28),
    "tier_reached": (30, 110, 274, 16, 20, 24),
    "tier_done": (30, 26, 287, 29, 28, 30),
    "home": (35, 412, 342, 33, 25, 16),
    "home_scene": (35, 257, 55, 65, 14, 20),
    "gold": (33, 178, 62, 25, 25, 17),
    "gold_absent": (35, 178, 62, 25, 25, 19),
    "home_notice_clear": (35, 22, 179, 22, 16, 18),
    "expedition": (38, 43, 54, 105, 22, 17),
    "expedition_claim": (36, 476, 125, 53, 14, 17),
    "expedition_new": (38, 472, 129, 61, 19, 17),
    "expedition_new_dim": (39, 472, 254, 60, 20, 14),
    "expedition_active": (41, 471, 116, 63, 25, 18),
    "expedition_active_dim": (42, 472, 254, 60, 20, 14),
    "expedition_success": ("42a", 305, 181, 70, 19, 15),
    "expedition_notice_clear": (41, 600, 182, 58, 20, 14),
    "expedition_dispatch": (40, 295, 23, 96, 26, 17),
    "work": (44, 229, 7, 62, 21, 17),
    "work_claim": (44, 590, 348, 72, 21, 19),
    "work_none": (46, 588, 348, 75, 22, 17),
    "work_reward": (45, 298, 65, 91, 23, 15),
    "work_underlay": (45, 228, 7, 53, 20, 11),
    "work_dispatch": (48, 300, 25, 78, 25, 15),
    "work_dispatch_disabled": (50, 383, 319, 106, 22, 16),
    "work_dispatch_cancel": (50, 220, 318, 47, 22, 18),
    "work_success": (52, 272, 181, 136, 19, 18),
    "work_notice_clear": (53, 250, 177, 14, 28, 25),
    "recommend": (65, 167, 46, 53, 20, 18),
    "recommend_home": (66, 96, 11, 24, 18, 15),
    "challenge_tab": ("57a", 371, 48, 32, 16, 16),
    "challenge_active": ("57b", 365, 46, 44, 20, 18),
    "material_card": (65, 32, 328, 76, 20, 16),
    "sortie_active": (67, 271, 47, 44, 16, 16),
    "sortie_material_card": (67, 268, 331, 59, 17, 16),
    "materials": (72, 299, 45, 79, 22, 20),
    "reduce_button": (68, 571, 339, 82, 20, 18),
    "reduce_confirm": (70, 298, 68, 84, 24, 16),
    "reward_high": (76, 300, 72, 80, 23, 14),
    "tasks_underlay": (76, 22, 89, 68, 22, 11),
    "reward_medium": (71, 296, 69, 87, 26, 16),
    "materials_underlay": (71, 19, 109, 33, 62, 10),
    "reward_expedition": (37, 299, 67, 83, 24, 17),
}

REWARD_UNDERLAYS = {
    "pool_reward": "pool_underlay",
    "work_reward": "work_underlay",
    "reward_medium": "materials_underlay",
}


# 材料卡片「次数耗尽」文字的前 64 列，最右侧卡片只露出部分文字。
# 每行最低位对应最左像素，按暗色笔画匹配，忽略卡片插图和体力栏。
EXHAUSTED_LABEL = (
    0xf8607ffe1f348038, 0xfdfc70303f3f8ff8, 0x70706000013f8e18,
    0x30f86000000e0e1c, 0x70fc6000183580c8, 0xfc6060061b3480e0,
    0x71fc740e1f2481e1, 0x30fc1ffe0e0001e1, 0x706000060e3183f0,
    0xfdec00060e3fc330, 0x716c00060e318330, 0x316c00060e1b8738,
    0x316c00061f1f0618, 0x736c000e1f0e0618, 0xf32c7ffe3b1b061c,
)


def exhausted_cards(image):
    """统计可见的次数耗尽标记，允许卡片位置有少量偏移。"""
    count = 0
    for x in (99, 267, 436, 604):
        rows = []
        for y in range(262, 281):
            start = (y * WIDTH + x - 3) * 3
            rows.append(sum(1 << i for i in range(70)
                            if max(image[start + 3*i:start + 3*i + 3]) < 115))
        # 64 × 15 个像素中，允许约 15% 的抗锯齿差异。
        if any(sum((((row >> dx) & 0xffffffffffffffff) ^ mask).bit_count()
                   for row, mask in zip(rows[dy:], EXHAUSTED_LABEL)) <= 144
               for dy in range(5) for dx in range(7)):
            count += 1
    return count


class Pattern:
    def __init__(self, bgr, region):
        _, x, y, width, height, self.limit = region
        self.x, self.y, self.right, self.bottom = x, y, x + width, y + height
        self.samples = []
        for row in range(y, y + height, 3):
            for column in range(x, x + width, 3):
                offset = (row * WIDTH + column) * 3
                blue, green, red = bgr[offset:offset + 3]
                if red > 155 and red > green + 65 and red > blue + 55:
                    continue
                self.samples.append((offset, blue, green, red))
        if len(self.samples) < 14:
            raise ValueError(f"模板可用像素不足 {region}")

        # 先核对与模板均色反差大的采样点。色差只会累加，超限时可提前排除该偏移。
        _, blues, greens, reds = zip(*self.samples)
        mean_b, mean_g, mean_r = fmean(blues), fmean(greens), fmean(reds)

        def contrast(sample):
            _, b, g, r = sample
            return abs(b - mean_b) + abs(g - mean_g) + abs(r - mean_r)

        self.samples.sort(key=contrast, reverse=True)

    def matches(self, bgr, dx=0, dy=0):
        return self.error(bgr, dx, dy, quick=True) <= self.limit

    def error(self, bgr, dx=0, dy=0, quick=False):
        channels = len(self.samples) * 3
        best = float("inf")
        max_diff = channels * self.limit if quick else best
        for shift_x, shift_y in ((0, 0), (-2, 0), (2, 0), (0, -2), (0, 2),
                                 (-2, -2), (-2, 2), (2, -2), (2, 2)):
            xo, yo = dx + shift_x, dy + shift_y
            if self.x + xo < 0 or self.right + xo > WIDTH or self.y + yo < 0 or self.bottom + yo > HEIGHT:
                continue
            base = (yo * WIDTH + xo) * 3
            error = 0
            for offset, blue, green, red in self.samples:
                i = offset + base
                error += abs(bgr[i] - blue) + abs(bgr[i + 1] - green) + abs(bgr[i + 2] - red)
                if error > max_diff:
                    break
            else:
                if quick or error == 0:
                    return error / channels
                # 诊断模式要给出最小色差，后续偏移只需比当前最佳值更好。
                best = max_diff = error
        return best / channels


def login_preview(image):
    """保留进入游戏的识别区域，供截图预演和离线回放使用。"""
    _, x, y, width, height, _ = REGIONS["login"]
    preview = bytearray(len(image))
    for row in range(y - 2, y + height + 2):
        start = (row * WIDTH + x - 2) * 3
        end = start + (width + 4) * 3
        preview[start:end] = image[start:end]
    return bytes(preview)


# 「超弦空间结算」白色标题，每隔两像素采样，避开会变化的段位、排名和奖励。
WEEKLY_TITLE = (
    0x30818400100c01800020, 0xffc1863fd9ffe18f3f70, 0x6927f33000ffe7fc3278,
    0x7fc0cd93ec8120471f30, 0x6063f7922c39c3278d7c, 0x2063fb1b24e071b19f30,
    0x3fe0019bf47ff0fb9f94, 0x3fe1fbc9163fe06388b4, 0x08c10809f60301b20f9e,
    0x7ff98f0df203019b000e, 0x0c61fdef823ff9fdcfff, 0x0c30840783000100cff1,
)


def weekly_settlement(image):
    # 奖励行整体居中，三项和四项奖励的「结算奖励」相差约 61 像素。
    # 在左半行滑动 54 像素宽的窗口，避免把分散在各道具旁的黄色乘号累加。
    columns = []
    for x in range(0, WIDTH // 2, 2):
        gold = 0
        for y in range(300, 315, 2):
            i = (y * WIDTH + x) * 3
            b, g, r = image[i:i + 3]
            gold += r > 160 and g > 105 and b < 80
        columns.append(gold)
        if sum(columns[-27:]) >= 24:
            break
    else:
        return False
    for dx in (0, -1, 1):
        for dy in (0, -1, 1):
            overlap = union = 0
            for row, expected in enumerate(WEEKLY_TITLE):
                start = ((62 + dy + row * 2) * WIDTH + 262 + dx) * 3
                actual = sum(1 << col for col in range(80)
                             if min(image[start + col * 6:start + col * 6 + 3]) >= 155)
                overlap += (actual & expected).bit_count()
                union += (actual | expected).bit_count()
            if overlap >= 0.65 * union:
                return True
    return False


# 满仓金币的白色轮廓，每行 25 列，最低位在左侧。
FULL_GOLD_MASK = (
    0x0, 0xfc00, 0x19f80, 0x301c0, 0x63060, 0xc3e20, 0x181f20,
    0x100f30, 0x1107b0, 0x188390, 0x184190, 0x83098, 0x99818, 0xdcc08,
    0xce618, 0x4f318, 0x47830, 0x60060, 0x3c0c0, 0x1ff80, 0x3f00,
)


def full_gold_icon(image, point):
    """同时核对红底和白色金币轮廓，避免误点其他红色提示。"""
    x, y = point
    red_pixels = overlap = union = 0
    for row, expected in enumerate(FULL_GOLD_MASK, y - 10):
        start = (row * WIDTH + x - 12) * 3
        actual = 0
        for col in range(25):
            offset = start + col * 3
            blue, green, red = image[offset:offset + 3]
            red_pixels += red > 150 and red - max(blue, green) > 80
            if min(blue, green, red) > 150:
                actual |= 1 << col
        overlap += (actual & expected).bit_count()
        union += (actual | expected).bit_count()
    return red_pixels >= 200 and overlap >= 0.55 * union


def yellow(bgr, point):
    x, y = point
    votes = 0
    for ox in (-10, -5, 5, 10):
        for oy in (-6, 6):
            i = ((y + oy) * WIDTH + x + ox) * 3
            blue, green, red = bgr[i:i + 3]
            votes += red > 175 and green > 135 and green > blue + 35 and red > blue + 58
    return votes >= 4


def daily_reward_available(bgr, point):
    """用满格进度线、点亮的档位数字和宝箱中心判断可领取状态。"""
    x, y = point
    rail = 0
    for row in range(y - 2, y + 3):
        for column in range(x - 24, x - 20):
            i = (row * WIDTH + column) * 3
            blue, green, red = bgr[i:i + 3]
            rail += blue > 205 and green > 180 and green - red > 75
    if rail < 5:
        return False

    label = 0
    for row in range(y - 17, y - 4, 2):
        for column in range(x - 38, x - 17, 2):
            i = (row * WIDTH + column) * 3
            label += min(bgr[i:i + 3]) >= 190
    if label < 8:
        return False

    chest = 0
    for row in range(y - 6, y + 8, 2):
        for column in range(x - 6, x + 7, 2):
            i = (row * WIDTH + column) * 3
            chest += min(bgr[i:i + 3]) >= 190
    return chest >= 10


def daily_reward_target(bgr):
    return next((point for point in DAILY_REWARD_POINTS if daily_reward_available(bgr, point)), None)


def tab_ink(image, box, dx=0, dy=0):
    """比较文字轮廓，兼容标签选中、未选中与弹窗压暗。"""
    x, y, width, height = box
    # 整行取出 BGR 数据，避免逐像素构造切片和迭代器。
    start = ((y + dy) * WIDTH + x + dx) * 3
    stride = WIDTH * 3
    pixels = b"".join(image[i:i + width * 3] for i in range(start, start + height * stride, stride))
    edges = pixels[:width * 3] + pixels[-width * 3:]
    blue, green, red = (median(edges[i::3]) for i in range(3))
    contrasts = [abs(b - blue) + abs(g - green) + abs(r - red)
                 for b, g, r in zip(pixels[::3], pixels[1::3], pixels[2::3])]
    peak = max(contrasts)
    if peak < 24:
        return set()
    threshold = peak * 0.55
    return {index for index, contrast in enumerate(contrasts) if contrast >= threshold}


def frame_key(token):
    """主图用整数，分支图保留 06a 这样的编号，避免后续图号整体变动。"""
    return int(token) if token.isdecimal() else token


def shop_digits(image, dx=0, dy=0):
    """只提取吼姆秘宝「本周限购」右侧的黄色字形，忽略截图的标注框。"""
    ink = set()
    for y in range(8):
        offset = ((186 + dy + y) * WIDTH + 217 + dx) * 3
        for x in range(13):
            i = offset + x * 3
            b, g, r = image[i:i + 3]
            if min(r, g) - b > 90:
                ink.add((x, y))
    return ink


class Vision:
    def __init__(self, directory):
        self.files = {}
        for path in sorted(directory.glob("*.png")):
            first = path.stem.split(maxsplit=1)[0]
            if re.fullmatch(r"\d+[a-z]?", first):
                number = frame_key(first)
                if number in self.files:
                    raise ValueError(f"关键帧编号重复 {first}")
                self.files[number] = path
        # 同一张图的模板可能不相邻。按图提取后释放整帧，保留模板原有顺序。
        groups = {}
        for name, region in REGIONS.items():
            groups.setdefault(region[0], []).append(name)
        self.patterns = dict.fromkeys(REGIONS)
        for number, names in groups.items():
            self._load_frame(number, names)

    def _load_frame(self, number, names):
        image = self.read(number)
        for name in names:
            region = REGIONS[name]
            if name == "sign_header":
                self.sign_header_shift = SIGN_HEADER_SHIFT if yellow(image, (28, 16)) else 0
                _, x, y, width, height, limit = region
                region = (number, x + self.sign_header_shift, y, width, height, limit)
                self.sign_header_box = region[1:5]
                self.sign_header_mask = tab_ink(image, self.sign_header_box)
            elif name == "reward_expedition":
                self.expedition_tab_masks = tuple(tab_ink(image, box) for box in EXPEDITION_TAB_BOXES)
            elif name == "reduce_button":
                self.reduce_label_mask = tab_ink(image, REDUCE_LABEL_BOX)
            elif name == "month_bonus_days":
                self.month_bonus_digit = tab_ink(image, MONTH_BONUS_DAY_BOX)
            elif name == "shop_period_selected":
                self.shop_tabs = [(box, tab_ink(image, box)) for box in
                                  (REGIONS["shop_gifts_selected"][1:5], REGIONS[name][1:5])]
                # 图 13d 的 0/1 同时提供 0 和 1 两种字形。
                digits = shop_digits(image)
                self.shop_zero = {(x, y) for x, y in digits if x < 5}
                self.shop_one = {(x - 8, y) for x, y in digits if x >= 8}
                self.shop_suffix = {(x, y) for x, y in digits if x >= 5}
            elif name == "shop_detail_limit":
                self.shop_detail_zero = tab_ink(image, (215, 246, 21, 17))
            elif name == "work_notice_clear":
                self._load_clock(image)
            self.patterns[name] = Pattern(image, region)

    def _load_clock(self, image):
        # 只取小钟的亮环和暗边，不包含右侧的倒计时文字。
        clock = image[1::3]
        center_left = 132 * WIDTH + 203
        offsets = [dy * WIDTH + dx for dy in range(-5, 6) for dx in range(12)]
        self.clock_light = [i for i in offsets if clock[center_left + i] >= 200]
        self.clock_dark = [i for i in offsets if clock[center_left + i] <= 130]
        if not self.clock_light or not self.clock_dark:
            raise ValueError("53 号参考图缺少打工倒计时小钟。")

    def work_clocks(self, image):
        """在打工地图上查找小钟。项目位置会变化，忽略资源栏和底部按钮。"""
        green = image[1::3]
        clocks = []
        for y in range(30, 330):
            for pos in range(y * WIDTH, (y + 1) * WIDTH - 11):
                # 先筛左右两侧亮于内圈的候选，再比较整圈与暗边的对比度。
                if green[pos] - green[pos + 2] < 15 or green[pos + 11] - green[pos + 9] < 15:
                    continue
                light = sum(green[pos + i] for i in self.clock_light) / len(self.clock_light)
                dark = sum(green[pos + i] for i in self.clock_dark) / len(self.clock_dark)
                if light - dark < 70:
                    continue
                x = pos % WIDTH
                if not any(abs(x - cx) < 6 and abs(y - cy) < 6 for cx, cy in clocks):
                    clocks.append((x, y))
        return len(clocks)

    def read(self, number):
        if number not in self.files:
            raise FileNotFoundError(f"关键帧文件夹缺少 {str(number).zfill(2)} 号图片。")
        return Images.from_file(self.files[number], number)

    def has(self, image, state, dx=0, dy=0):
        return self.patterns[state].matches(image, dx, dy)

    def tier_reached(self, image, dy):
        # 顶档圆点上方没有进度线，不能直接上移中间档的模板。
        if dy == TOP_TIER_OFFSET:
            return self.has(image, "tier_top_reached")
        return self.has(image, "tier_reached", dy=dy)

    def tier_done(self, image, dy):
        # 顶档绿勾下方是水晶，其余档位沿用 1200 档模板。
        if dy == TOP_TIER_OFFSET:
            return self.has(image, "tier_top_done")
        return self.has(image, "tier_done", dy=dy)

    def tier_available(self, image, dy):
        return (self.page(image, "contribution") and self.tier_reached(image, dy)
                and not self.tier_done(image, dy)
                and (dy != TOP_TIER_OFFSET or self.has(image, "tier_top_ready")))

    def reduce_available(self, image):
        """匹配按钮文字轮廓，并确认上沿有启用时的青色底色。"""
        cyan = 0
        for y in (341, 342, 343):
            for x in (590, 610, 630):
                offset = (y * WIDTH + x) * 3
                blue, green, red = image[offset:offset + 3]
                cyan += blue >= 182 and green >= 145 and green - red >= 85
        if cyan < 4 or not self.reduce_label_mask:
            return False
        for dx in (0, -1, 1, -2, 2):
            for dy in (0, -1, 1, -2, 2):
                actual = tab_ink(image, REDUCE_LABEL_BOX, dx=dx, dy=dy)
                if len(self.reduce_label_mask & actual) >= 0.55 * len(self.reduce_label_mask | actual):
                    return True
        return False

    def expedition_tabs(self, image):
        for box, expected in zip(EXPEDITION_TAB_BOXES, self.expedition_tab_masks):
            for dx, dy in ((0, 0), (-1, 0), (1, 0), (0, -1), (0, 1)):
                actual = tab_ink(image, box, dx=dx, dy=dy)
                if expected and len(expected & actual) >= 0.7 * len(expected | actual):
                    break
            else:
                return False
        return True

    def shop_count(self, image):
        for dx, dy in ((0, 0), (-1, 0), (1, 0), (0, -1), (0, 1)):
            ink = shop_digits(image, dx, dy)
            suffix = {(x, y) for x, y in ink if x >= 5}
            if not suffix or len(suffix & self.shop_suffix) < 0.75 * len(suffix | self.shop_suffix):
                continue
            digit = ink - suffix
            for value, expected in enumerate((self.shop_zero, self.shop_one)):
                if expected and len(digit & expected) >= 0.8 * len(digit | expected):
                    return value
        return None

    def shop_reward_dialog(self, image):
        # 仅在点过免费后检查共用「获得奖励」弹窗，并核对压暗的商城标签。
        if not self.benefit_reward(image, REWARD_CONFIRM):
            return False
        for box, expected in self.shop_tabs:
            actual = tab_ink(image, box)
            if not expected or len(actual & expected) < 0.65 * len(actual | expected):
                return False
        return True

    def page(self, image, name):
        match = lambda key: self.has(image, key)
        if name == "bridge":
            return match("bridge_task") and match("bridge_attack") and not self.page(image, "login_overlay")
        if name == "shop_entry":
            return self.page(image, "bridge") and (match("shop_cart") or match("shop_label"))
        if name == "shop_reward":
            return self.shop_reward_dialog(image)
        if name == "shop_confirm":
            # 详情页的限购数字比列表大，逐像素核对 0/1，防止只凭同色按钮确认。
            if not (match("shop_detail_title") and match("shop_detail_rule") and match("shop_detail_item")
                    and match("shop_detail_limit") and match("shop_detail_free")
                    and yellow(image, (265, 313)) and yellow(image, (415, 313))):
                return False
            expected = self.shop_detail_zero
            for dx, dy in ((0, 0), (-1, 0), (1, 0), (0, -1), (0, 1)):
                actual = tab_ink(image, (215, 246, 21, 17), dx, dy)
                if expected and len(actual & expected) >= 0.88 * len(actual | expected):
                    return True
            return False
        if name == "shop":
            return any(self.page(image, page) for page in ("shop_hot", "shop_gifts", "shop_period"))
        if name in ("shop_hot", "shop_gifts", "shop_period"):
            if not yellow(image, (28, 16)) or not yellow(image, (122, 18)):
                return False
            if name == "shop_hot":
                return match("shop_hot_tab") and match("shop_gifts_tab")
            if name == "shop_gifts":
                return match("shop_gifts_selected") and match("shop_limited_tab") and match("shop_period_tab")
            return match("shop_gifts_selected") and match("shop_period_selected")
        if name in ("shop_free", "shop_taken"):
            if not (self.page(image, "shop_period") and match("shop_chest") and match("shop_weekly")):
                return False
            if name == "shop_free":
                return (match("shop_free_text") and yellow(image, (165, 219)) and yellow(image, (232, 219))
                        and self.shop_count(image) == 0)
            return not match("shop_free_text") and self.shop_count(image) == 1
        if name == "login_overlay":
            return self.page(image, "login_event") or weekly_settlement(image)
        if name == "weekly_settlement":
            return weekly_settlement(image)
        if name == "login_event":
            return match("login_event") and match("login_event_close_icon")
        if name == "hall":
            return match("hall_menu") and (match("hall")
                                           or (match("hall_contribution") and yellow(image, (122, 18))))
        if name == "home":
            return match("home") and match("home_scene") and yellow(image, (28, 16))
        if name == "sign":
            if not match("sign"):
                return False
            shift = SIGN_HEADER_SHIFT if yellow(image, (28, 16)) else 0
            dx = shift - self.sign_header_shift
            if self.has(image, "sign_header", dx=dx):
                return True
            # 只比较「签到奖励」文字轮廓，不要求左边月份和右边天数固定。
            expected = self.sign_header_mask
            if expected:
                for offset in range(-SIGN_TITLE_SEARCH_RADIUS, SIGN_TITLE_SEARCH_RADIUS + 1):
                    actual = tab_ink(image, self.sign_header_box, dx + offset)
                    if len(expected & actual) >= 0.65 * len(expected | actual):
                        return True
            return False
        if name == "sign_reward":
            x, y = SIGN_REWARD_CONFIRM
            return match("sign_reward") and yellow(image, (x + 40, y))
        if name == "month":
            shift = MONTH_TAB_SHIFT if yellow(image, (28, 16)) else 0
            return self.has(image, "month", dy=shift) and match("month_offer")
        if name == "month_bonus":
            if not (self.page(image, "month") and match("month_bonus_hint")
                    and match("month_bonus_amount") and match("month_bonus_days")):
                return False
            # 14/15 和 15/15 的整行差异很小，单独比对分子个位的「5」。
            expected = self.month_bonus_digit
            for dx in (0, -1, 1):
                actual = tab_ink(image, MONTH_BONUS_DAY_BOX, dx=dx)
                if expected and len(expected & actual) >= 0.72 * len(expected | actual):
                    return True
            return False
        if name in ("month_reward", "month_bonus_reward"):
            x, y = MONTH_REWARD_CONFIRM
            # 每日「获得奖励」×60 和累计「登录福利」×500 只共用图标、按钮和底层标签。
            return (yellow(image, (x + 40, y)) and match(name) and match(name + "_amount")
                    and match("month_reward_crystals")
                    and (match("month_reward_underlay")
                         or self.has(image, "month_reward_underlay", dy=MONTH_TAB_SHIFT)))
        if name == "contribution_reward":
            # 原参考图和实机画面归一化后，标题的纵向位置相差一像素。
            return match("contribution_underlay") and any(self.has(image, name, dy=dy) for dy in (0, -1, 1))
        if name == "work_dispatch_unavailable":
            return match("work_dispatch") and match("work_dispatch_disabled") and match("work_dispatch_cancel")
        if name == "tasks":
            return match("tasks") and match("tasks_selected") and yellow(image, (28, 16))
        if name == "tasks_other":
            return self.task_tab_target(image) is not None
        if name == "reward_expedition":
            return yellow(image, REWARD_CONFIRM) and self.expedition_tabs(image)
        if name == "reward_high":
            x, y = REWARD_CONFIRM
            # 光标或「确定」文字可能挡住按钮中间，保留两侧的底色校验。
            return (match(name) and match("tasks_underlay")
                    and (yellow(image, (x, y))
                         or (yellow(image, (x - 36, y)) and yellow(image, (x + 36, y)))))
        if name == "recommend_no_material":
            return match("recommend") and match("recommend_home") and not match("material_card")
        if name == "challenge":
            return match("challenge_active") and match("recommend_home")
        if name == "sortie_material_entry":
            return match("sortie_active") and match("sortie_material_card")
        if name in REWARD_UNDERLAYS:
            return match(name) and match(REWARD_UNDERLAYS[name])
        if name in {"mail", "recycle", "pool", "contribution", "expedition", "work", "materials"}:
            return match(name) and yellow(image, (28, 16))
        return match(name)

    def task_tab_target(self, image):
        if not yellow(image, (28, 16)) or not yellow(image, (122, 18)):
            return None
        if self.has(image, "tasks_category_inactive"):
            return TASKS_CATEGORY_POINT
        if self.has(image, "tasks") and not self.has(image, "tasks_selected"):
            return TASKS_TAB_POINT
        return None

    def benefit_state(self, image, page):
        if not self.page(image, page):
            return None

        x, y = BENEFIT_CLAIMS[page]
        if page == "month":
            if not self.has(image, "month_active"):
                return "inactive"
            if (self.has(image, "month_claim") and self.has(image, "month_amount")
                    and yellow(image, (x - 50, y)) and yellow(image, (x + 50, y))):
                return "claim"
            # 已领取按钮两侧是灰色底，避开中间的文字和卡片背景。
            for row in (y - 6, y, y + 6):
                for column in (x - 50, x + 50):
                    i = (row * WIDTH + column) * 3
                    low, high = min(image[i:i + 3]), max(image[i:i + 3])
                    if not (70 <= low <= high <= 175 and high - low <= 28):
                        return None
            return "done"

        # 避开按钮中央文字，在两侧检查可用的黄色底色。
        if yellow(image, (x - 22, y)) and yellow(image, (x + 22, y)):
            return "claim"
        if page == "sign":
            # 已签到时此处只剩下暗色背景。其它亮色状态留给日志核对。
            for row in (y - 6, y, y + 6):
                for column in (x - 24, x - 8, x + 8, x + 24):
                    i = (row * WIDTH + column) * 3
                    if max(image[i:i + 3]) >= 145:
                        return None
            return "done"
        return None

    def benefit_reward(self, image, confirm):
        if not yellow(image, confirm) or yellow(image, (28, 16)):
            return False
        # 福利页共用奖励弹窗样式，弹窗标题与确认按钮需要同时出现。
        return any(self.has(image, title) for title in ("pool_reward", "reward_high", "reward_medium"))
