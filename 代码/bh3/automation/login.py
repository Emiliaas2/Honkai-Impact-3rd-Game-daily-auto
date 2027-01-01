"""登录福利和中止后的页面恢复。"""

from .arena_vision import arena_page
from .steps import STEP_BY_KEY
from .targets import (
    BACK,
    BENEFIT_TABS,
    BENEFIT_TIMEOUT,
    CONFIRM,
    ENTER_GAME,
    LOGIN_TIMEOUT,
    MAIN,
    MONTH_LOGIN_TAB,
    RESUME_MAIN_PAGES,
)
from .vision import (
    BENEFIT_CLAIMS,
    LOGIN_EVENT_CLOSE,
    MONTH_BONUS_CLAIM,
    MONTH_REWARD_CONFIRM,
    SIGN_REWARD_CONFIRM,
    WEEKLY_SETTLEMENT_CLOSE,
    WORK_DISPATCH_CANCEL,
    yellow,
)


class LoginTasks:
    def start(self):
        ready_pages = ("bridge", "sign", "month", "sign_reward", "month_reward", "login_overlay",
                       "recommend_no_material", "month_bonus_reward")
        pages = (*ready_pages, "login")
        entry = [self.guard(page) for page in pages]
        recovery = ()
        if getattr(self.args, "resume", False):
            if "expedition_rewards" in self.selected:
                recovery = ("reward_expedition",)
                entry.append(self.guard("reward_expedition"))
            if self.selected & {"early_tasks", "daily_rewards"}:
                recovery += ("reward_high",)
                entry.append(self.guard("reward_high"))
            subpages = (*RESUME_MAIN_PAGES, "home", "work")
            recovery += subpages
            entry.extend(self.guard(page, point=MAIN if page in RESUME_MAIN_PAGES else BACK) for page in subpages)
            if "fleet_contribution" in self.selected:
                recovery += ("contribution_reward",)
                entry.append(self.guard("contribution_reward", point=CONFIRM))
            if "work_dispatch" in self.selected:
                recovery += ("work_dispatch_unavailable", "work_dispatch")
                entry.append(self.guard("work_dispatch_unavailable"))
                entry.append(self.guard("work_dispatch", "work_dispatch_cancel"))
            self.log("正在识别当前游戏页面。若停在未识别的弹窗，请先在游戏中处理。", flush=True)
        if self.selected == {"shop_reward"} and "shop" not in recovery:
            recovery += ("shop",)
            entry.append(self.guard("shop", point=MAIN))
        if self.selected == {"arena_sweep"} or getattr(self.args, "resume", False):
            recovery += ("arena",)
            entry.append(arena_page)
        if self.selected == {"arena_sweep"} and self.arena_open():
            recovery += ("challenge",)
            entry.append(self.guard("challenge"))
        self.log("正在识别进入游戏入口。若游戏要求输入账号或完成验证，请在游戏窗口处理。", flush=True)
        current, frame = self.wait("进入游戏入口或游戏内页面", *entry, timeout=LOGIN_TIMEOUT,
                                   stable_for=1, during_login=True)
        page = (pages + recovery)[current]
        if page == "challenge":
            self.execute_step("arena_sweep", lambda: self.challenge_entry(frame))
            self.selected -= {"arena_sweep"}
            return True
        if page == "shop" and self.selected == {"shop_reward"}:
            self.execute_step("shop_reward", lambda: self.shop_reward(in_shop=True))
            self.selected -= {"shop_reward"}
            return True
        if page == "arena":
            if self.selected == {"arena_sweep"} and self.arena_open():
                self.execute_step("arena_sweep", self.arena_screen)
                self.selected -= {"arena_sweep"}
            else:
                self.tap("记忆战场返回舰桥", MAIN, arena_page)
                self.wait("舰桥", entry[0])
            page = "bridge"
        if page in recovery:
            if page == "reward_high":
                self.dismiss_reward("reward_high", "续跑前确认任务奖励")
                page = "tasks"
            if page == "reward_expedition":
                self.dismiss_reward("reward_expedition", "远征奖励确定")
                page = "expedition"
            if page == "contribution_reward":
                self.dismiss_reward("contribution_reward", "舰团贡献奖励确定")
                page = "contribution"
            if page == "work_dispatch":
                # 先取消旧弹窗，回到地图重新记录派遣前的小钟数量。
                self.tap("续跑前取消旧打工确认", WORK_DISPATCH_CANCEL,
                         self.guard("work_dispatch", "work_dispatch_cancel"))
                page = "work"
            elif page == "work_dispatch_unavailable":
                self.execute_step("work_dispatch", self.cancel_unavailable_work)
                self.selected -= {"work_dispatch"}
                page = "work"
            if page == "work":
                self.tap("续跑前从打工返回家园", BACK, self.guard("work", point=BACK))
                page = "home"
            point = BACK if page == "home" else MAIN
            self.tap("续跑前返回舰桥", point, self.guard(page, point=point))
            self.wait("舰桥", entry[0])
            page = "bridge"
        if page == "login":
            self.tap("进入游戏", ENTER_GAME, self.guard("login"), during_login=True)
            self.last = None
            current, frame = self.wait("登录后的页面", *(self.guard(item) for item in ready_pages),
                                       timeout=LOGIN_TIMEOUT, stable_for=2, during_login=True)
            page = ready_pages[current]
        reward_steps = {"sign_reward": "sign", "month_reward": "month", "month_bonus_reward": "month"}
        while page in reward_steps and reward_steps[page] not in self.selected:
            self.log("游戏已打开，请完成当前提示。请手动确认未勾选的福利奖励，确认后自动继续。", flush=True)
            following = [item for item in ready_pages if item != page]
            current, frame = self.wait("手动确认福利奖励", *(self.guard(item) for item in following),
                                       timeout=LOGIN_TIMEOUT, stable_for=1, during_login=True)
            page = following[current]
        if page == "recommend_no_material":
            self.leave_recommendation()
            self.selected -= {"material_sweep"}
            page = "bridge"
        if page == "sign_reward":
            return self.login_sign(pending_reward=True)
        if page == "sign" and not yellow(frame, BACK):
            return self.login_sign()
        if page in ("month_reward", "month_bonus_reward") or (page == "month" and not yellow(frame, BACK)):
            if "sign" in self.selected:
                self.report_result("sign", "已跳过", "当前已在登录弹出的月卡页。")
            return self.login_month(page)
        if page in BENEFIT_TABS:
            self.login_benefits(page)
        else:
            reason = ("当前已在登录弹窗，本轮没有待处理的福利页。" if page == "login_overlay"
                      else "当前已在舰桥，本轮没有经过登录弹出的福利页。")
            for key in BENEFIT_TABS:
                if key in self.selected:
                    self.report_result(key, "已跳过", reason)
            if page == "login_overlay":
                self.close_login_popups()
        return True

    def login_sign(self, *, pending_reward=False):
        if "sign" in self.selected:
            action = self.confirm_sign_reward if pending_reward else lambda: self.claim_sign(login_popup=True)
            self.execute_step("sign", action)
        if "month" in self.selected:
            month_tab = self.guard("sign", "month_login_tab")
            manual = "sign" not in self.selected
            if manual and not month_tab(self.last):
                self.log("游戏已打开，请完成当前提示。未勾选签到，请手动处理签到页，随后自动继续。", flush=True)
            state, _ = self.wait("签到后的月卡、登录弹窗或舰桥", self.guard("month"), month_tab,
                                 self.guard("login_overlay"), self.guard("bridge"), self.guard("month_reward"),
                                 self.guard("month_bonus_reward"),
                                 timeout=LOGIN_TIMEOUT if manual else BENEFIT_TIMEOUT)
            if state in (4, 5):
                return self.login_month("month_reward" if state == 4 else "month_bonus_reward")
            if state == 1:
                self.tap("切换到月卡福利", MONTH_LOGIN_TAB, month_tab)
            if state < 2:
                return self.login_month()
            reason = ("签到后直接出现登录弹窗，本轮没有月卡领取页。" if state == 2
                      else "签到后已进入舰桥，当前没有月卡福利页。")
            self.report_result("month", "已跳过", reason)
            if state == 2:
                self.close_login_popups()
            return True
        return self.finish_login_benefits("sign")

    def login_month(self, page="month"):
        if "month" in self.selected:
            actions = {"month": self.claim_month, "month_reward": self.confirm_month_reward,
                       "month_bonus_reward": self.confirm_month_bonus}
            self.execute_step("month", actions[page])
        return self.finish_login_benefits("month")

    def finish_login_benefits(self, page):
        if not self.selected - BENEFIT_TABS.keys():
            if self.v.page(self.last, "login_overlay"):
                self.close_login_popups()
            self.log("本轮登录福利流程结束。", flush=True)
            return False
        self.wait_for_login_bridge(page)
        return True

    def wait_for_login_bridge(self, page):
        bridge = self.guard("bridge")
        popup = self.guard("login_overlay")

        def back(image):
            return yellow(image, BACK) and any(self.v.page(image, key) for key in BENEFIT_TABS)

        manual = page not in self.selected or (page == "sign" and "month" not in self.selected)
        if manual and not (bridge(self.last) or popup(self.last) or back(self.last)):
            self.log("游戏已打开，请完成当前提示。若停在未勾选的福利页，请手动处理，随后自动继续。", flush=True)
        state, _ = self.wait("登录福利后的舰桥、登录弹窗或福利页", bridge, popup, back,
                             timeout=LOGIN_TIMEOUT if manual else 20)
        if state == 2:
            self.tap("关闭登录福利页", BACK, back)
            state, _ = self.wait("关闭福利后的舰桥或登录弹窗", bridge, popup, timeout=20)
        if state == 1:
            self.close_login_popups()

    def close_login_popups(self):
        bridge = self.guard("bridge")
        event = self.guard("login_event")
        weekly = self.guard("weekly_settlement")
        if weekly(self.last):
            self.tap("关闭超弦空间结算", WEEKLY_SETTLEMENT_CLOSE, weekly,
                     already_there=lambda image: event(image) or bridge(image))
            state, _ = self.wait("周结算后的活动弹窗或舰桥", event, bridge, timeout=20, stable_for=0.65)
            if state == 1:
                return
        self.tap("关闭登录活动弹窗", LOGIN_EVENT_CLOSE, event, already_there=bridge)
        self.wait("活动弹窗关闭后的舰桥", bridge, timeout=20)

    def confirm_sign_reward(self):
        self.tap("签到奖励确定", SIGN_REWARD_CONFIRM, self.guard("sign_reward"))
        self.wait("签到奖励弹窗关闭", lambda image: not self.v.has(image, "sign_reward"),
                  timeout=BENEFIT_TIMEOUT)

    def login_benefits(self, page):
        for key, tab in BENEFIT_TABS.items():
            if key not in self.selected:
                continue
            if key == "month" and self.v.page(self.last, "login_overlay"):
                self.report_result("month", "已跳过", "签到后直接出现登录弹窗，本轮没有月卡领取页。")
                break
            if page != key:
                self.tap("切换到" + STEP_BY_KEY[key].label, tab, self.guard(page))
                page = key
            self.execute_step(key, self.claim_sign if key == "sign" else self.claim_month)
        self.wait_for_login_bridge(page)

    def claim_sign(self, *, login_popup=False):
        label = STEP_BY_KEY["sign"].label

        def claim(frame):
            return self.v.benefit_state(frame, "sign") == "claim"

        def done(frame):
            return self.v.benefit_state(frame, "sign") == "done"

        state, _ = self.wait(label + "状态", claim, done, timeout=BENEFIT_TIMEOUT)
        if state:
            self.sign_already_claimed = True
            self.report_result("sign", "已跳过", "当前没有可领的签到奖励。")
            return

        self.tap(label, BENEFIT_CLAIMS["sign"], claim)

        def reward(frame):
            return self.v.benefit_reward(frame, CONFIRM)

        completed = (done,)
        if login_popup:
            completed += (self.guard("month"), self.guard("login_overlay"), self.guard("bridge"))
        state, _ = self.wait(label + "结果", self.guard("sign_reward"), reward, *completed,
                             timeout=BENEFIT_TIMEOUT)
        if state == 0:
            self.confirm_sign_reward()
        elif state == 1:
            self.tap(label + "奖励确定", CONFIRM, reward)
            self.wait(label + "已领取", *completed, timeout=BENEFIT_TIMEOUT)

    def claim_month(self):
        def claim(frame):
            return self.v.benefit_state(frame, "month") == "claim"

        def done(frame):
            return self.v.benefit_state(frame, "month") == "done"

        def inactive(frame):
            return self.v.benefit_state(frame, "month") == "inactive"

        state, _ = self.wait("月卡领取状态", claim, self.guard("month_bonus"), done, inactive,
                             timeout=BENEFIT_TIMEOUT)
        if state == 1:
            return self.claim_month_bonus()
        if state:
            reason = "月卡奖励今日已领取。" if state == 2 else "未识别到有效月卡。"
            self.report_result("month", "已跳过", reason)
            return

        self.tap("月卡领取 ×60", BENEFIT_CLAIMS["month"], claim)
        state, _ = self.wait("月卡领取结果", self.guard("month_reward"), self.guard("month_bonus"), self.month_received,
                             timeout=BENEFIT_TIMEOUT)
        if state == 0:
            self.confirm_month_reward()
        elif state == 1:
            self.claim_month_bonus()

    def month_received(self, frame):
        return (self.v.benefit_state(frame, "month") == "done"
                or self.v.page(frame, "login_overlay") or self.v.page(frame, "bridge"))

    def confirm_month_reward(self):
        self.tap("月卡奖励确定", MONTH_REWARD_CONFIRM, self.guard("month_reward"))
        state, _ = self.wait("月卡确认后的页面", self.guard("month_bonus"), self.month_received,
                             timeout=BENEFIT_TIMEOUT)
        if state == 0:
            self.claim_month_bonus()

    def claim_month_bonus(self):
        self.tap("月卡累计15天领取 ×500", MONTH_BONUS_CLAIM, self.guard("month_bonus"))
        self.confirm_month_bonus()

    def confirm_month_bonus(self):
        self.tap("月卡累计奖励确定", MONTH_REWARD_CONFIRM, self.guard("month_bonus_reward"))
        self.wait("月卡累计奖励确认后的页面", self.month_received, timeout=BENEFIT_TIMEOUT)
