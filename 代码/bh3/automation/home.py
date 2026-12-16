"""家园金币、远征和打工。"""

from .expedition import read_expedition
from .resources import food_balance, projected_food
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
        for _ in range(12):
            _, frame = self.wait("远征列表", self.guard("expedition"))
            row = next((dy for dy in EXPEDITION_OFFSETS if self.v.has(frame, "expedition_claim", dy=dy)), None)
            if row is None:
                return
            point = EXPEDITION_CLAIM[0], EXPEDITION_CLAIM[1] + row
            self.tap("领取已完成远征", point, lambda image: self.v.page(image, "expedition")
                     and self.v.has(image, "expedition_claim", dy=row) and yellow(image, point))
            self.dismiss_reward("reward_expedition", "远征奖励确定")
        raise RuntimeError("远征领奖次数达到单轮上限，请检查列表。")

    def expedition_dispatch(self):
        expedition = self.guard("expedition")
        dialog = self.guard("expedition_dispatch")

        def can_dispatch(image):
            return expedition(image) and yellow(image, (616, 353)) and any(
                self.v.has(image, "expedition_new", dy=offset) for offset in EXPEDITION_OFFSETS
            )

        def active_count(image):
            return sum(self.v.has(image, "expedition_active", dy=offset) for offset in EXPEDITION_OFFSETS)

        _, frame = self.wait("远征派遣状态", expedition)
        if not can_dispatch(frame):
            self.report_result("expedition_dispatch", "已跳过", "当前没有识别到可开始远征的状态。")
            return
        before = read_expedition(frame)
        if before is None:
            raise RuntimeError("无法读取派遣前的远征额度，未点击一键远征。")
        active_before = active_count(frame)
        self.log(f"远征派遣前 · {before}，远征中 {active_before} 项。", flush=True)
        self.tap("一键远征", (616, 353), lambda image: can_dispatch(image) and read_expedition(image) == before)
        if not self.confirm_expedition():
            self.report_result("expedition_dispatch", "已跳过", "单步调试中取消了派遣。")
            return

        after = None
        active_after = None

        def confirmed(image):
            nonlocal after, active_after
            if not expedition(image) or dialog(image):
                after = active_after = None
                return False
            previous = after
            after = read_expedition(image)
            active_after = active_count(image)
            # 额度变化时重新计时，列表增加不能代替额度下降。
            return (after is not None and before.spent(after) is not None
                    and (previous is None or before.spent(previous) is None or previous == after))

        def stability(image):
            # 新增项目佐证数字，未看到新增时多等两帧，防止过渡画面误判。
            return 0.45 if active_count(image) > active_before else 0.9

        def summary():
            counts = f"远征中 {active_before} → {active_after} 项。" if active_after is not None else ""
            return f"派遣前{before}。派遣后{after or '读数不完整'}。{counts}"

        try:
            self.wait("远征派遣结果", confirmed, stable_for=stability)
        except (RuntimeError, OSError) as error:
            reason = f"{error} {summary()}"
            if self.last is not None and dialog(self.last):
                reason += " 最后一张截图仍显示派遣确认框。"
            elif after is not None and before.spent(after) is None:
                reason += f" 额度差值 {before.quota - after.quota}，未通过消耗校验。"
            self.report_result("expedition_dispatch", "待核对", reason)
            raise RuntimeError(f"远征派遣结果待核对。{reason}") from error
        reason = f"{summary()}远征额度消耗 {before.spent(after)} 点。"
        if active_after > active_before:
            reason += "列表也出现了新的远征中项目。"
        self.report_result("expedition_dispatch", "已完成", reason)

    def confirm_expedition(self):
        return self.confirm_resource("远征派遣", self.guard("expedition_dispatch"), (446, 336), (222, 336))

    def work_rewards(self):
        claim = self.guard("work", "work_claim", (625, 361))
        done = self.guard("work", "work_none")
        index, _ = self.wait("家园打工奖励状态", claim, done)
        if index == 0:
            self.tap("领取打工奖励", (625, 361), claim)
            self.dismiss_reward("work_reward", "打工奖励确定")
            self.wait("打工奖励已领取", done)

    def work_dispatch(self):
        _, frame = self.wait("打工派遣状态", self.guard("work"))
        if not yellow(frame, (534, 361)):
            self.report_result("work_dispatch", "已跳过", "一键打工按钮当前不可用。")
            return
        ready = self.guard("work", point=(534, 361))
        if food_balance(frame) is None:
            _, frame = self.wait("打工顶部饭团余额", lambda image: ready(image) and food_balance(image) is not None,
                                 stable_for=0.45, timeout=3)
        balance = food_balance(frame)
        self.tap("一键打工", (534, 361), lambda image: ready(image) and food_balance(image) == balance)
        self.work_dialog(frame)

    def work_dialog(self, frame):
        x, y = WORK_DISPATCH_CONFIRM
        ready = self.guard("work_dispatch", point=(x + 35, y))
        unavailable = self.guard("work_dispatch_unavailable")
        balance = food_balance(frame)
        # 只重读确认框，不重开弹窗，也不重复发送确认。
        for attempt in range(3):
            state, dialog = self.wait("打工确认状态", unavailable, ready, stable_for=0.45)
            if state == 0:
                self.cancel_unavailable_work()
                return
            after = projected_food(dialog)
            if balance is not None and after is not None and after < balance:
                break
            values = (("顶部余额", balance), ("预计余额", after))
            detail = "，".join(f"{key} {value if value is not None else '未识别'}" for key, value in values)
            if attempt < 2:
                self.log(f"重新读取饭团 {attempt + 1}/2 · {detail}", flush=True)
        else:
            raise RuntimeError(f"饭团核对失败，{detail}，未确认打工派遣。")
        if self.confirm_resource("派遣打工", self.guard("work_dispatch"), WORK_DISPATCH_CONFIRM, WORK_DISPATCH_CANCEL,
                                 verify=lambda image: projected_food(image) == after):
            self.wait("饭团余额更新", lambda image: self.v.page(image, "work")
                      and food_balance(image) == after, stable_for=0.45)
            self.wait("打工派遣提示消失", self.guard("work", "work_notice_clear"))
            self.report_result("work_dispatch", "已完成", f"饭团 {balance} → {after}，消耗 {balance - after}。")
        else:
            self.report_result("work_dispatch", "已跳过", "单步调试中取消了派遣。")

    def cancel_unavailable_work(self):
        self.tap("无可派遣打工，取消", WORK_DISPATCH_CANCEL, self.guard("work_dispatch_unavailable"))
        self.wait("取消后的打工页", self.guard("work", point=BACK))
        self.report_result("work_dispatch", "已跳过", "当前没有可派遣的打工项目。")
