"""查找本机已有的 BH3.exe。该模块也可由图形界面直接调用。"""

import argparse
from collections import deque
import ctypes as c
from ctypes import wintypes as w
from dataclasses import dataclass
import math
import os
from pathlib import Path
import re
import stat
import time
from typing import Callable, Iterable


EXE_NAME = "BH3.exe"
GAME_NAME = re.compile(r"崩[坏壞]\s*[3３]|Honkai[\s_-]*Impact|HoYoPlay|miHoYo Launcher|米哈游启动器", re.I)
DIR_HINT = re.compile(r"崩[坏壞]|bh3|honkai|mihoyo|hoyoplay|mhy|games?|application", re.I)
IGNORED_DIRS = {
    "$recycle.bin", "system volume information", "windows", "windowsapps",
    "recovery", "node_modules", ".git", ".gui-deps", "__pycache__",
}


@dataclass(frozen=True)
class GamePath:
    path: Path
    source: str


@dataclass(frozen=True)
class SearchResult:
    matches: tuple[GamePath, ...]
    timed_out: bool = False
    cancelled: bool = False


@dataclass(frozen=True)
class RunningGame:
    pid: int
    path: Path | None


class ProcessEntry(c.Structure):
    _fields_ = [
        ("size", w.DWORD), ("usage", w.DWORD), ("pid", w.DWORD),
        ("heap", c.c_size_t), ("module", w.DWORD), ("threads", w.DWORD),
        ("parent", w.DWORD), ("priority", w.LONG), ("flags", w.DWORD),
        ("name", w.WCHAR * 260),
    ]


def running_games():
    kernel = c.WinDLL("kernel32", use_last_error=True)
    snapshot = kernel.CreateToolhelp32Snapshot
    snapshot.argtypes, snapshot.restype = [w.DWORD, w.DWORD], w.HANDLE
    first, next_process = kernel.Process32FirstW, kernel.Process32NextW
    for read in (first, next_process):
        read.argtypes, read.restype = [w.HANDLE, c.POINTER(ProcessEntry)], w.BOOL
    open_process = kernel.OpenProcess
    open_process.argtypes, open_process.restype = [w.DWORD, w.BOOL, w.DWORD], w.HANDLE
    query_path = kernel.QueryFullProcessImageNameW
    query_path.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD)]
    query_path.restype = w.BOOL
    close = kernel.CloseHandle
    close.argtypes, close.restype = [w.HANDLE], w.BOOL
    processes = snapshot(2, 0)
    if not processes or processes == c.c_void_p(-1).value:
        return []
    games = []
    try:
        entry = ProcessEntry(size=c.sizeof(ProcessEntry))
        available = first(processes, c.byref(entry))
        while available:
            if entry.name.casefold() == EXE_NAME.casefold():
                path = None
                process = open_process(0x1000, False, entry.pid)
                if process:
                    try:
                        buffer = c.create_unicode_buffer(32768)
                        length = w.DWORD(len(buffer))
                        if query_path(process, 0, buffer, c.byref(length)):
                            path = Path(buffer.value)
                    finally:
                        close(process)
                games.append(RunningGame(entry.pid, path))
            available = next_process(processes, c.byref(entry))
    finally:
        close(processes)
    return games


def local_path(value):
    if not isinstance(value, str) or not value.strip():
        return None
    path = Path(os.path.expandvars(value.strip().strip('"')))
    if not path.is_absolute() or path.drive.startswith("\\\\"):
        return None
    return path


def registry_hints():
    import winreg

    def value(key, name):
        try:
            return winreg.QueryValueEx(key, name)[0]
        except OSError:
            return None

    exact_paths, locations = [], []
    seen = set()
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for flags in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            current_version = r"Software\Microsoft\Windows\CurrentVersion"
            try:
                with winreg.OpenKey(hive, current_version + "\\App Paths\\" + EXE_NAME, 0,
                                    winreg.KEY_QUERY_VALUE | flags) as key:
                    if candidate := local_path(value(key, "")):
                        exact_paths.append(candidate)
            except OSError:
                pass
            try:
                with winreg.OpenKey(hive, current_version + r"\Uninstall", 0,
                                    winreg.KEY_READ | flags) as directory:
                    size = winreg.QueryInfoKey(directory)[0]
                    for i in range(size):
                        try:
                            name = winreg.EnumKey(directory, i)
                            with winreg.OpenKey(directory, name, 0, winreg.KEY_QUERY_VALUE | flags) as key:
                                display = value(key, "DisplayName")
                                if isinstance(display, str) and GAME_NAME.search(display):
                                    if location := local_path(value(key, "InstallLocation")):
                                        if location not in seen:
                                            seen.add(location)
                                            locations.append(location)
                        except OSError:
                            continue
            except OSError:
                continue
    return exact_paths, locations


