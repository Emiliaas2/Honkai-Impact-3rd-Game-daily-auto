"""崩坏3步骤选择与运行窗口。绘制使用 Windows 原生控件。"""

import ctypes as c
from ctypes import wintypes as w
import os
from queue import Empty

from bh3.automation.steps import STEPS
from bh3.paths import APP_ICON, DEFAULT_OUTPUT
from bh3.runtime.worker import Worker
from bh3.windows.win32 import bind, gdi, user
TITLE = "崩坏3日常清理"
CHILD, VISIBLE, TAB, GROUP = 0x40000000, 0x10000000, 0x10000, 0x20000
CLICK, TIMER, CLOSE, DESTROY = 0x0111, 0x0113, 0x0010, 0x0002
GET_CHECK, SET_CHECK = 0x00F0, 0x00F1
START, PREVIEW, STOP, RECORDS, RESTORE, CLEAR, DEBUG, AUTO, COUNT = range(100, 109)

LRESULT = c.c_ssize_t
WNDPROC = c.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)


class WindowClass(c.Structure):
    _fields_ = [
        ("style", w.UINT), ("proc", WNDPROC), ("class_extra", c.c_int),
        ("window_extra", c.c_int), ("instance", w.HINSTANCE), ("icon", w.HICON),
        ("cursor", w.HANDLE), ("brush", w.HBRUSH), ("menu", w.LPCWSTR),
        ("name", w.LPCWSTR),
    ]


kernel = c.WinDLL("kernel32", use_last_error=True)
module = bind(kernel, "GetModuleHandleW", w.HINSTANCE, w.LPCWSTR)
register = bind(user, "RegisterClassW", w.ATOM, c.POINTER(WindowClass))
unregister = bind(user, "UnregisterClassW", w.BOOL, w.LPCWSTR, w.HINSTANCE)
create = bind(user, "CreateWindowExW", w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
              c.c_int, c.c_int, c.c_int, c.c_int, w.HWND, w.HMENU, w.HINSTANCE, c.c_void_p)
