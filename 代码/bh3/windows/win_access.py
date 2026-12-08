"""读取 Windows 进程完整性，并通过正常 UAC 流程重新打开工具。"""

import ctypes as c
from ctypes import wintypes as w
from dataclasses import dataclass
from pathlib import Path
import subprocess
import sys


P = c.c_void_p
kernel = c.WinDLL("kernel32", use_last_error=True)
advapi = c.WinDLL("advapi32", use_last_error=True)
shell = c.WinDLL("shell32", use_last_error=True)


def bind(dll, name, result, *arguments):
    function = getattr(dll, name)
    function.restype, function.argtypes = result, arguments
    return function


open_process = bind(kernel, "OpenProcess", P, w.DWORD, w.BOOL, w.DWORD)
current_process = bind(kernel, "GetCurrentProcess", P)
close_handle = bind(kernel, "CloseHandle", w.BOOL, P)
open_token = bind(advapi, "OpenProcessToken", w.BOOL, P, w.DWORD, c.POINTER(P))
token_info = bind(advapi, "GetTokenInformation", w.BOOL, P, c.c_int, P, w.DWORD, c.POINTER(w.DWORD))
sid_count = bind(advapi, "GetSidSubAuthorityCount", c.POINTER(c.c_ubyte), P)
sid_value = bind(advapi, "GetSidSubAuthority", c.POINTER(w.DWORD), P, w.DWORD)
shell_execute = bind(shell, "ShellExecuteW", P, w.HWND, w.LPCWSTR, w.LPCWSTR,
                     w.LPCWSTR, w.LPCWSTR, c.c_int)


@dataclass(frozen=True)
class InputAccess:
    level: int
    ui_access: bool = False
    app_container: bool = False


class AdminLaunchCancelled(RuntimeError):
    pass


def process_access(pid=None):
    process = current_process() if pid is None else open_process(0x1000, False, pid)
    if not process:
        return None
    token = P()
    try:
        if not open_token(process, 0x0008, c.byref(token)):
            return None
        size = w.DWORD()
        token_info(token, 25, None, 0, c.byref(size))
        if not size.value:
            return None
        data = c.create_string_buffer(size.value)
        if not token_info(token, 25, data, size, c.byref(size)):
            return None
        sid = c.cast(data, c.POINTER(P)).contents.value
        if not sid:
            return None
        count = sid_count(sid).contents.value
        if not count:
            return None
        level = sid_value(sid, count - 1).contents.value

        def flag(kind):
            value = w.DWORD()
            return bool(token_info(token, kind, c.byref(value), c.sizeof(value), c.byref(size))
                        and value.value)

        return InputAccess(level, ui_access=flag(26), app_container=flag(29))
    finally:
        if token:
            close_handle(token)
        if pid is not None:
            close_handle(process)


def describe_level(level):
    if level < 0x2000:
        return "受限权限"
    if level < 0x3000:
        return "普通权限"
    return "管理员权限" if level < 0x4000 else "系统权限"


def check_input_access(pid):
    sender = process_access()
    target = process_access(pid)
    if sender is None or target is None or sender.ui_access or sender.level >= target.level:
        return
    levels = f"崩坏3为{describe_level(target.level)}，工具为{describe_level(sender.level)}"
    if sender.app_container:
        raise RuntimeError(f"Windows 输入权限不足。{levels}。请从资源管理器打开工具，再使用管理员重开。")
    raise RuntimeError(f"Windows 输入权限不足。{levels}。请以管理员身份重新打开工具后再试。")


def reopen_gui_as_admin(owner, entry: Path, arguments):
    from bh3.paths import APP_DIR, FROZEN

    command = subprocess.list2cmdline(arguments if FROZEN else ["-B", "-X", "utf8", str(entry), *arguments])
    c.set_last_error(0)
    result = shell_execute(owner, "runas", sys.executable, command, str(APP_DIR if FROZEN else entry.parent), 1)
    if result and result > 32:
        return
    code = c.get_last_error() or result
    if code == 1223:
        raise AdminLaunchCancelled("已取消 Windows 管理员确认。")
    raise RuntimeError(f"Windows 未能以管理员身份打开工具（错误 {code}）。")
