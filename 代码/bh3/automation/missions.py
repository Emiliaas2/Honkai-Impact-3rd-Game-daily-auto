"""作战任务、历练值和材料减负。"""

from .resources import material_stamina
from .targets import MAIN
from .vision import (
    RECOMMEND_HOME,
    RECOMMEND_MATERIAL_POINT,
    SORTIE_MATERIAL_POINT,
    daily_reward_available,
    daily_reward_target,
)


class MissionTasks:
    def missions(self, final):
        self.bridge("任务")
        self.tasks_screen(final)

    def tasks_screen(self, final):
        to_claim = self.guard("tasks", "tasks_claim", (623, 63))
        no_claim = self.guard("tasks", "tasks_done")
        index, frame = self.wait("任务领取状态", to_claim, no_claim, self.guard("tasks_other"))
        if index == 2:
            target = self.v.task_tab_target(frame)
            self.tap("切换到作战任务", target, lambda image: self.v.task_tab_target(image) == target)
            index, _ = self.wait("作战任务领取状态", to_claim, no_claim)
        if index == 0:
            self.tap("作战任务一键领取", (623, 63), to_claim)
            self.dismiss_reward("reward_high", "作战任务奖励确定")
            self.wait("任务一键领取已完成", no_claim)
        if final:
            for _ in range(5):
                _, frame = self.wait("每日历练值奖励", no_claim)
                if self.v.has(frame, "daily_done"):
                    break
                eligible = daily_reward_target(frame)
                if eligible is None:
                    self.log("没有识别到可领的每日历练值档位。", flush=True)
                    break
                self.tap("每日历练值档位", eligible,
                         lambda image: no_claim(image) and daily_reward_available(image, eligible))
                self.dismiss_reward("reward_high", "每日历练值奖励确定")
                self.wait("历练奖励状态更新", lambda image: no_claim(image) and (
                    self.v.has(image, "daily_done") or not daily_reward_available(image, eligible)
                ))
        self.tap("任务主菜单", MAIN, self.guard("tasks"))

    def reduce(self):
        self.bridge("出击")
        self.sortie_screen()

    def sortie_screen(self):
        materials_entry = self.guard("recommend", "material_card")
        sortie_entry = self.guard("sortie_material_entry")
        state, _ = self.wait("推荐页入口状态", materials_entry, self.guard("recommend_no_material"),
                             sortie_entry, stable_for=1)
        if state == 1:
            self.leave_recommendation()
            return
        if state == 2:
            self.tap("出击页材料远征", SORTIE_MATERIAL_POINT, sortie_entry)
        else:
            self.tap("推荐页材料远征", RECOMMEND_MATERIAL_POINT, materials_entry)
        self.materials_screen()

    def materials_screen(self):
        materials = self.guard("materials")
        ready = lambda image: materials(image) and self.v.reduce_available(image)
        state, frame = self.wait("材料活动", ready, materials, stable_for=0.65)
        if state == 0:
            before = material_stamina(frame)
            if before is None:
                raise RuntimeError("无法读取减负前体力，未打开日常减负。")
            self.tap("打开日常减负", (612, 351), lambda image: ready(image) and material_stamina(image) == before)
            if self.confirm_sweep():
                self.dismiss_reward("reward_medium", "减负奖励确定")
                after = None

                def decreased(image):
                    nonlocal after
                    previous = after
                    after = material_stamina(image) if materials(image) else None
                    if after is None or after[1] != before[1] or after[0] >= before[0]:
                        after = None
                        return False
                    # 读数跳变时重新计时，避免把过渡画面当成最终余额。
                    return previous is None or previous == after

                self.wait("减负后体力更新", decreased, stable_for=0.45)
                self.report_result("material_sweep", "已完成",
                                   f"体力 {before[0]} → {after[0]}，净减少 {before[0] - after[0]} 点。")
            else:
                self.report_result("material_sweep", "已跳过", "单步调试中取消了减负。")
        else:
            self.report_result("material_sweep", "已跳过", "未识别到可用的一键减负按钮。")
        self.tap("材料活动主菜单", MAIN, materials)

    def confirm_sweep(self):
        return self.confirm_resource("材料远征减负", self.guard("reduce_confirm"), (340, 281), (511, 81))

    def leave_recommendation(self):
        self.tap("推荐页返回舰桥", RECOMMEND_HOME, self.guard("recommend_no_material"))
        self.wait("推荐页返回后的舰桥", self.guard("bridge"))
        if "material_sweep" in self.selected:
            self.report_result("material_sweep", "已跳过", "推荐页没有材料远征入口。")
