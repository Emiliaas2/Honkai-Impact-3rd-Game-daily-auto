"""游戏路径设置，供图形界面和启动流程共用。"""

import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from bh3.windows.find_game import EXE_NAME, GamePath, verified


def validate_game_path(text: str):
    value = text.strip().strip('"')
    if not value:
        raise ValueError(f"请选择 {EXE_NAME}。")
    path = Path(value)
    if not path.is_absolute() or path.name.casefold() != EXE_NAME.casefold():
        raise ValueError(f"请输入指向 {EXE_NAME} 的完整路径。")
    matches = verified((GamePath(path, "手动选择"),))
    if not matches:
        raise ValueError(f"该位置无法读取 {EXE_NAME}，请检查路径。")
    return matches[0].path


def read_settings(file: Path):
    try:
        payload = file.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    try:
        settings = json.loads(payload)
    except (ValueError, RecursionError) as error:
        raise ValueError("游戏设置文件的格式无效。") from error
    if not isinstance(settings, dict):
        raise ValueError("游戏设置文件的格式无效。")
    return settings


def load_game_path(file: Path):
    value = read_settings(file).get("game_executable")
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("游戏设置里的路径格式无效。")
    return validate_game_path(value)


def save_game_path(file: Path, text: str):
    path = validate_game_path(text)
    save_setting(file, "game_executable", str(path))
    return path


def save_setting(file: Path, key, value):
    settings = read_settings(file)
    settings[key] = value
    file.parent.mkdir(parents=True, exist_ok=True)
    pending = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=file.parent, prefix=".game-",
                                suffix=".tmp", delete=False) as stream:
            pending = Path(stream.name)
            stream.write(json.dumps(settings, ensure_ascii=False, indent=2) + "\n")
        pending.replace(file)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)
