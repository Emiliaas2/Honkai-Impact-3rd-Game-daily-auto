"""构建前检查实际使用的 Python 和打包依赖。"""

from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
import platform
import sys


CODE = Path(__file__).resolve().parents[1]


def check_build():
    expected = (CODE / ".python-version").read_text(encoding="utf-8").strip()
    errors = []
    if sys.platform != "win32" or sys.maxsize <= 2**32 or platform.python_version() != expected:
        errors.append(f"需要 Windows x64 Python {expected}，当前为 {platform.python_version()} {platform.machine()}。")
    for name in ("requirements-gui.txt", "requirements-build.txt"):
        for line in (CODE / name).read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or line == "-r requirements-gui.txt":
                continue
            package, sep, pinned = line.partition("==")
            if not sep or not pinned:
                errors.append(f"{name} 中的依赖未固定版本：{line}")
                continue
            try:
                installed = version(package)
            except PackageNotFoundError:
                installed = "未安装"
            if installed != pinned:
                errors.append(f"需要 {line}，当前为 {installed}。")
    if errors:
        raise SystemExit("\n".join(errors + ["请在构建环境中安装 requirements-build.txt 指定的版本。"]))
    print(f"构建环境检查通过 · Python {expected} x64")


if __name__ == "__main__":
    check_build()
