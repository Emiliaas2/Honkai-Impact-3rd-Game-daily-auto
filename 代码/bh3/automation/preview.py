"""用当前截图执行日常决策，在第一次点击或需要新画面时停止。"""

from dataclasses import dataclass
from types import SimpleNamespace

from .arena_vision import arena_page, arena_result, arena_unlock
from .daily import Daily
from .steps import FLEET_STEPS, HOME_STEPS, STEP_BY_KEY
from .targets import CONFIRM, SHOP_CONFIRM


@dataclass(frozen=True)
class Action:
    label: str
    point: tuple[int, int] | None = None


class PreviewStop(Exception):
    """单帧预演的结束信号，不属于任务执行错误。"""


class Preview(Daily):
    shop_record = None
    fleet_record = None

    def __init__(self, vision, image, selection, *, replay_time=None):
        args = SimpleNamespace(steps=selection, commissions=1, replay_time=replay_time)
        super().__init__(vision, None, None, args)
        self.last = image
        self.note = "当前页面没有待执行的操作。"

    def log(self, message, **kwargs):
        # 预演不向 GUI 发送实机运行事件。
        if message.startswith("游戏已打开"):
            self.note = message

    def report_result(self, key, result, reason=""):
        self.note = reason or result

    def execute_step(self, key, action):
        action()

    def wait(self, label, *conditions, **kwargs):
        for index, check in enumerate(conditions):
            if check(self.last):
                return index, self.last
        if self.note.startswith("游戏已打开"):
            raise PreviewStop(Action(self.note))
        raise PreviewStop(Action(f"等待{label}，当前画面未匹配。"))

    def tap(self, label, point, condition, *, already_there=None, **kwargs):
        if condition(self.last):
            raise PreviewStop(Action(label, point))
        if already_there is None or not already_there(self.last):
            raise PreviewStop(Action(f"等待{label}，当前按钮不可用。"))

    def inspect(self):
        # 单张子页截图不包含历史进度，从该页首个已选任务开始。
        if self.v.page(self.last, "shop_confirm"):
            if "shop_reward" not in self.selected or self.shop_claimed:
                return Action("商城奖励未勾选或本周已领取。")
            return Action("吼姆秘宝 确认免费领取", SHOP_CONFIRM)
        if self.v.shop_reward_dialog(self.last):
            if "shop_reward" not in self.selected:
                return Action("商城奖励未勾选。")
            return Action("吼姆秘宝奖励确定", CONFIRM)
        tasks = {"early_tasks", "daily_rewards"}
        sweep = {"material_sweep"}
        routes = (
            ("shop", {"shop_reward"}, lambda: self.shop_reward(in_shop=True)),
            ("recycle_confirm", {"commissions"}, self.confirm_commission),
            ("expedition_dispatch", {"expedition_dispatch"}, self.confirm_expedition),
            ("work_dispatch", {"work_dispatch"}, self.work_dialog),
            ("reduce_confirm", sweep, self.confirm_sweep),
            ("hall", FLEET_STEPS, self.fleet_hall),
            ("recycle", FLEET_STEPS, self.recycle_screen),
            ("pool", {"fleet_pool"}, self.pool_screen),
            ("contribution", {"fleet_contribution"}, self.contribution_screen),
            ("home", HOME_STEPS, self.home_screen),
            ("expedition", {"expedition_rewards", "expedition_dispatch"}, self.expedition_screen),
            ("work", {"work_rewards", "work_dispatch"}, self.work_screen),
            ("materials", sweep, self.materials_screen),
            ("sortie_material_entry", sweep, self.sortie_screen),
            ("challenge", sweep, self.sortie_screen),
            ("recommend", sweep, self.sortie_screen),
            ("tasks", tasks, lambda: self.tasks_screen(final="early_tasks" not in self.selected)),
            ("tasks_other", tasks, lambda: self.tasks_screen(final="early_tasks" not in self.selected)),
        )
        rewards = (
            ("recycle_reward", {"commissions"}, "放入舰团奖励池"),
            ("pool_reward", {"fleet_pool"}, "舰团奖池奖励确定"),
            ("contribution_reward", {"fleet_contribution"}, "舰团贡献奖励确定"),
            ("reward_expedition", {"expedition_rewards"}, "远征奖励确定"),
            ("work_reward", {"work_rewards"}, "打工奖励确定"),
            ("reward_medium", sweep, "减负奖励确定"),
            ("reward_high", tasks, "任务奖励确定"),
        )
        if arena_page(self.last) or arena_result(self.last) or arena_unlock(self.last):
            if "arena_sweep" not in self.selected:
                return Action("记忆战场减负未勾选。")
            if not self.arena_open():
                return Action("周一记忆战场未开放。")
            if arena_page(self.last):
                self.arena_screen()
            else:
                self.arena_feedback()
        if ("arena_sweep" in self.selected and self.arena_open()
                and self.v.has(self.last, "recommend_home")
                and any(self.v.page(self.last, page) for page in ("recommend", "sortie_active", "challenge"))):
            self.arena_entry()
        if self.v.page(self.last, "mail"):
            return Action("邮件一键领取尚未接入自动运行。")
        if self.v.page(self.last, "recommend_no_material"):
            self.leave_recommendation()
        for page, keys, label in rewards:
            if self.v.page(self.last, page):
                if not self.selected & keys:
                    return Action("当前奖励对应的任务未勾选。")
                self.dismiss_reward(page, label)
        for page, keys, run in routes:
            if self.v.page(self.last, page):
                if not self.selected & keys:
                    return Action("当前页面对应的任务未勾选。")
                run()
                return Action(self.note)
        # 舰桥、登录和福利页直接使用同一套启动及任务调度流程。
        self.run()
        return Action(self.note)


def preview_action(vision, image, selection=None, *, replay_time=None, shop_claimed=False, fleet_claimed=False):
    if selection is None:
        if vision.page(image, "mail"):
            return Action("邮件一键领取入口待实测", (606, 345))
        # 离线诊断只看当前福利页，不优先切换到另一项福利。
        selection = set(STEP_BY_KEY) - {"early_tasks"}
        if vision.page(image, "month"):
            selection.discard("sign")
    try:
        preview = Preview(vision, image, selection, replay_time=replay_time)
        preview.shop_claimed = shop_claimed
        preview.fleet_claimed = fleet_claimed
        return preview.inspect()
    except PreviewStop as stop:
        return stop.args[0]
    except RuntimeError as error:
        return Action(str(error))
