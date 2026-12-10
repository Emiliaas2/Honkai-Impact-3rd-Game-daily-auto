"""从已保存或自动找到的路径启动游戏，并等待可用的游戏窗口。"""

import os
from pathlib import Path
import subprocess
import time

from bh3.storage.game_settings import load_game_path
from bh3.windows.find_game import find_game, running_games
from bh3.windows.win32 import GameWindow, activate_game_window, foreground, game_windows, window_pid


def choose_executable(settings_file: Path, check_stop, report):
    try:
        saved = load_game_path(settings_file)
        if saved is not None:
            return saved
    except (OSError, ValueError):
        report("保存的游戏路径不可用，正在重新查找 BH3.exe。")
    else:
        report("正在查找 BH3.exe。")
    result = find_game(cancel=check_stop)
    check_stop()
    if result.timed_out:
        raise RuntimeError("查找 BH3.exe 超时，请在右上角「游戏路径」手动选择并保存。")
    if len(result.matches) == 1:
        return result.matches[0].path
    if result.matches:
        raise RuntimeError("找到了多个 BH3.exe，请在右上角「游戏路径」选择并保存要使用的程序。")
    raise RuntimeError("找不到 BH3.exe，请在右上角「游戏路径」手动添加。")


def verify_executable(executable: Path):
    """保存的路径和自动搜索结果在启动前都要重新校验。"""
    failure = "无法验证 BH3.exe 的游戏目录或米哈游数字签名。请检查游戏路径，或手动启动游戏后再连接。"
    if executable.name.casefold() != "bh3.exe" or not executable.with_name("BH3_Data").is_dir():
        raise RuntimeError(failure)
    # 路径作为数据传递，避免把文件名拼接进 PowerShell 命令。
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = """
        $ErrorActionPreference = 'Stop'
        Import-Module "$PSHOME/Modules/Microsoft.PowerShell.Security/Microsoft.PowerShell.Security.psd1"
        $sig = Microsoft.PowerShell.Security\\Get-AuthenticodeSignature -LiteralPath $env:BH3_VERIFY_PATH
        if ($sig.Status -ne 'Valid') { exit 1 }
        $publisher = $sig.SignerCertificate.GetNameInfo('SimpleName', $false)
        if ($publisher -cne 'miHoYo Co.,Ltd.') { exit 1 }
        [Console]::WriteLine('verified')
    """
    try:
        result = subprocess.run(
            [str(shell), "-NoProfile", "-NonInteractive", "-Command", script],
            env={**os.environ, "BH3_VERIFY_PATH": str(executable)}, timeout=20,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RuntimeError(failure) from error
    if result.returncode or result.stdout.strip() != b"verified":
        raise RuntimeError(failure)


def open_game(executable: Path):
    try:
        return subprocess.Popen(
            [str(executable)], cwd=executable.parent,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except OSError as error:
        if getattr(error, "winerror", None) != 740:
            raise RuntimeError(f"无法启动 BH3.exe。{error}") from error
        # 需要提升时交给 Windows 正常的启动确认。
        try:
            os.startfile(str(executable), operation="open", cwd=str(executable.parent))
        except OSError as shell_error:
            raise RuntimeError(f"Windows 未能启动 BH3.exe。{shell_error}") from shell_error
        return None


def launch_or_attach(settings_file: Path, check_stop, report, *, timeout=90):
    check_stop()
    games = running_games()
    launched = None
    if not games:
        executable = choose_executable(settings_file, check_stop, report)
        check_stop()
        report("正在验证 BH3.exe 的游戏目录和数字签名。")
        verify_executable(executable)
        check_stop()
        games = running_games()
        if not games:
            report(f"正在启动 BH3.exe · {executable}")
            launched = open_game(executable)
    if games:
        report("检测到崩坏3已运行，使用现有游戏进程。")
    report("等待崩坏3游戏窗口。若 Windows 显示启动确认，请在桌面处理。")

    started = time.monotonic()
    attempted = set()
    last_message = None
    while time.monotonic() - started < timeout:
        check_stop()
        pids = {game.pid for game in running_games()}
        exit_code = launched.poll() if launched is not None else None
        if launched is not None and exit_code is None:
            pids.add(launched.pid)
        elif launched is not None and not pids and time.monotonic() - started > 3:
            raise RuntimeError(f"BH3.exe 已退出（退出码 {exit_code}），请查看游戏或启动器提示。")

        candidates = game_windows(pids) if pids else []
        active = foreground()
        message = None
        if active in candidates:
            pid = window_pid(active)
            if pid in pids:
                try:
                    return GameWindow(active, expected_pid=pid)
                except RuntimeError as error:
                    message = str(error)
        elif candidates:
            candidate_pids = {window_pid(handle) for handle in candidates}
            if len(candidate_pids) == 1:
                handle = candidates[0]
                if handle not in attempted:
                    attempted.add(handle)
                    activate_game_window(handle)
                    time.sleep(0.2)
                    continue
            message = "已检测到游戏窗口，请切到要使用的崩坏3窗口。"
        if message and message != last_message:
            report(message)
            last_message = message
        time.sleep(0.3)
    raise RuntimeError("等待游戏窗口超时。请检查游戏启动状态，并将游戏窗口切到前台。")
