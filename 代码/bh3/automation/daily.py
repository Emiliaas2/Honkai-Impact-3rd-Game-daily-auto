"""按照勾选项目调度日常流程。"""

from .fleet import FleetTasks
from .home import HomeTasks
from .interaction import Interaction
from .login import LoginTasks
from .missions import MissionTasks
from .steps import FLEET_STEPS, HOME_STEPS


class Daily(LoginTasks, MissionTasks, FleetTasks, HomeTasks, Interaction):
    def run(self):
        if not self.start():
            return
        if "early_tasks" in self.selected:
            self.execute_step("early_tasks", lambda: self.missions(final=False))
        if self.selected & FLEET_STEPS:
            self.fleet()
        if self.selected & HOME_STEPS:
            self.home()
        if "material_sweep" in self.selected:
            self.execute_step("material_sweep", self.reduce)
        if "daily_rewards" in self.selected:
            self.execute_step("daily_rewards", lambda: self.missions(final=True))
        self.wait("返回舰桥", self.guard("bridge"))
        self.log("已回到舰桥。本轮日常流程结束。", flush=True)
