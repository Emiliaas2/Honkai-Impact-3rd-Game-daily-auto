"""程序入口与用户数据的固定位置。"""

import os
from pathlib import Path
import sys


CODE_DIR = Path(__file__).resolve().parent.parent
ENTRY_SCRIPT = CODE_DIR / "main.py"
APP_ICON = CODE_DIR / "资源" / "程序图标.ico"
FROZEN = getattr(sys, "frozen", False)
APP_DIR = Path(sys.executable).resolve().parent if FROZEN else CODE_DIR
RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR)) if FROZEN else CODE_DIR.parent
DATA_DIR = Path(os.environ.get("LOCALAPPDATA", APP_DIR)) / "BH3Daily" if FROZEN else CODE_DIR
DEFAULT_OUTPUT = DATA_DIR / "运行记录"
DEFAULT_GAME_SETTINGS = DATA_DIR / "游戏设置.json"
DEFAULT_FRAMES = RESOURCE_DIR / "标记图片" / "日常" if FROZEN else RESOURCE_DIR / "标记图片"