def fixed_drives():
    kernel = c.WinDLL("kernel32", use_last_error=True)
    logical_drives = kernel.GetLogicalDrives
    logical_drives.argtypes, logical_drives.restype = [], w.DWORD
    mask = logical_drives()
    drive_type = kernel.GetDriveTypeW
    drive_type.argtypes, drive_type.restype = [w.LPCWSTR], w.UINT
    drives = (f"{chr(65 + i)}:\\" for i in range(26) if mask & (1 << i))
    return [Path(root) for root in drives if drive_type(root) == 3]


def verified(paths: Iterable[GamePath]):
    results = {}
    for item in paths:
        try:
            if item.path.name.casefold() != EXE_NAME.casefold() or not item.path.is_file():
                continue
            resolved = item.path.resolve(strict=True)
            if resolved.name.casefold() == EXE_NAME.casefold():
                results.setdefault(os.path.normcase(str(resolved)), GamePath(resolved, item.source))
        except (OSError, RuntimeError):
            continue
    return tuple(results.values())


def scan(roots, stopped, *, max_depth=None, first_level_only=False):
    pending = deque((path, 0) for path in roots)
    visited = set()
    result = []
    hit_depth = None
    while pending and not stopped():
        path, depth = pending.popleft()
        if hit_depth is not None and depth > hit_depth:
            break
        key = os.path.normcase(os.path.abspath(path))
        if key in visited:
            continue
        visited.add(key)
        children = []
        try:
            with os.scandir(path) as entries:
                for entry in entries:
                    if stopped():
                        return result
                    name = entry.name.casefold()
                    if name == EXE_NAME.casefold() and entry.is_file(follow_symlinks=False):
                        result.append(Path(entry.path))
                        if first_level_only:
                            hit_depth = depth
                    elif (hit_depth is None and name not in IGNORED_DIRS and
                          (max_depth is None or depth < max_depth) and entry.is_dir(follow_symlinks=False)):
                        try:
                            attrs = getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)
                        except OSError:
                            continue
                        if not attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                            children.append(entry)
        except OSError:
            continue
        children.sort(key=lambda entry: (not bool(DIR_HINT.search(entry.name)), entry.name.casefold()))
        pending.extend((Path(entry.path), depth + 1) for entry in children)
    return result


def find_game(*, roots: Iterable[Path] | None = None, timeout: float = 12,
              cancel: Callable[[], bool] | None = None) -> SearchResult:
    """按来源优先查找，并在完成较快的一层后返回已验证的候选。"""
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("搜索时间必须是大于 0 的有限数字。")
    deadline = time.monotonic() + timeout
    cancelled = timed_out = False

    def stopped():
        nonlocal cancelled, timed_out
        cancelled = cancelled or (cancel is not None and cancel())
        timed_out = timed_out or time.monotonic() >= deadline
        return cancelled or timed_out

    def result(paths=()):
        return SearchResult(verified(paths), timed_out, cancelled)

    if stopped():
        return result()
    if roots is not None:
        roots = [Path(root).absolute() for root in roots]
        direct = [root for root in roots if root.name.casefold() == EXE_NAME.casefold()]
        found = [*direct, *scan(roots, stopped)]
        return result(GamePath(path, "指定路径") for path in found)

    if os.name != "nt":
        raise RuntimeError("自动定位仅适用于 Windows。其他系统可指定 --root。")
    found = [GamePath(game.path, "正在运行") for game in running_games() if game.path is not None]
    if stopped():
        return result(found)
    registered, locations = registry_hints()
    quick = result([*found, *(GamePath(path, "Windows 安装记录") for path in registered)])
    if quick.matches or stopped():
        return result(quick.matches)

    nearby = []
    for base in locations:
        nearby.append(base)
        if base.parent != base and base.parent != Path(base.anchor):
            nearby.append(base.parent)
    matches = scan(nearby, stopped, max_depth=4, first_level_only=True)
    if matches or stopped():
        return result(GamePath(path, "安装记录附近") for path in matches)
    matches = scan(fixed_drives(), stopped, first_level_only=True)
    return result(GamePath(path, "本地磁盘") for path in matches)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, action="append", help="只搜索指定目录或文件，可重复指定")
    parser.add_argument("--timeout", type=float, default=12, help="搜索时间预算，默认 12 秒")
    args = parser.parse_args(argv)
    try:
        found = find_game(roots=args.root, timeout=args.timeout)
    except (ValueError, RuntimeError) as error:
        parser.error(str(error))
    except KeyboardInterrupt:
        print("已取消搜索。")
        return 130
    for item in found.matches:
        print(f"{item.path}  [{item.source}]")
    if found.timed_out:
        print("搜索已达到时间预算。可以用 --root 指定游戏所在磁盘或目录。")
    elif not found.matches:
        print("没有找到 BH3.exe。可以用 --root 指定安装目录。")
    return 0 if found.matches else 2 if found.timed_out else 1


if __name__ == "__main__":
    raise SystemExit(main())
