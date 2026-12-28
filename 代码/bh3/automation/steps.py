"""界面和命令行共用的日常步骤。"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Step:
    key: str
    label: str
    enabled_by_default: bool = False
    spends: bool = False
    frequency: str = ""


STEPS = (
    Step("sign", "每日签到", True),
    Step("month", "月卡领取", True),
    Step("early_tasks", "体力领取"),
    Step("shop_reward", "商城奖励", True, frequency="每周一次"),
    Step("commissions", "舰团委托回收", spends=True),
    Step("fleet_pool", "舰团奖池", True),
    Step("fleet_contribution", "舰团贡献奖励", True),
    Step("home_gold", "家园金币", True),
    Step("expedition_rewards", "家园远征领奖", True),
    Step("expedition_dispatch", "家园远征派遣", spends=True),
    Step("work_rewards", "家园打工领奖", True),
    Step("work_dispatch", "家园打工派遣", spends=True),
    Step("arena_sweep", "记忆战场减负", spends=True),
    Step("material_sweep", "材料远征减负", spends=True),
    Step("daily_rewards", "日常任务和历练值奖励", True),
)
STEP_BY_KEY = {step.key: step for step in STEPS}
DEFAULT_STEPS = frozenset(step.key for step in STEPS if step.enabled_by_default)
FLEET_STEPS = {"commissions", "fleet_pool", "fleet_contribution"}
HOME_STEPS = {"home_gold", "expedition_rewards", "expedition_dispatch", "work_rewards", "work_dispatch"}


def selected_steps(args):
    requested = getattr(args, "steps", None)
    if requested is not None:
        return frozenset(requested)
    keys = set(DEFAULT_STEPS)
    if args.early_tasks:
        keys.add("early_tasks")
    if args.spend:
        keys.update(step.key for step in STEPS if step.spends and step.key != "commissions")
        if args.commissions:
            keys.add("commissions")
    return frozenset(keys)


def check_cancel(args):
    flag = getattr(args, "cancel_file", None)
    if flag is not None and flag.exists():
        raise RuntimeError("已从界面停止运行。")
