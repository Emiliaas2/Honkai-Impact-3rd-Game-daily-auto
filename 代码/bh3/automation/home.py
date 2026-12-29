"""家园金币、远征和打工。"""

from .expedition import expedition_buttons
from .interaction import WaitTimeout
from .targets import (
    BACK,
    EXPEDITION_CLAIM,
    EXPEDITION_OFFSETS,
    HOME_GOLD_POINT,
    WORK_DISPATCH_CONFIRM,
)
from .vision import WORK_DISPATCH_CANCEL, full_gold_icon, yellow


class HomeTasks:
    def home(self):
        self.bridge("家园")
        self.home_screen()

    def home_screen(self):
        if "home_gold" in self.selected:
            self.execute_step("home_gold", self.home_gold)
        if self.selected & {"expedition_rewards", "expedition_dispatch"}:
            self.tap("家园远征入口", (430, 354), self.guard("home"))
            self.expedition_screen()
        if self.selected & {"work_rewards", "work_dispatch"}:
            self.tap("家园打工入口", (514, 354), self.guard("home"))
            self.work_screen()
        self.tap("家园返回舰桥", BACK, self.guard("home"))

    def work_screen(self):
        if "work_rewards" in self.selected:
            self.execute_step("work_rewards", self.work_rewards)
        if "work_dispatch" in self.selected:
            self.execute_step("work_dispatch", self.work_dispatch)
        self.tap("打工返回家园", BACK, self.guard("work"))

    def expedition_screen(self):
        if "expedition_rewards" in self.selected:
            self.execute_step("expedition_rewards", self.expedition_rewards)
        if "expedition_dispatch" in self.selected:
            self.execute_step("expedition_dispatch", self.expedition_dispatch)
        self.return_from_expedition()

    def return_from_expedition(self):
        # 「远征成功」提示存在时，游戏可能吞掉返回点击。
        back = self.guard("expedition", "expedition_notice_clear", point=BACK)
        home = self.guard("home")
        for label in ("远征返回家园", "重试远征返回家园"):
            self.tap(label, BACK, back)
            state, _ = self.wait("远征返回后的页面", home, back, timeout=8, stable_for=0.7)
            if state == 0:
                return
        raise RuntimeError("远征返回操作后仍停在远征列表。")

    def home_gold(self):
        home = self.guard("home")

        def gold(image):
            return home(image) and (self.v.has(image, "gold") or full_gold_icon(image, HOME_GOLD_POINT))

        absent = self.guard("home", "gold_absent")
        # 仅在家园页面持续可见时允许跳过未知图标，避免把加载画面当成无金币。
        index, _ = self.wait("家园金币图标状态", gold, absent, home, stable_for=0.65)
        if index == 0:
            self.tap("家园金币", HOME_GOLD_POINT, gold, hold=0.12)
            self.wait("金币图标消失", absent)
            self.wait("金币领取提示消失", self.guard("home", "home_notice_clear"))
        elif index == 1:
            self.report_result("home_gold", "已跳过", "当前没有可领金币。")
        else:
            self.report_result("home_gold", "已跳过", "未识别到金币图标状态，未点击。")

    def expedition_rewards(self):
        # 最后一次只核对列表，不能再点击。
        limit = 12
        for claimed in range(limit + 1):
            _, frame = self.wait("远征列表", self.guard("expedition"))
            row = next((dy for dy in EXPEDITION_OFFSETS if self.v.has(frame, "expedition_claim", dy=dy)), None)
            if row is None:
                return
            if claimed == limit:
                raise RuntimeError("远征领奖次数达到单轮上限，仍有可领行，请检查列表。")
            point = EXPEDITION_CLAIM[0], EXPEDITION_CLAIM[1] + row
            self.tap("领取已完成远征", point, lambda image: self.v.page(image, "expedition")
                     and self.v.has(image, "expedition_claim", dy=row) and yellow(image, point))
            self.dismiss_reward("reward_expedition", "远征奖励确定")

    def expedition_dispatch(self):
        expedition = self.guard("expedition")
        dialog = self.guard("expedition_dispatch")

        def ready(image):
            return expedition(image) and not self.v.has(image, "expedition_success")

        def can_dispatch(image):
            return (ready(image) and yellow(image, (616, 353))
                    and expedition_buttons(self.v, image, "expedition_new") > 0)

        def active_count(image):
            return expedition_buttons(self.v, image, "expedition_active")

        _, frame = self.wait("远征派遣状态", ready)
        if not can_dispatch(frame):
            self.report_result("expedition_dispatch", "已跳过", "当前没有识别到可开始远征的状态。")
            return
        before = active_count(frame)
        self.tap("一键远征", (616, 353), lambda image: can_dispatch(image) and active_count(image) == before)

        def success_banner(image):
            return expedition(image) and not dialog(image) and self.v.has(image, "expedition_success")

        def new_button(image):
            # 原有的灰色按钮不能证明本次派遣成功。
            return expedition(image) and not dialog(image) and active_count(image) > before

        def observe_result(delay):
            try:
                branch, _ = self.wait("远征派遣结果", success_banner, new_button, timeout=delay + 10,
                                      stable_for=lambda image: 0 if self.v.has(image, "expedition_success") else 0.45)
            except WaitTimeout as error:
                reason = "等待远征派遣结果超时，未看到「远征成功」提示或新增的「远征中」按钮，不重复派遣。"
                self.report_result("expedition_dispatch", "失败", reason)
                raise RuntimeError(f"远征派遣失败。{reason}") from error
            reason = "已显示远征成功提示。" if branch == 0 else "已出现新的「远征中」按钮。"
            self.report_result("expedition_dispatch", "已完成", reason)

        if not self.confirm_expedition(observe=observe_result):
            self.report_result("expedition_dispatch", "已跳过", "单步调试中取消了派遣。")

    def confirm_expedition(self, *, observe=None):
        return self.confirm_resource("远征派遣", self.guard("expedition_dispatch"), (446, 336), (222, 336),
                                     observe=observe)

    def work_rewards(self):
        claim = self.guard("work", "work_claim", (625, 361))
        done = self.guard("work", "work_none")
        index, _ = self.wait("家园打工奖励状态", claim, done)
        if index == 0:
            self.tap("领取打工奖励", (625, 361), claim)
            self.dismiss_reward("work_reward", "打工奖励确定")
            self.wait("打工奖励已领取", done)

    def work_dispatch(self):
        def on_map(image):
            return self.v.page(image, "work") and not self.v.has(image, "work_success")

        _, frame = self.wait("打工派遣状态", on_map)
        if not yellow(frame, (534, 361)):
            self.report_result("work_dispatch", "已跳过", "一键打工按钮当前不可用。")
            return
        before = self.v.work_clocks(frame)
        self.tap("一键打工", (534, 361), lambda image: on_map(image) and yellow(image, (534, 361)))
        if not self.work_dialog():
            return

        def dispatched(image):
            return self.v.page(image, "work") and (
                self.v.has(image, "work_success") or self.v.work_clocks(image) > before
            )

        _, result = self.wait("打工派遣成功提示或新增倒计时", dispatched, stable_for=0.45)
        self.wait("打工派遣提示消失", self.guard("work", "work_notice_clear"))
        reason = "已显示派遣成功提示。" if self.v.has(result, "work_success") else "地图上已出现新的打工倒计时。"
        self.report_result("work_dispatch", "已完成", reason)

    def work_dialog(self):
        x, y = WORK_DISPATCH_CONFIRM
        ready = self.guard("work_dispatch", point=(x + 35, y))
        state, _ = self.wait("打工确认状态", self.guard("work_dispatch_unavailable"), ready, stable_for=0.45)
        if state == 0:
            self.cancel_unavailable_work()
            return False
        if not self.confirm_resource("派遣打工", self.guard("work_dispatch"), WORK_DISPATCH_CONFIRM,
                                     WORK_DISPATCH_CANCEL):
            self.report_result("work_dispatch", "已跳过", "单步调试中取消了派遣。")
            return False
        return True

    def cancel_unavailable_work(self):
        self.tap("无可派遣打工，取消", WORK_DISPATCH_CANCEL, self.guard("work_dispatch_unavailable"))
        self.wait("取消后的打工页", self.guard("work", point=BACK))
        self.report_result("work_dispatch", "已跳过", "当前没有可派遣的打工项目。")