default_proc = bind(user, "DefWindowProcW", LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
send = bind(user, "SendMessageW", LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
font = bind(gdi, "CreateFontW", w.HANDLE, *(c.c_int,) * 5, *(w.DWORD,) * 8, w.LPCWSTR)
delete = bind(gdi, "DeleteObject", w.BOOL, w.HANDLE)
load_cursor = bind(user, "LoadCursorW", w.HANDLE, w.HINSTANCE, c.c_void_p)
load_image = bind(user, "LoadImageW", w.HANDLE, w.HINSTANCE, w.LPCWSTR, w.UINT, c.c_int, c.c_int, w.UINT)
destroy_icon = bind(user, "DestroyIcon", w.BOOL, w.HICON)
IMAGE_ICON, LR_LOADFROMFILE, LR_DEFAULTSIZE = 1, 0x0010, 0x0040
adjust = bind(user, "AdjustWindowRectEx", w.BOOL, c.POINTER(w.RECT), w.DWORD, w.BOOL, w.DWORD)
work_area = bind(user, "SystemParametersInfoW", w.BOOL, w.UINT, w.UINT, c.c_void_p, w.UINT)
set_timer = bind(user, "SetTimer", c.c_size_t, w.HWND, c.c_size_t, w.UINT, c.c_void_p)
kill_timer = bind(user, "KillTimer", w.BOOL, w.HWND, c.c_size_t)
show = bind(user, "ShowWindow", w.BOOL, w.HWND, c.c_int)
set_text = bind(user, "SetWindowTextW", w.BOOL, w.HWND, w.LPCWSTR)
get_text = bind(user, "GetWindowTextW", c.c_int, w.HWND, w.LPWSTR, c.c_int)
text_length = bind(user, "GetWindowTextLengthW", c.c_int, w.HWND)
enable = bind(user, "EnableWindow", w.BOOL, w.HWND, w.BOOL)
destroy = bind(user, "DestroyWindow", w.BOOL, w.HWND)
quit_loop = bind(user, "PostQuitMessage", None, c.c_int)
get_message = bind(user, "GetMessageW", c.c_int, c.POINTER(w.MSG), w.HWND, w.UINT, w.UINT)
dialog_message = bind(user, "IsDialogMessageW", w.BOOL, w.HWND, c.POINTER(w.MSG))
translate = bind(user, "TranslateMessage", w.BOOL, c.POINTER(w.MSG))
dispatch = bind(user, "DispatchMessageW", LRESULT, c.POINTER(w.MSG))


class Window:
    def __init__(self):
        self.instance = module(None)
        self.class_name = "HonkaiDailyControl" + str(os.getpid())
        self.callback = WNDPROC(self.window_proc)
        self.controls = {}
        self.checks = {}
        self.worker = None
        self.closing = False
        self.output = DEFAULT_OUTPUT
        self.window = None
        self.initialized = False
        self.fonts = []
        self.normal = self.make_font(16, 400)
        self.heading = self.make_font(28, 600)
        self.status_font = self.make_font(15, 400)
        self.icon = load_image(None, str(APP_ICON), IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE)
        kind = WindowClass(
            0, self.callback, 0, 0, self.instance, self.icon, load_cursor(None, 32512),
            16, None, self.class_name,
        )
        if not register(c.byref(kind)):
            error = c.WinError(c.get_last_error())
            self.dispose()
            raise error
        try:
            style, extra = 0x00CA0000, 0x10000
            bounds = w.RECT(0, 0, 872, 636)
            adjust(c.byref(bounds), style, False, extra)
            width, height = bounds.right - bounds.left, bounds.bottom - bounds.top
            desk = w.RECT()
            if work_area(0x0030, 0, c.byref(desk), 0):
                x = max(desk.left, (desk.right + desk.left - width) // 2)
                y = max(desk.top, (desk.bottom + desk.top - height) // 2)
            else:
                x = y = -0x80000000
            self.window = create(extra, self.class_name, TITLE, style, x, y, width, height,
                                 None, None, self.instance, None)
            if not self.window:
                raise c.WinError(c.get_last_error())
            self.layout()
            if not set_timer(self.window, 1, 95, None):
                raise c.WinError(c.get_last_error())
            self.initialized = True
            self.refresh()
        except Exception:
            self.dispose()
            raise

    def make_font(self, size, weight):
        handle = font(-size, 0, 0, 0, weight, 0, 0, 0, 1, 0, 0, 5, 0, "Microsoft YaHei UI")
        if handle:
            self.fonts.append(handle)
        return handle

    def control(self, kind, title, rect, style=0, ident=0, font_handle=None, extra=0):
        handle = create(extra, kind, title, CHILD | VISIBLE | style, *rect,
                        self.window, ident or None, self.instance, None)
        if not handle:
            raise c.WinError(c.get_last_error())
        selected_font = font_handle or self.normal
        if selected_font:
            send(handle, 0x0030, selected_font, 1)
        if ident:
            self.controls[ident] = handle
        return handle

    def layout(self):
        self.control("STATIC", TITLE, (23, 14, 820, 36), font_handle=self.heading)
        self.control("STATIC", "勾选本轮步骤。启动后切到游戏登录页、登录福利页或舰桥。", (24, 57, 820, 24))
        self.control("BUTTON", "奖励领取", (23, 89, 398, 253), 7)
        self.control("BUTTON", "资源操作", (440, 89, 408, 253), 7)
        reward_index = resource_index = 0
        for i, step in enumerate(STEPS):
            if step.spends:
                x, y, height = 460, 109 + resource_index * 28, 25
                resource_index += 1
            else:
                x, y, height = 43, 109 + reward_index * 22, 22
                reward_index += 1
            ident = 200 + i
            title = f"{step.label}（{step.frequency}）" if step.frequency else step.label
            self.checks[step.key] = self.control("BUTTON", title, (x, y, 348, height), TAB | 3, ident)
            send(self.checks[step.key], SET_CHECK, 1, 0)
        self.control("STATIC", "委托上限", (461, 257, 90, 25))
        self.control("EDIT", "1", (549, 253, 54, 27), TAB | 0x2000, COUNT, extra=0x200)
        send(self.controls[COUNT], 0x00C5, 1, 0)
        self.control("STATIC", "次", (613, 257, 40, 25))
        self.control("STATIC", "自动运行直接确认，单步 F8 确认、F9 跳过。", (461, 301, 375, 24), font_handle=self.status_font)

        self.control("BUTTON", "运行方式", (23, 354, 398, 72), 7)
        self.control("BUTTON", "单步调试", (42, 381, 126, 26), GROUP | TAB | 9, DEBUG)
        self.control("BUTTON", "自动运行", (177, 381, 127, 26), TAB | 9, AUTO)
        send(self.controls[DEBUG], SET_CHECK, 1, 0)
        self.control("BUTTON", "恢复默认", (440, 376, 101, 32), GROUP | TAB, RESTORE)
        self.control("BUTTON", "清空勾选", (552, 376, 101, 32), TAB, CLEAR)
        self.selection = self.control("STATIC", "", (675, 384, 162, 23), font_handle=self.status_font)

        self.control("BUTTON", "开始运行", (24, 441, 123, 34), TAB | 1, START)
        self.control("BUTTON", "画面预演", (156, 441, 108, 34), TAB, PREVIEW)
        self.control("BUTTON", "停止", (274, 441, 89, 34), TAB, STOP)
        self.control("BUTTON", "打开运行记录", (374, 441, 130, 34), TAB, RECORDS)
        self.status = self.control("STATIC", "待运行", (520, 451, 324, 23), font_handle=self.status_font)
        self.control("STATIC", "运行日志", (24, 491, 824, 24))
        self.log = self.control("EDIT", "", (24, 516, 824, 100),
                                TAB | 0x200000 | 0x0800 | 0x0040 | 0x0004, extra=0x200)

    def selected(self):
        return [key for key, control in self.checks.items() if send(control, GET_CHECK, 0, 0)]

    def refresh(self):
        keys = self.selected()
        busy = self.worker is not None
        set_text(self.selection, f"已勾选 {len(keys)} 项")
        for button in (*self.checks.values(), *(self.controls[i] for i in (DEBUG, AUTO, RESTORE, CLEAR))):
            enable(button, not busy)
        enable(self.controls[COUNT], not busy and "commissions" in keys)
        for ident in (START, PREVIEW):
            enable(self.controls[ident], bool(keys) and not busy)
        enable(self.controls[STOP], busy and not self.worker.stopping)
        enable(self.controls[RECORDS], not busy)

    def append(self, line):
        current = text_length(self.log)
        text = c.c_wchar_p(line + "\r\n")
        send(self.log, 0x00B1, current, current)
        send(self.log, 0x00C2, 0, c.cast(text, c.c_void_p).value)
        send(self.log, 0x00B7, 0, 0)

    def start(self, preview=False):
        keys = self.selected()
        if self.worker or not keys:
            return
        mode = "preview" if preview else "debug" if send(self.controls[DEBUG], GET_CHECK, 0, 0) else "run"
        commissions = 1
        if "commissions" in keys:
            text = c.create_unicode_buffer(5)
            get_text(self.controls[COUNT], text, len(text))
            if text.value not in "12345678" or len(text.value) != 1:
                self.append("请选择 1 到 8 次委托上限。")
                return
            commissions = int(text.value)
        set_text(self.log, "")
        try:
            self.worker = Worker(mode, keys, commissions)
        except OSError as error:
            self.append(f"启动失败：{error}")
            set_text(self.status, "启动失败")
            return
        set_text(self.status, "准备切到游戏")
        self.append("正在加载。看到倒计时后，请切到游戏。")
        self.refresh()

    def stop(self):
        if self.worker and not self.worker.stopping:
            self.worker.stop()
            set_text(self.status, "正在停止")
            self.refresh()

    def poll(self):
        if self.worker is None:
            return
        for _ in range(60):
            try:
                event, value = self.worker.messages.get_nowait()
            except Empty:
                return
            if event == "line":
                self.append(value)
                if value.startswith("执行 "):
                    set_text(self.status, value)
                elif "秒内切到崩坏3窗口" in value:
                    set_text(self.status, "请切到崩坏3窗口")
                continue
            stopped = self.worker.stopping
            self.worker.cleanup()
            self.worker = None
            set_text(self.status, "已停止" if stopped else "已完成" if value == 0 else "运行中止，请查看日志")
            self.refresh()
            if self.closing:
                destroy(self.window)
            return

    def command(self, ident):
        if ident == START:
            self.start()
        elif ident == PREVIEW:
            self.start(preview=True)
        elif ident == STOP:
            self.stop()
        elif ident == RECORDS and not self.worker:
            self.output.mkdir(parents=True, exist_ok=True)
            os.startfile(self.output)
        elif ident in (RESTORE, CLEAR) and not self.worker:
            for handle in self.checks.values():
                send(handle, SET_CHECK, int(ident == RESTORE), 0)
            if ident == RESTORE:
                set_text(self.controls[COUNT], "1")
            self.refresh()
        elif ident >= 200:
            self.refresh()

    def window_proc(self, handle, message, wparam, lparam):
        try:
            if self.initialized and message == CLICK and not (wparam >> 16):
                self.command(wparam & 65535)
                return 0
            if message == TIMER:
                self.poll()
                return 0
            if message == CLOSE and self.worker:
                self.closing = True
                self.stop()
                return 0
            if message == DESTROY:
                kill_timer(handle, 1)
                self.window = None
                quit_loop(0)
                return 0
        except (OSError, RuntimeError) as error:
            if self.initialized:
                self.append(str(error))
            return 0
        return default_proc(handle, message, wparam, lparam)

    def free_fonts(self):
        for handle in self.fonts:
            delete(handle)
        self.fonts.clear()

    def dispose(self):
        if self.window:
            destroy(self.window)
        unregister(self.class_name, self.instance)
        if self.icon:
            destroy_icon(self.icon)
            self.icon = None
        self.free_fonts()

    def run(self):
        show(self.window, 5)
        message = w.MSG()
        while True:
            result = get_message(c.byref(message), None, 0, 0)
            if result == 0:
                return int(message.wParam)
            if result < 0:
                raise c.WinError(c.get_last_error())
            if not self.window or not dialog_message(self.window, c.byref(message)):
                translate(c.byref(message))
                dispatch(c.byref(message))


def launch():
    window = Window()
    try:
        return window.run()
    finally:
        window.dispose()
