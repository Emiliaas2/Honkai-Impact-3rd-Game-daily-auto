"""舰团委托、奖池与贡献奖励。"""

from .interaction import changed_text
from .targets import BACK, CONFIRM, MAIN, RECYCLE_FIRST, RECYCLE_SUBMIT, TIER_OFFSETS
from .vision import yellow


def commissions_updated(vision, before, after):
    return vision.page(after, "recycle") and changed_text(before, after, (624, 343, 31, 21))


class FleetTasks:
    def commissions(self):
        first_card = self.guard("recycle", "recycle_first_card")
        first_selected = self.guard("recycle", "recycle_first_selected")

        def can_submit(image):
            return (first_selected(image) and self.v.has(image, "recycle_submit")
                    and yellow(image, RECYCLE_SUBMIT))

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
            self.tap("打开回收委托确认", RECYCLE_SUBMIT, can_submit)
            if not self.confirm_commission():
                self.wait("取消后的回收委托列表", self.guard("recycle"))
                self.report_result("commissions", stopped, progress + "单步调试中取消了后续提交。")
                return
            self.dismiss_reward("recycle_reward", "放入舰团奖励池")
            self.wait("委托剩余次数更新", lambda image: commissions_updated(self.v, before, image))
        self.report_result("commissions", "已完成", f"已提交 {self.args.commissions} 次。")

    def confirm_commission(self):
        return self.confirm_resource("提交当前委托", self.guard("recycle_confirm"), (429, 298), (248, 298))

    def fleet(self):
        self.bridge("舰团")
        self.fleet_hall()

    def fleet_hall(self):
        if self.selected & {"commissions", "fleet_pool"}:
            self.tap("委托回收入口", (266, 353), self.guard("hall"))
            self.recycle_screen()
            if not self.selected & {"fleet_pool", "fleet_contribution"}:
                return
        if "fleet_contribution" in self.selected:
            self.tap("舰团贡献入口", (499, 353), self.guard("hall"))
            self.contribution_screen()
        else:
            self.tap("舰团主菜单", MAIN, self.guard("hall"))

    def contribution_screen(self):
        self.execute_step("fleet_contribution", self.contributions)
        self.tap("舰团主菜单", MAIN, self.guard("contribution"))

    def recycle_screen(self):
        if "commissions" in self.selected:
            self.execute_step("commissions", self.commissions)
        if "fleet_pool" in self.selected:
            self.execute_step("fleet_pool", self.fleet_pool)
        elif "fleet_contribution" in self.selected:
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
        for _ in range(5):
            _, frame = self.wait("舰团贡献档位", self.guard("contribution"))
            offset = next((dy for dy in TIER_OFFSETS if self.tier_available(frame, dy)), None)
            if offset is None:
                return
            self.tap("舰团贡献奖励档位", (39, 286 + offset),
                     lambda image: self.tier_available(image, offset))

            def claimed(image):
                return self.v.page(image, "contribution") and self.v.has(image, "tier_done", dy=offset)

            result, _ = self.wait("舰团贡献领取结果", reward, claimed)
            if result == 0:
                self.dismiss_reward("contribution_reward", "舰团贡献奖励确定")
                self.wait("舰团贡献档位已领取", claimed)

    def tier_available(self, frame, dy):
        return (self.v.page(frame, "contribution") and self.v.has(frame, "tier_reached", dy=dy)
                and not self.v.has(frame, "tier_done", dy=dy))
