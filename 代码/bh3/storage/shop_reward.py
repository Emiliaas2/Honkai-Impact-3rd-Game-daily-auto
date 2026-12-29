"""保留商城奖励原有的默认记录路径和调用接口。"""

from pathlib import Path

from . import weekly_reward


DEFAULT_STATE = weekly_reward.SHOP_STATE
shop_week = weekly_reward.reward_week


def claimed(week: str, path: Path = DEFAULT_STATE) -> bool:
    return weekly_reward.claimed(week, path)


def mark_claimed(week: str, path: Path = DEFAULT_STATE) -> None:
    weekly_reward.mark_claimed(week, path)
