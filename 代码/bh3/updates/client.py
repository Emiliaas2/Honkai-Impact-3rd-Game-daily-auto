"""安装版更新交接。验签失败前不关闭应用，交接后由独立进程复核并覆盖安装。"""

from contextlib import suppress
from dataclasses import dataclass
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

from bh3.paths import APP_DIR, DATA_DIR, FROZEN, RESOURCE_DIR
from .github import Release, UpdateCancelled, UpdateError, download, parse_version


HELPER = "BH3Daily.update.exe"
CACHE = DATA_DIR / "更新缓存"
PACKAGE = re.compile(r"BH3Daily-Setup-v[0-9.]+\.exe(?:\.sig)?", re.ASCII)


def hold_installation():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return (DATA_DIR / "BH3Daily.update.lock").open("a+b")


def current_version() -> str | None:
    if not FROZEN:
        return None
    try:
        version = (RESOURCE_DIR / "release-version.txt").read_text(encoding="ascii").strip()
    except (OSError, UnicodeError) as error:
        raise UpdateError("无法读取安装版本。") from error
    parse_version(version)
    return version


def _clean(directory):
    # 只清理本程序生成的文件名，不递归跟随目录联接。
    with suppress(OSError):
        if directory.parent != CACHE or directory.resolve().parent != CACHE.resolve():
            return
        for path in directory.iterdir():
            if path.name == HELPER or PACKAGE.fullmatch(path.name):
                path.unlink()
        directory.rmdir()


def clean_old_updates():
    # 上一次运行中的 update.exe 无法删除自身。保留近期目录，避免干扰另一窗口。
    with suppress(OSError):
        for directory in CACHE.glob("update-*"):
            if directory.stat().st_mtime < time.time() - 86400:
                _clean(directory)


@dataclass
class PreparedUpdate:
    directory: Path
    version: str
    started: bool = False

    def cleanup(self):
        if not self.started:
            _clean(self.directory)

    def launch(self):
        if self.started:
            raise UpdateError("更新器已经启动。")
        try:
            # 不让新版 PyInstaller 误把重启当成旧主程序的子进程。
            subprocess.Popen([self.directory / HELPER, "--apply", str(os.getpid()),
                              sys.executable, self.version, DATA_DIR],
                             cwd=self.directory, close_fds=True,
                             env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})
        except OSError as error:
            raise UpdateError("无法启动独立更新器，请检查程序文件及权限。") from error
        self.started = True


def prepare_update(release: Release, progress, cancelled) -> PreparedUpdate:
    installed = current_version()
    if not installed or parse_version(release.version) <= parse_version(installed):
        raise UpdateError("只能从安装版升级到较新的正式版。")
    helper = APP_DIR / HELPER
    if not helper.is_file():
        raise UpdateError("独立更新器缺失，请从 GitHub Releases 重新安装。")
    plan = None
    try:
        CACHE.mkdir(parents=True, exist_ok=True)
        clean_old_updates()
        plan = PreparedUpdate(Path(tempfile.mkdtemp(prefix="update-", dir=CACHE)), release.version)
        package = download(release, plan.directory, progress, cancelled)
        # 先在原安装目录运行受信任的验签程序。安装前还会锁定下载文件再次验签。
        check = subprocess.run([helper, "--verify", package, release.version], cwd=APP_DIR,
                               creationflags=subprocess.CREATE_NO_WINDOW, timeout=45)
        if check.returncode:
            raise UpdateError("发布者签名或安装包版本校验失败，已取消更新。")
        if cancelled():
            raise UpdateCancelled("已取消更新。")
        # Inno Setup 需要覆盖旧更新器，交接进程必须从独立目录启动。
        with helper.open("rb") as src, (plan.directory / HELPER).open("xb") as dst:
            shutil.copyfileobj(src, dst)
        return plan
    except Exception as error:
        if plan is not None:
            plan.cleanup()
        if isinstance(error, (OSError, subprocess.SubprocessError)):
            raise UpdateError("更新准备失败，请检查磁盘空间、安装文件和目录权限。") from error
        raise
