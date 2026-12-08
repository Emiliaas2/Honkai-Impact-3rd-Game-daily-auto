"""兼容直接运行 find_game.py 的查找入口。"""

from pathlib import Path
import sys


if __name__ == "__main__":
    code_dir = str(Path(__file__).resolve().parent)
    if code_dir not in sys.path:
        sys.path.insert(0, code_dir)
    from bh3.windows.find_game import main

    raise SystemExit(main())
