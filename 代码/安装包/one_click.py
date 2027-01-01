"""本机一键打包。安装包通过构建检查并发布后才更新 VERSION。"""

import argparse
from datetime import date
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory


HERE = Path(__file__).resolve().parent
CODE = HERE.parent
ROOT = CODE.parent
VERSION = HERE / "VERSION"
RELEASE = ROOT / "发布"
PREFIX = "BH3Daily-Setup-v"


def next_version(today, current, release):
    match = re.fullmatch(r"([1-9]\d{3})\.([1-9]\d?)\.([1-9]\d?)\.([1-9]\d{0,4})", current)
    if not match:
        raise ValueError("VERSION 格式应为 年.月.日.序号。")
    year, month, day, revision = map(int, match.groups())
    previous = date(year, month, day)
    if previous > today or revision > 65535:
        raise ValueError("请检查系统日期和 VERSION，版本日期不能晚于今天，序号不能超过 65535。")
    stamp = f"{today.year}.{today.month}.{today.day}"
    highest = revision if previous == today else 0
    for path in release.glob(f"{PREFIX}{stamp}.*.exe"):
        suffix = path.stem.rsplit(".", 1)[-1]
        if suffix.isdecimal():
            highest = max(highest, int(suffix))
    if highest >= 65535:
        raise ValueError("当天版本序号已达上限。")
    return f"{stamp}.{highest + 1}"


def find_compiler():
    folders = [ROOT / ".build-tools" / "Inno Setup 6"]
    for key, subdir in (("ProgramFiles(x86)", ""), ("ProgramFiles", ""), ("LOCALAPPDATA", "Programs")):
        if os.environ.get(key):
            folders.append(Path(os.environ[key]) / subdir / "Inno Setup 6")
    for folder in folders:
        if (folder / "ISCC.exe").is_file() and (folder / "Languages/ChineseSimplified.isl").is_file():
            return folder / "ISCC.exe"
    raise FileNotFoundError("找不到 Inno Setup 6.7.4 或简体中文语言文件，请参阅「使用说明」的构建安装包章节。")


def build():
    print("[1/4] 检查构建环境和版本号", flush=True)
    python = [sys.executable, "-B", "-X", "utf8"]
    subprocess.run([*python, HERE / "check_build.py"], cwd=CODE, check=True)
    compiler = find_compiler()
    original = VERSION.read_bytes()
    version = next_version(date.today(), original.decode("utf-8-sig").strip(), RELEASE)
    target = RELEASE / f"{PREFIX}{version}.exe"
    print(f"准备构建 {version}，编译器 {compiler}", flush=True)

    print("[2/4] 运行单元测试", flush=True)
    subprocess.run([*python, "-m", "unittest", "discover", "-b", "-s", "tests"], cwd=CODE, check=True)
    print("[3/4] 验证识别图和下一步操作", flush=True)
    subprocess.run([*python, "main.py", "--check-frames"], cwd=CODE, check=True)

    print("[4/4] 生成程序和更新器，编译安装包并校验更新签名", flush=True)
    (ROOT / "build").mkdir(exist_ok=True)
    with TemporaryDirectory(dir=ROOT / "build", prefix="package-") as work:
        subprocess.run([
            "powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned",
            "-File", HERE / "build.ps1", "-Python", sys.executable, "-Compiler", compiler,
            "-ReleaseVersion", version, "-BuildRoot", work,
        ], cwd=ROOT, check=True, env={**os.environ, "PYTHONUTF8": "1"})
        if not target.is_file() or not target.stat().st_size:
            raise RuntimeError(f"未生成安装包 {target}")
        signature = target.with_suffix(".exe.sig")
        if not signature.is_file() or signature.stat().st_size != 384:
            raise RuntimeError(f"未生成有效的更新签名 {signature}")
        if VERSION.read_bytes() == original:
            pending = Path(work) / "VERSION"
            pending.write_bytes(f"{version}\n".encode("ascii"))
            pending.replace(VERSION)
        else:
            print("构建期间 VERSION 已被修改，保留该修改。")
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-open", action="store_true", help="成功后不打开发布目录")
    args = parser.parse_args()
    try:
        package = build()
    except subprocess.CalledProcessError as error:
        print(f"当前步骤失败，退出码 {error.returncode}。请检查上方的错误信息。", file=sys.stderr)
        return 1
    except (OSError, ValueError, RuntimeError) as error:
        print(f"打包失败，{error}", file=sys.stderr)
        return 1
    print(f"打包完成，请在 GitHub 正式 Release 中同时上传以下两个文件。\n{package}\n{package}.sig")
    if not args.no_open:
        try:
            os.startfile(str(package.parent))
        except OSError as error:
            print(f"无法自动打开发布目录，请手动打开。{error}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
