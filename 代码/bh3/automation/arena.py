"""记忆战场只执行战场减负，不进入手动挑战。"""

from datetime import datetime

from .arena_vision import (
    RING_SIZE, arena_card, arena_page, arena_result, arena_unlock, challenge_arena_card, read_arena,
)
from .targets import MAIN
from .vision import CHALLENGE_TAB, RECOMMEND_HOME, RECOMMEND_TAB


SWEEP = (490, 360)
CONFIRM_RESULT = (340, 280)
DISMISS_UNLOCK = (395, 99)
BOSSES = ((85, 76), (85, 135), (85, 193))


class ArenaTasks:
    def arena_open(self):
        now = getattr(self.args, "replay_time", None) or datetime.now()
        return now.weekday() != 0

    def arena(self):
        if not self.arena_open():
            self.report_result("arena_sweep", "已跳过", "周一记忆战场未开放。")
            return
        self.bridge("出击")
        self.arena_entry()

    def arena_entry(self):
        recommend = self.guard("recommend", "recommend_home")
        sortie = self.guard("sortie_active", "recommend_home")
        challenge = self.guard("challenge")
        index, frame = self.wait("记忆战场入口", recommend, sortie, challenge, stable_for=1)
        if index == 2:
            return self.challenge_entry(frame)
        if index == 1:
            self.tap("切换到推荐", RECOMMEND_TAB, sortie)
            _, frame = self.wait("记忆战场推荐页", recommend, stable_for=1)
        point = arena_card(frame)
        if point is not None:
            self.tap("推荐页记忆战场", point, lambda im: recommend(im) and arena_card(im) == point)
            return self.arena_screen()
        if not self.v.has(frame, "challenge_tab"):
            self.tap("记忆战场未找到，返回舰桥", RECOMMEND_HOME,
                     lambda im: recommend(im) and arena_card(im) is None and not self.v.has(im, "challenge_tab"))
            self.report_result("arena_sweep", "失败", "推荐页未找到战场，也未识别到「挑战」标签。")
            return
        self.tap("切换到挑战", CHALLENGE_TAB,
                 lambda im: recommend(im) and self.v.has(im, "challenge_tab") and arena_card(im) is None)
        _, frame = self.wait("记忆战场挑战页", challenge, stable_for=1)
        self.challenge_entry(frame)

    def challenge_entry(self, frame):
        challenge = self.guard("challenge")
        point = challenge_arena_card(frame)
        if point is None:
            self.tap("挑战页未找到战场，返回舰桥", RECOMMEND_HOME,
                     lambda im: challenge(im) and challenge_arena_card(im) is None)
            self.report_result("arena_sweep", "失败", "挑战页未找到唯一的记忆战场入口，未执行减负。")
            return
        self.tap("挑战页记忆战场", point, lambda im: challenge(im) and challenge_arena_card(im) == point)
        self.arena_screen()

    def arena_feedback(self):
        # 结算动画尚未播完时「确定」已经亮起，第一次点击有时只跳过动画。
        # 延长结算页稳定时间，仅允许补点一次「确定」，不重试减负。
        pending = [(arena_result, "记忆战场结算确定", CONFIRM_RESULT),
                   (arena_unlock, "关闭战场难度开启提示", DISMISS_UNLOCK)]
        confirmed = False
        while pending:
            checks = [item[0] for item in pending]
            if confirmed or len(pending) < 2:
                checks.append(arena_page)
            index, _ = self.wait("记忆战场减负结果", *checks,
                                 stable_for=lambda im: 1.25 if arena_result(im) else 0.45)
            if index == len(pending):
                return
            guard, label, point = pending.pop(index)
            if guard is arena_result and confirmed:
                # 补点前若已进入下一页，交给后续的难度提示或首领进度检查。
                self.tap(label, point, guard, already_there=lambda im: arena_unlock(im) or arena_page(im))
            else:
                self.tap(label, point, guard)
                if guard is arena_result:
                    confirmed = True
                    pending.append((arena_result, "记忆战场结算再次确定", CONFIRM_RESULT))

    def arena_screen(self):
        branch, frame = self.wait("记忆战场首领进度和减负按钮", lambda im: read_arena(im) is not None,
                                  arena_page, stable_for=lambda im: 2 if read_arena(im) is None else 0.65)
        if branch:
            self.tap("战场读数不完整，返回舰桥", MAIN, arena_page)
            self.report_result("arena_sweep", "失败", "无法确认当前首领进度或战场减负按钮状态，未执行减负。")
            return
        state = read_arena(frame)
        sweeps = 0
        result = "已完成"
        while True:
            progress = "、".join(f"{p / RING_SIZE:.0%}" if p is not None else "未识别" for p in state.progress)
            self.log(f"记忆战场 · 首领黄环占比 {progress}", flush=True)
            row = state.target()
            if row is None:
                if None in state.progress:
                    result = "部分完成" if sweeps else "失败"
                    reason = "其他首领进度未识别，停止减负。"
                else:
                    reason = "各首领均已到达最高难度。"
                break
            if row != state.selected:
                def selectable(im):
                    current = read_arena(im)
                    return (current is not None and current.selected == state.selected
                            and current.target() == row and state.same_progress(current, row))

                self.tap(f"选择战场首领 {row + 1}", BOSSES[row], selectable)

                def switched(im):
                    current = read_arena(im)
                    return (current is not None and current.selected == row
                            and current.target() == row and state.same_progress(current, row))

                _, frame = self.wait("战场切换首领", switched, stable_for=0.65)
                state = read_arena(frame)
            if not state.enabled:
                # 已先排除最高难度。当前首领仍可推进但按钮变灰，按今日减负完成处理。
                reason = f"首领 {row + 1} 未到最高难度，减负按钮已变灰，今日减负完成。"
                break

            def ready(im):
                current = read_arena(im)
                return (current is not None and current.enabled and current.selected == row
                        and current.target() == row and state.same_progress(current, row))

            if not self.confirm_resource(f"战场减负 · 首领 {row + 1}", ready, SWEEP, None):
                result = "部分完成" if sweeps else "已跳过"
                reason = "单步调试取消后续战场减负。"
                break
            self.arena_feedback()

            def verified(im):
                current = read_arena(im)
                return current is not None and state.verified(current)

            _, frame = self.wait("本次战场首领进度增加", verified, stable_for=0.65)
            state = read_arena(frame)
            sweeps += 1
        self.tap("记忆战场主菜单", MAIN, arena_page)
        self.wait("记忆战场返回舰桥", self.guard("bridge"))
        self.report_result("arena_sweep", result, f"已确认减负 {sweeps} 次。{reason}")
