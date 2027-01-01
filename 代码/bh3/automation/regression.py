"""标记图的离线验收。既检查页面状态，也检查当前任务的下一步。"""

from datetime import datetime

from .arena_vision import Arena, arena_card, challenge_arena_card, read_arena
from .expedition import expedition_buttons
from .preview import preview_action
from .resources import commissions_left
from .targets import HOME_GOLD_POINT, TIER_OFFSETS
from .vision import exhausted_cards, full_gold_icon


# 仅对包含完整操作条件的画面核对点击。局部读数图和邮件示例不能推断下一步。
ACTION_FRAMES = {
    "sign": (1, 2, 3, 4),
    "month": (5, 6, "06a", "06b", 7),
    "early_tasks": (8, "08a", 9, 10, 11),
    "shop_reward": ("13a", "13b", "13c", "13d", "13e", "13f", "13g"),
    "commissions": (14, 15, 18, 22),
    "fleet_pool": (23, 24, 25, 26),
    "fleet_contribution": (27, "28a", 29, 30, 31),
    "home_gold": (32, 33, 34, 54),
    "expedition_rewards": (35, 36, 37),
    "expedition_dispatch": (38, 39, "40a", 41, 42, "42a"),
    "work_rewards": (43, 44, 45),
    "work_dispatch": (46, 47, 48, 49, 50, 51, 52, 53),
    "arena_sweep": (55, 56, 57, "57a", "57b", 58, 59, 60, "60a", 61, "61a", "61b", 62, "62a", 63, "63a", "63b", 64),
    "material_sweep": (65, 66, 67, 68, 69, 71, 72, 73),
    "daily_rewards": (74, 75, 76, 77, 78, 80, 81),
}
TASK_BY_FRAME = {n: task for task, frames in ACTION_FRAMES.items() for n in frames}


def sample_action(vision, image, number):
    # 固定到战场开放日，周一执行离线验收也能覆盖全部战场分支。
    return preview_action(vision, image, {TASK_BY_FRAME[number]}, replay_time=datetime(2026, 12, 20))


def check_samples(vision):
    before, after, success = (vision.read(n) for n in (39, 42, "42a"))
    clocks_before = vision.work_clocks(vision.read(47))
    notice, dispatched = vision.read(52), vision.read(53)
    available, exhausted = vision.read(69), vision.read(73)
    checks = {
        "13d": vision.page(vision.read("13d"), "shop_free") and not vision.page(vision.read("13d"), "shop_taken"),
        "13e": not vision.shop_reward_dialog(vision.read("13e")),
        "13g": not vision.page(vision.read("13g"), "shop_free"),
        4: vision.benefit_state(vision.read(4), "sign") == "done",
        7: vision.benefit_state(vision.read(7), "month") == "done",
        16: commissions_left(vision.read(16)) is None,
        19: commissions_left(vision.read(19)) == 2,
        "28a": vision.tier_available(vision.read("28a"), TIER_OFFSETS[0]),
        31: all(vision.tier_reached(vision.read(31), dy) and vision.tier_done(vision.read(31), dy)
                for dy in TIER_OFFSETS),
        34: full_gold_icon(vision.read(34), HOME_GOLD_POINT),
        39: (expedition_buttons(vision, before, "expedition_new") == 4
             and expedition_buttons(vision, before, "expedition_active") == 0),
        42: (expedition_buttons(vision, after, "expedition_active") == 4
             and not vision.has(after, "expedition_success")),
        "42a": (vision.has(success, "expedition_success") and not vision.has(success, "expedition_notice_clear")
                and expedition_buttons(vision, success, "expedition_active") == 0),
        51: vision.has(vision.read(51), "work_none"),
        52: vision.page(notice, "work") and not vision.has(notice, "work_notice_clear"),
        53: vision.work_clocks(dispatched) > clocks_before and vision.has(dispatched, "work_notice_clear"),
        56: arena_card(vision.read(56)) == (339, 297),
        57: arena_card(vision.read(57)) == (550, 297),
        "57a": arena_card(vision.read("57a")) is None,
        "57b": challenge_arena_card(vision.read("57b")) == (237, 205),
        69: exhausted_cards(available) == 0 and vision.reduce_available(available),
        73: exhausted_cards(exhausted) == 3 and not vision.reduce_available(exhausted),
        80: vision.has(vision.read(80), "daily_done"),
        81: vision.has(vision.read(81), "daily_done"),
    }
    for number, expected, target in (
        ("60a", Arena(0, (40, 0, 0), True), 0),
        ("61a", Arena(0, (49, 0, 0), False), 1),
        ("61b", Arena(0, (49, 10, 0), False), 1),
        ("62a", Arena(1, (51, 10, 0), False), 1),
        ("63a", Arena(2, (51, 10, 35), True), 2),
        ("63b", Arena(2, (51, 10, 47), False), 1),
    ):
        state = read_arena(vision.read(number))
        checks[number] = state == expected and state.target() == target
    previous = None
    for number, target in ((58, 0), (60, 0), (62, 1), (63, 2), (64, None)):
        state = read_arena(vision.read(number))
        checks[number] = (state is not None and state.target() == target
                          and state.enabled == (target is not None)
                          and (previous is None or previous.verified(state)))
        previous = state
    return [number for number, passed in checks.items() if not passed]
