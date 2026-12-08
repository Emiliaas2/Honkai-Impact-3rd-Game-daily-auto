"""日常任务预设和共用的步骤、委托次数校验。"""

from dataclasses import dataclass

from bh3.automation.steps import DEFAULT_STEPS, STEP_BY_KEY

from .game_settings import read_settings, save_setting


@dataclass(frozen=True)
class TaskSelection:
    steps: tuple[str, ...]
    commissions: int = 1

    @classmethod
    def from_data(cls, data):
        if not isinstance(data, dict):
            return None
        steps, count = data.get("steps"), data.get("commissions")
        if (not isinstance(steps, list) or not steps
                or any(not isinstance(key, str) or key not in STEP_BY_KEY for key in steps)
                or len(set(steps)) != len(steps) or type(count) is not int or not 1 <= count <= 8):
            return None
        return cls(tuple(steps), count)


BUILT_IN_PRESETS = {
    "只领奖": TaskSelection(tuple(key for key in STEP_BY_KEY if key in DEFAULT_STEPS)),
    "完整日常（含消耗）": TaskSelection(tuple(STEP_BY_KEY)),
    "家园金币单项": TaskSelection(("home_gold",)),
}


def load_presets(file):
    stored = read_settings(file).get("presets", {})
    if not isinstance(stored, dict):
        raise ValueError("任务预设的格式无效。")
    return {name: preset for name, data in stored.items() if name.strip() and name not in BUILT_IN_PRESETS
            if (preset := TaskSelection.from_data(data)) is not None}


def save_presets(file, presets):
    data = {name: {"steps": list(preset.steps), "commissions": preset.commissions}
            for name, preset in presets.items()}
    save_setting(file, "presets", data)
