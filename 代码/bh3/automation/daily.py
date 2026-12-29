"""按照勾选项目调度日常流程。"""

from .arena import ArenaTasks
from .fleet import FleetTasks
from .home import HomeTasks
from .interaction import Interaction
from .login import LoginTasks
from .missions import MissionTasks
from .shop import ShopTasks
from .steps import FLEET_STEPS, HOME_STEPS, STEP_BY_KEY, selected_steps


class Daily(LoginTasks, MissionTasks, ShopTasks, FleetTasks, HomeTasks, ArenaTasks, Interaction):
    def run(self):
        if not self.start():
            return
        if "early_tasks" in self.selected:
            self.execute_step("early_tasks", lambda: self.missions(final=False))
        if "shop_reward" in self.selected:
            self.execute_step("shop_reward", self.shop_reward)
        if self.selected & FLEET_STEPS:
            self.fleet()
        if self.selected & HOME_STEPS:
            self.home()
        if "arena_sweep" in self.selected:
            self.execute_step("arena_sweep", self.arena)
        if "material_sweep" in self.selected:
            self.execute_step("material_sweep", self.reduce)
        if "daily_rewards" in self.selected:
            self.execute_step("daily_rewards", lambda: self.missions(final=True))
        self.wait("返回舰桥", self.guard("bridge"))
        self.log("已回到舰桥。本轮日常流程结束。", flush=True)

    def close_after_full_run(self):
        # 只由实机入口在 run 正常返回后调用。使用原始计划，运行中 selected 可能被调整。
        if (not self.args.run or self.single_step or self.args.resume
                or self.stage != "返回舰桥" or selected_steps(self.args) != STEP_BY_KEY.keys()):
            return
        for key in STEP_BY_KEY:
            result = self.results.get(key)
            if result == "已完成":
                continue
            if result == "已跳过" and (key == "month" or (key == "sign" and self.sign_already_claimed)):
                continue
            if key == "shop_reward" and result == "已跳过" and self.shop_claimed:
                continue
            if key == "fleet_contribution" and result == "已跳过" and self.fleet_claimed:
                continue
            self.log(f"保留游戏窗口 · {STEP_BY_KEY[key].label} · {result or '缺少结果'}", flush=True)
            return
        try:
            if not self.v.page(self.read(), "bridge"):
                self.log("已离开舰桥，保留游戏窗口。", flush=True)
                return
            self.check_stop()
            closed = self.window.close_game()
        except (RuntimeError, OSError) as error:
            self.log(f"未自动关闭游戏 · {error}", flush=True)
            return
        self.log("已关闭崩坏3窗口。" if closed else "已请求关闭崩坏3，窗口仍在，请检查游戏提示。", flush=True)
