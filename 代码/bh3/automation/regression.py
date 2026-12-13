"""补充样本的离线验收。既检查页面状态，也检查当前任务的下一步。"""

from bh3.windows.win32 import Images

from .expedition import Reading, read_expedition
from .resources import commissions_left
from .preview import preview_action
from .targets import BACK, MAIN


def check_samples(vision, directory):
    samples = {}
    for number in range(59, 68):
        paths = list(directory.glob(f"{number} *.png"))
        if len(paths) != 1:
            raise RuntimeError(f"补充样本 {number} 应有一张图片，实际找到 {len(paths)} 张。")
        samples[number] = Images.from_file(paths[0], number)

    before, after = (read_expedition(samples[n]) for n in (63, 64))
    checks = {
        59: vision.benefit_state(samples[59], "sign") == "done",
        60: vision.benefit_state(samples[60], "month") == "done",
        61: commissions_left(vision.read(15)) is None and commissions_left(samples[61]) == 2,
        62: vision.page(samples[62], "contribution"),
        63: vision.page(samples[63], "expedition") and before == Reading(61, 240, 240, 480),
        64: (vision.page(samples[64], "expedition") and after == Reading(29, 240, 208, 480)
             and before is not None and before.spent(after) == 32),
        65: vision.page(samples[65], "work") and vision.has(samples[65], "work_none"),
        66: vision.has(samples[66], "daily_done"),
        67: vision.has(samples[67], "daily_done"),
    }
    for number, task, expected in (
        (59, "sign", BACK), (60, "month", BACK), (62, "fleet_contribution", MAIN),
        (65, "work_dispatch", BACK), (66, "daily_rewards", MAIN), (67, "daily_rewards", MAIN),
    ):
        action = preview_action(vision, samples[number], {task})
        checks[number] = checks[number] and action.point == expected
    return [number for number, passed in checks.items() if not passed]
