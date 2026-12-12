"""用命名互斥对象的存续期限制同一游戏进程的输入来源。"""

from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w

from .win32 import bind


kernel = c.WinDLL("kernel32", use_last_error=True)
create_mutex = bind(kernel, "CreateMutexW", w.HANDLE, w.LPVOID, w.BOOL, w.LPCWSTR)
close_handle = bind(kernel, "CloseHandle", w.BOOL, w.HANDLE)
ERROR_ALREADY_EXISTS = 183


class GameBusy(RuntimeError):
    pass


@contextmanager
def exclusive_game(pid):
    # 原子创建，不等待，也不继承句柄。进程异常退出时系统会关闭句柄。
    c.set_last_error(0)
    handle = create_mutex(None, False, f"Local\\BH3Daily-Input-{pid}")
    error = c.get_last_error()
    if not handle:
        raise c.WinError(error)
    try:
        if error == ERROR_ALREADY_EXISTS:
            raise GameBusy(f"已有任务正在操作崩坏3（PID {pid}），请先结束该任务。")
        yield
    finally:
        close_handle(handle)
