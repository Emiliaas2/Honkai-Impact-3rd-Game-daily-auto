"""舰团委托、奖池与贡献奖励。"""

from bh3.storage.weekly_reward import FLEET_STATE, claimed, mark_claimed, reward_week

from .resources import commissions_left
from .targets import BACK, CONFIRM, MAIN, RECYCLE_FIRST, RECYCLE_SUBMIT, TIER_OFFSETS
from .vision import yellow


class FleetTasks:
    fleet_record = FLEET_STATE
    fleet_claimed = False

    def commissions(self):
        first_card = self.guard("recycle", "recycle_first_card")
        first_selected = self.guard("recycle", "recycle_first_selected")

        def can_submit(image):
            return (first_selected(image) and self.v.has(image, "recycle_submit")
                    and yellow(image, RECYCLE_SUBMIT))

        expected = None
        for submitted in range(self.args.commissions):
            progress = f"已提交 {submitted}/{self.args.commissions} 次。"
            stopped = "部分完成" if submitted else "已跳过"
            _, before = self.wait("回收委托列表", self.guard("recycle"))
            if not first_card(before):
                self.report_result("commissions", "待核对", progress + "未识别到第一个材料。")
                return
            if not first_selected(before):
                self.tap("选中第一个回收材料", RECYCLE_FIRST, first_card)
                _, before = self.wait("第一个回收材料已选中", first_selected)
            if not can_submit(before):
                self.report_result("commissions", stopped, progress + "第一个材料不可提交，跳过剩余委托。")
                return
            remaining = commissions_left(before)
            if remaining is None:
                raise RuntimeError(progress + "无法读取委托剩余次数，未提交。")
            if expected is not None and remaining != expected:
                raise RuntimeError(progress + "委托次数与上次结果不一致，停止后续提交。")
            if remaining == 0:
                self.report_result("commissions", stopped, progress + "今日委托次数已用完。")
                return
            self.tap("打开回收委托确认", RECYCLE_SUBMIT,
                     lambda image: can_submit(image) and commissions_left(image) == remaining)
            if not self.confirm_commission():
                self.wait("取消后的回收委托列表", self.guard("recycle"))
                self.report_result("commissions", stopped, progress + "单步调试中取消了后续提交。")
                return
            self.dismiss_reward("recycle_reward", "放入舰团奖励池")
            expected = remaining - 1
            self.wait("委托剩余次数更新", lambda image: self.v.page(image, "recycle")
                      and commissions_left(image) == expected, stable_for=0.45)
            self.log(f"委托剩余次数 {remaining} → {remaining - 1}。", flush=True)
            if remaining == 1 and submitted + 1 < self.args.commissions:
                self.report_result("commissions", "部分完成", f"已提交 {submitted + 1}/{self.args.commissions} 次。今日次数已用完。")
                return
        self.report_result("commissions", "已完成", f"已提交 {self.args.commissions} 次。")

    def confirm_commission(self):
        return self.confirm_resource("提交当前委托", self.guard("recycle_confirm"), (429, 298), (248, 298))

    def fleet(self):
        if "fleet_contribution" in self.selected and self.fleet_record is not None:
            self.fleet_claimed = claimed(reward_week(), self.fleet_record)
        skip = "fleet_contribution" in self.selected and self.fleet_claimed
        if skip and self.trace:
            self.trace.record("舰团贡献周记录", "本周已领取")
        if not skip or self.selected & {"commissions", "fleet_pool"}:
            self.bridge("舰团")
            self.fleet_hall()
        if skip:
            self.report_result("fleet_contribution", "已跳过", "本周舰团贡献最高档已领取。")

    def contribution_pending(self):
        return "fleet_contribution" in self.selected and not self.fleet_claimed

    def fleet_hall(self):
        if self.selected & {"commissions", "fleet_pool"}:
            self.tap("委托回收入口", (266, 353), self.guard("hall"))
            self.recycle_screen()
            if "fleet_pool" not in self.selected and not self.contribution_pending():
                return
        if self.contribution_pending():
            self.tap("舰团贡献入口", (499, 353), self.guard("hall"))
            self.contribution_screen()
        else:
            self.tap("舰团主菜单", MAIN, self.guard("hall"))

    def contribution_screen(self):
        if self.contribution_pending():
            self.execute_step("fleet_contribution", self.contributions)
        self.tap("舰团主菜单", MAIN, self.guard("contribution"))

    def recycle_screen(self):
        if "commissions" in self.selected:
            self.execute_step("commissions", self.commissions)
        if "fleet_pool" in self.selected:
            self.execute_step("fleet_pool", self.fleet_pool)
        elif self.contribution_pending():
            self.tap("委托回收返回舰团大厅", BACK, self.guard("recycle"))
        else:
            self.tap("委托回收主菜单", MAIN, self.guard("recycle"))

    def fleet_pool(self):
        self.tap("舰团奖池入口", (636, 123), self.guard("recycle"))
        self.pool_screen()

    def pool_screen(self):
        claim = self.guard("pool", "pool_claim", (485, 344))
        done = self.guard("pool", "pool_done")
        index, _ = self.wait("舰团奖池状态", claim, done)
        if index == 0:
            self.tap("领取舰团奖池", (485, 344), claim)
            self.dismiss_reward("pool_reward", "舰团奖池奖励确定")
            self.wait("舰团奖池已领取", done)
        self.tap("返回舰团大厅", BACK, done)

    def contributions(self):
        reward = self.guard("contribution_reward", point=CONFIRM)
        week = reward_week()
        top = TIER_OFFSETS[0]
        _, frame = self.wait("舰团贡献档位", self.guard("contribution"), stable_for=0.5)
        # 先领低档，每档至多点一次，避免顶档先完成后遗漏其他奖励。
        for offset in reversed(TIER_OFFSETS):
            if self.v.tier_reached(frame, top) and self.v.tier_done(frame, top):
                break
            if not self.v.tier_available(frame, offset):
                continue
            self.tap("舰团贡献奖励档位", (39, 286 + offset),
                     lambda image: self.v.tier_available(image, offset))

            def received(image):
                return self.v.page(image, "contribution") and self.v.tier_done(image, offset)

            result, frame = self.wait("舰团贡献领取结果", reward, received)
            if result == 0:
                self.dismiss_reward("contribution_reward", "舰团贡献奖励确定")
                _, frame = self.wait("舰团贡献档位已领取", received)

        if self.v.tier_reached(frame, top):
            if not self.v.tier_done(frame, top):
                self.report_result("fleet_contribution", "待核对", "未识别到 5000 档水晶或已领绿勾。")
                return
            if self.fleet_record is not None:
                mark_claimed(week, self.fleet_record)
            self.fleet_claimed = True
            self.report_result("fleet_contribution", "已完成", "已核对 5000 档绿勾，本周舰团贡献奖励已领完。")
