"""日常流程的点击位置、按键和等待常量。"""

from .vision import REWARD_CONFIRM, TOP_TIER_OFFSET

BACK = (31, 18)
MAIN = (122, 18)
ENTER_GAME = (340, 283)
CONFIRM = REWARD_CONFIRM
WORK_DISPATCH_CONFIRM = (433, 329)
BENEFIT_TABS = {"sign": (46, 62), "month": (46, 143)}
MONTH_LOGIN_TAB = (46, 102)
BENEFIT_TIMEOUT = 18
LOGIN_TIMEOUT = 300
BRIDGE = {"任务": (34, 63), "邮件": (54, 169), "商城": (52, 242), "舰团": (458, 347),
          "家园": (573, 347), "出击": (626, 179)}
SHOP_GIFTS = (99, 108)
SHOP_PERIOD = (99, 188)
SHOP_FREE = (199, 219)
SHOP_CONFIRM = (340, 313)
HOME_GOLD_POINT = (190, 75)  # 33 号关键帧标记的中心。
RECYCLE_FIRST = (69, 123)
RECYCLE_SUBMIT = (503, 345)
TIER_OFFSETS = (TOP_TIER_OFFSET, -119, -59, 0, 59)
EXPEDITION_OFFSETS = (0, 67, 134, 201)
EXPEDITION_CLAIM = (501, 132)
LEFT_MOUSE = 0x01
F7, F8, F9, ESC = 0x76, 0x77, 0x78, 0x1B
RESUME_MAIN_PAGES = ("tasks", "tasks_other", "shop", "hall", "recycle", "pool", "contribution", "expedition", "materials")
