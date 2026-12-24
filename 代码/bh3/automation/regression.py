"""补充样本的离线验收。既检查页面状态，也检查当前任务的下一步。"""

from .arena_vision import Arena, arena_card, read_arena
from .expedition import Reading, read_expedition
from .preview import preview_action
from .resources import commissions_left
from .targets import BACK, HOME_GOLD_POINT, MAIN
from .vision import exhausted_cards, full_gold_icon


def check_samples(vision):
    samples = {n: vision.read(n) for n in (4, 7, 19, 31, 39, 42, 47, 51, 52, 53, 69, 73, 80, 81)}
    before, after = (read_expedition(samples[n]) for n in (39, 42))
    checks = {
        4: vision.benefit_state(samples[4], "sign") == "done",
        "06a": preview_action(vision, vision.read("06a"), {"month"}).point == (643, 274),
        "06b": preview_action(vision, vision.read("06b"), {"month"}).point == (340, 289),
        7: vision.benefit_state(samples[7], "month") == "done",
        8: preview_action(vision, vision.read(8), {"early_tasks"}).point == (235, 25),
        "08a": preview_action(vision, vision.read("08a"), {"early_tasks"}).point == (235, 25),
        19: commissions_left(vision.read(16)) is None and commissions_left(samples[19]) == 2,
        31: vision.page(samples[31], "contribution"),
        39: vision.page(samples[39], "expedition") and before == Reading(240, 480),
        42: (vision.page(samples[42], "expedition") and after == Reading(208, 480)
             and before is not None and before.spent(after) == 32),
        51: vision.page(samples[51], "work") and vision.has(samples[51], "work_none"),
        80: vision.has(samples[80], "daily_done"),
        81: vision.has(samples[81], "daily_done"),
    }
    for number, task, expected in (
        (4, "sign", BACK), (7, "month", BACK), (31, "fleet_contribution", MAIN),
        (51, "work_dispatch", BACK), (80, "daily_rewards", MAIN), (81, "daily_rewards", MAIN),
    ):
        action = preview_action(vision, samples[number], {task})
        checks[number] = checks[number] and action.point == expected
    checks.update({
        34: full_gold_icon(vision.read(34), HOME_GOLD_POINT),
        47: preview_action(vision, samples[47], {"work_dispatch"}).point == (534, 361),
        49: preview_action(vision, vision.read(49), {"work_dispatch"}).point == (433, 329),
        52: vision.page(samples[52], "work") and not vision.has(samples[52], "work_notice_clear"),
        53: (vision.work_clocks(samples[53]) > vision.work_clocks(samples[47])
             and vision.has(samples[53], "work_notice_clear")),
        56: arena_card(vision.read(56)) == (339, 297),
        57: arena_card(vision.read(57)) == (550, 297),
        69: exhausted_cards(samples[69]) == 0 and vision.reduce_available(samples[69]),
        73: exhausted_cards(samples[73]) == 3 and not vision.reduce_available(samples[73]),
    })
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
