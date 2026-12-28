"""领取商城周期页的免费吼姆秘宝。"""

from bh3.storage.shop_reward import DEFAULT_STATE, claimed, mark_claimed, shop_week

from .interaction import WaitTimeout
from .targets import BRIDGE, CONFIRM, MAIN, SHOP_FREE, SHOP_GIFTS, SHOP_PERIOD


class ShopTasks:
    # 离线预演和回放只使用传入的周状态，不读写真实领取记录。
    shop_record = DEFAULT_STATE
    shop_claimed = False

    def shop_reward(self, *, in_shop=False):
        if self.shop_record is not None:
            self.shop_claimed = claimed(shop_week(), self.shop_record)
        if self.shop_claimed:
            if self.trace:
                self.trace.record("商城周记录", "本周已领取")
            self.report_result("shop_reward", "已跳过", "本周已领取吼姆秘宝。")
            if in_shop:
                self.tap("商城返回舰桥", MAIN, self.guard("shop", point=MAIN))
            return
        if not in_shop:
            self.tap("舰桥 商城", BRIDGE["商城"], self.guard("shop_entry"))
        self.shop_screen()

    def shop_screen(self):
        hot = self.guard("shop_hot")
        gifts = self.guard("shop_gifts")
        period = self.guard("shop_period")
        _, frame = self.wait("商城热销、礼包或周期页", hot, gifts, period)
        if hot(frame):
            self.tap("商城 礼包", SHOP_GIFTS, hot)
            _, frame = self.wait("礼包分类", gifts, period)
        if gifts(frame):
            self.tap("商城 周期", SHOP_PERIOD, gifts)

        free = self.guard("shop_free")
        taken = self.guard("shop_taken")
        state, _ = self.wait("周期页吼姆秘宝", free, taken, period, stable_for=0.65)
        week = shop_week()
        if state == 0:
            self.claim_shop_chest(week, free, taken)
        elif state == 1:
            self.save_shop_claim(week)
            self.report_result("shop_reward", "已跳过", "吼姆秘宝本周限购已满，已记录本周领取。")
        else:
            self.report_result("shop_reward", "已跳过", "未核对到吼姆秘宝的限购状态和免费按钮，未领取。")
        self.tap("商城返回舰桥", MAIN, self.guard("shop_period", point=MAIN))
        self.wait("商城返回后的舰桥", self.guard("bridge"))

    def claim_shop_chest(self, week, free, taken):
        dialog = self.v.shop_reward_dialog
        clicked = needs_confirm = False

        def observe_result(delay):
            nonlocal clicked, needs_confirm
            clicked = True
            try:
                state, _ = self.wait("吼姆秘宝领取结果", dialog, taken, timeout=delay + 10,
                                     sample_at=(0.4, 1.2, 2.5))
            except WaitTimeout as error:
                raise RuntimeError("等待商城奖励超时。已点击一次免费，请核对游戏画面，不重复点击。") from error
            self.save_shop_claim(week)
            needs_confirm = state == 0

        def ready(image):
            if self.shop_record is not None and shop_week() != week:
                raise RuntimeError("商城已到每周刷新时间，请重新打开商城后再领取。")
            return free(image)

        try:
            self.tap("吼姆秘宝 免费", SHOP_FREE, ready, observe=observe_result)
            if needs_confirm:
                self.tap("吼姆秘宝奖励确定", CONFIRM, dialog)
                self.wait("奖励确定后的周期页", self.guard("shop_period"), stable_for=0.5)
        except (RuntimeError, OSError) as error:
            if clicked:
                self.report_result("shop_reward", "待核对", str(error))
            raise
        self.report_result("shop_reward", "已完成", "已领取本周吼姆秘宝。")

    def save_shop_claim(self, week):
        if self.shop_record is not None:
            try:
                mark_claimed(week, self.shop_record)
            except OSError as error:
                raise RuntimeError(f"已确认领取，但无法保存商城周记录。{error}") from error
        self.shop_claimed = True
