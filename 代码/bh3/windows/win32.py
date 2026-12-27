"""Windows 屏幕截图、前台窗口检查和鼠标输入。"""

import ctypes as c
from ctypes import wintypes as w
import struct
import time
import zlib

from .win_access import check_input_access
from .find_game import running_games


WIDTH, HEIGHT = 680, 382
RGB24 = 0x21808  # GDI+ PixelFormat24bppRGB，内存中按 BGR 排列。
WM_CLOSE = 0x0010
P = c.c_void_p
I = c.c_int
U = c.c_uint
F = c.c_float
user, gdi, gdip = (c.WinDLL(name, use_last_error=True) for name in (
    "user32", "gdi32", "gdiplus",
))


def bind(dll, name, result, *args):
    function = getattr(dll, name)
    function.restype, function.argtypes = result, args
    return function


class GdiStartup(c.Structure):
    _fields_ = [("version", U), ("callback", P), ("background", I), ("codecs", I)]


class BitmapData(c.Structure):
    _fields_ = [
        ("width", U), ("height", U), ("stride", I), ("format", I),
        ("scan", P), ("reserved", c.c_size_t),
    ]


class Rect(c.Structure):
    _fields_ = [("x", I), ("y", I), ("width", I), ("height", I)]


class MouseInput(c.Structure):
    _fields_ = [
        ("x", w.LONG), ("y", w.LONG), ("data", w.DWORD), ("flags", w.DWORD),
        ("time", w.DWORD), ("extra", c.c_size_t),
    ]


class Input(c.Structure):
    _fields_ = [("type", w.DWORD), ("mouse", MouseInput)]


class Message(c.Structure):
    _fields_ = [
        ("window", w.HWND), ("message", U), ("wparam", w.WPARAM), ("lparam", w.LPARAM),
        ("time", w.DWORD), ("point", w.POINT), ("reserved", w.DWORD),
    ]


startup = bind(gdip, "GdiplusStartup", I, c.POINTER(c.c_size_t), c.POINTER(GdiStartup), P)
shutdown = bind(gdip, "GdiplusShutdown", None, c.c_size_t)
load_image = bind(gdip, "GdipLoadImageFromFile", I, w.LPCWSTR, c.POINTER(P))
image_width = bind(gdip, "GdipGetImageWidth", I, P, c.POINTER(U))
image_height = bind(gdip, "GdipGetImageHeight", I, P, c.POINTER(U))
image_format = bind(gdip, "GdipGetImagePixelFormat", I, P, c.POINTER(I))
dispose_image = bind(gdip, "GdipDisposeImage", I, P)
new_bitmap = bind(gdip, "GdipCreateBitmapFromScan0", I, I, I, I, I, P, c.POINTER(P))
from_hbitmap = bind(gdip, "GdipCreateBitmapFromHBITMAP", I, P, P, c.POINTER(P))
new_graphics = bind(gdip, "GdipGetImageGraphicsContext", I, P, c.POINTER(P))
dispose_graphics = bind(gdip, "GdipDeleteGraphics", I, P)
interpolation = bind(gdip, "GdipSetInterpolationMode", I, P, I)
draw = bind(gdip, "GdipDrawImageRectRectI", I, P, P, I, I, I, I, I, I, I, I, I, P, P, P)
lock = bind(gdip, "GdipBitmapLockBits", I, P, c.POINTER(Rect), U, I, c.POINTER(BitmapData))
unlock = bind(gdip, "GdipBitmapUnlockBits", I, P, c.POINTER(BitmapData))

foreground = bind(user, "GetForegroundWindow", P)
post_message = bind(user, "PostMessageW", w.BOOL, w.HWND, U, w.WPARAM, w.LPARAM)
window_text = bind(user, "GetWindowTextW", I, P, w.LPWSTR, I)
enum_callback = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
enum_windows = bind(user, "EnumWindows", w.BOOL, enum_callback, w.LPARAM)
visible_window = bind(user, "IsWindowVisible", w.BOOL, P)
minimized_window = bind(user, "IsIconic", w.BOOL, P)
show_window_async = bind(user, "ShowWindowAsync", w.BOOL, P, I)
set_foreground = bind(user, "SetForegroundWindow", w.BOOL, P)
allow_foreground = bind(user, "AllowSetForegroundWindow", w.BOOL, w.DWORD)
window_thread = bind(user, "GetWindowThreadProcessId", w.DWORD, P, c.POINTER(w.DWORD))
client_rect = bind(user, "GetClientRect", w.BOOL, P, c.POINTER(w.RECT))
client_to_screen = bind(user, "ClientToScreen", w.BOOL, P, c.POINTER(w.POINT))
window_at = bind(user, "WindowFromPoint", P, w.POINT)
window_root = bind(user, "GetAncestor", P, P, U)
set_window_pos = bind(user, "SetWindowPos", w.BOOL, P, P, I, I, I, I, U)
set_display_affinity = bind(user, "SetWindowDisplayAffinity", w.BOOL, P, U)
window_class = bind(user, "GetClassNameW", I, P, w.LPWSTR, I)
get_dc = bind(user, "GetDC", P, P)
release_dc = bind(user, "ReleaseDC", I, P, P)
get_key = bind(user, "GetAsyncKeyState", w.SHORT, I)
register_hotkey = bind(user, "RegisterHotKey", w.BOOL, P, I, U, U)
unregister_hotkey = bind(user, "UnregisterHotKey", w.BOOL, P, I)
peek_message = bind(user, "PeekMessageW", w.BOOL, c.POINTER(Message), P, U, U, U)
set_cursor = bind(user, "SetCursorPos", w.BOOL, I, I)
get_cursor = bind(user, "GetCursorPos", w.BOOL, c.POINTER(w.POINT))
screen_metric = bind(user, "GetSystemMetrics", I, I)
send_input = bind(user, "SendInput", U, U, c.POINTER(Input), I)
compatible_dc = bind(gdi, "CreateCompatibleDC", P, P)
compatible_bitmap = bind(gdi, "CreateCompatibleBitmap", P, P, I, I)
select_object = bind(gdi, "SelectObject", P, P, P)
bit_blt = bind(gdi, "BitBlt", w.BOOL, P, I, I, I, I, P, I, I, w.DWORD)
delete_dc = bind(gdi, "DeleteDC", w.BOOL, P)
delete_object = bind(gdi, "DeleteObject", w.BOOL, P)


def checked(result):
    if result:
        raise RuntimeError(f"GDI+ 图像操作失败（状态 {result}）")


class Images:
    def __enter__(self):
        self.token = c.c_size_t()
        checked(startup(c.byref(self.token), c.byref(GdiStartup(1)), None))
        return self

    def __exit__(self, *_):
        shutdown(self.token)

    @staticmethod
    def from_file(path, number):
        source = P()
        checked(load_image(str(path), c.byref(source)))
        try:
            width, height = U(), U()
            checked(image_width(source, c.byref(width)))
            checked(image_height(source, c.byref(height)))
            size = width.value, height.value
            if size == (WIDTH, HEIGHT):
                # 已归一化的 RGB 截图无需二次绘制。透明图仍按原方式合成到黑底。
                pixel_format = I()
                checked(image_format(source, c.byref(pixel_format)))
                if pixel_format.value == RGB24:
                    return bitmap_pixels(source)
            if number == 40 and size == (1924, 1119):
                return resized(source, 2, 39, 1920, 1080)
            if number == 68 and size == (1922, 1085):
                return resized(source, 1, 4, 1920, 1080)
            return resized(source, 0, 0, *size)
        finally:
            dispose_image(source)


def bitmap_pixels(bitmap):
    """取出不带行填充的 680×382 BGR 数据，兼容反向存储的位图。"""
    region, data = Rect(0, 0, WIDTH, HEIGHT), BitmapData()
    checked(lock(bitmap, c.byref(region), 1, RGB24, c.byref(data)))
    try:
        stride = WIDTH * 3
        if data.stride == stride:
            return c.string_at(data.scan, stride * HEIGHT)
        return b"".join(c.string_at(data.scan + row * data.stride, stride) for row in range(HEIGHT))
    finally:
        unlock(bitmap, c.byref(data))


def resized(source, x, y, width, height):
    result, graphics = P(), P()
    checked(new_bitmap(WIDTH, HEIGHT, 0, RGB24, None, c.byref(result)))
    try:
        checked(new_graphics(result, c.byref(graphics)))
        try:
            checked(interpolation(graphics, 6))
            checked(draw(graphics, source, 0, 0, WIDTH, HEIGHT, x, y, width, height, 2, None, None, None))
        finally:
            dispose_graphics(graphics)
        return bitmap_pixels(result)
    finally:
        dispose_image(result)


def preview_png(bgr, point=None, *, compression=zlib.Z_DEFAULT_COMPRESSION):
    pixels = bytearray(bgr)
    if point:
        x, y = point
        for i in range(-10, 11):
            for a, b in ((x + i, y), (x, y + i)):
                if 0 <= a < WIDTH and 0 <= b < HEIGHT:
                    offset = (b * WIDTH + a) * 3
                    pixels[offset:offset + 3] = b"\x00\xff\x00"
    pixels[0::3], pixels[2::3] = pixels[2::3], pixels[0::3]
    stride = WIDTH * 3
    raw = b"".join(b"\0" + pixels[start:start + stride] for start in range(0, len(pixels), stride))

    def chunk(kind, value):
        return struct.pack(">I", len(value)) + kind + value + struct.pack(">I", zlib.crc32(kind + value))

    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(
        ">IIBBBBB", WIDTH, HEIGHT, 8, 2, 0, 0, 0,
    )) + chunk(b"IDAT", zlib.compress(raw, compression)) + chunk(b"IEND", b"")


def write_preview(path, bgr, point=None):
    path.write_bytes(preview_png(bgr, point))


def enable_dpi_awareness():
    try:
        if bind(user, "SetProcessDpiAwarenessContext", w.BOOL, P)(P(-4)):
            return
    except AttributeError:
        pass
    bind(user, "SetProcessDPIAware", w.BOOL)()


def pressed(code):
    return bool(get_key(code) & 0x8000)


class PromptKeys:
    """只在等待确认期间接收 Windows 热键消息。"""

    def __init__(self, keys):
        self.keys = keys

    def __enter__(self):
        self.registered = {
            key for key in self.keys if register_hotkey(None, key, 0x4000, key)
        }
        self.previous = {key for key in self.keys if pressed(key)}
        self.held = set(self.previous)
        self.messages()
        return self

    def messages(self):
        result = set()
        message = Message()
        while peek_message(c.byref(message), None, 0x0312, 0x0312, 1):
            if message.message == 0x0312 and message.wparam in self.registered:
                result.add(int(message.wparam))
        return result

    def poll(self):
        current = {key for key in self.keys if pressed(key)}
        queued = self.messages()
        fallback = current - self.previous - self.registered
        self.previous = current
        self.held.intersection_update(current)
        return (queued | fallback) - self.held

    def __exit__(self, *_):
        for key in self.registered:
            unregister_hotkey(None, key)
        self.messages()


class PointerNotReady(RuntimeError):
    """鼠标位置暂不可用，而且尚未发送按键。"""


class WindowNotReady(RuntimeError):
    """游戏窗口暂未处于可截图的前台状态。"""


def cursor_position():
    point = w.POINT()
    c.set_last_error(0)
    if not get_cursor(c.byref(point)):
        raise RuntimeError(f"Windows 无法读取鼠标位置（GetCursorPos={c.get_last_error()}）。")
    return point.x, point.y


def near_target(position, target):
    return abs(position[0] - target[0]) <= 2 and abs(position[1] - target[1]) <= 2


def move_with_input(x, y):
    left, top, width, height = (screen_metric(metric) for metric in (76, 77, 78, 79))
    if not (left <= x < left + width and top <= y < top + height):
        raise PointerNotReady(f"目标坐标 ({x}, {y}) 不在当前屏幕范围内。")
    absolute_x = (2 * (x - left) + 1) * 65536 // (2 * width)
    absolute_y = (2 * (y - top) + 1) * 65536 // (2 * height)
    flags = 0x8000 | 0x4000 | 0x0001  # 绝对坐标、虚拟桌面、移动。
    movement = Input(0, MouseInput(x=absolute_x, y=absolute_y, flags=flags))
    c.set_last_error(0)
    if send_input(1, c.byref(movement), c.sizeof(Input)) != 1:
        return c.get_last_error()
    return None


def window_pid(handle):
    pid = w.DWORD()
    if handle:
        window_thread(handle, c.byref(pid))
    return pid.value


def game_windows(pids):
    candidates = []

    @enum_callback
    def collect(handle, _):
        if visible_window(handle) and window_pid(handle) in pids:
            text = c.create_unicode_buffer(256)
            window_text(handle, text, len(text))
            if text.value:
                rect = w.RECT()
                if client_rect(handle, c.byref(rect)) and rect.right >= 640 and rect.bottom >= 360:
                    candidates.append((rect.right * rect.bottom, handle))
        return True

    enum_windows(collect, 0)
    return [handle for _, handle in sorted(candidates, reverse=True)]


def activate_game_window(handle):
    if minimized_window(handle):
        show_window_async(handle, 9)
    set_foreground(handle)


def client_bounds(handle):
    rect, point = w.RECT(), w.POINT()
    if not client_rect(handle, c.byref(rect)) or not client_to_screen(handle, c.byref(point)):
        raise RuntimeError("无法读取游戏窗口位置。")
    if rect.right <= 0 or rect.bottom <= 0:
        raise RuntimeError("游戏窗口最小化。")
    return point.x, point.y, rect.right, rect.bottom


class GameWindow:
    def __init__(self, handle=None, *, expected_pid=None):
        if handle is None:
            handle = foreground()
            text = c.create_unicode_buffer(256)
            window_text(handle, text, len(text))
            if not ("崩坏3" in text.value or "Honkai Impact 3" in text.value) or text.value == "崩坏3日常清理":
                raise RuntimeError("当前前台窗口不是崩坏3，请切到游戏窗口后重试。")
        self.handle = handle
        self.pid = window_pid(handle)
        if not self.pid or (expected_pid is not None and self.pid != expected_pid):
            raise RuntimeError("游戏窗口的进程已变化，请重新开始。")
        _, _, width, height = self.bounds()
        if width < 960 or abs(width / height - 16 / 9) > 0.018:
            raise RuntimeError("请把游戏设为 16:9 窗口或无边框模式，客户区至少 960×540。")
        self.size = width, height

    def bounds(self):
        if window_pid(self.handle) != self.pid:
            raise RuntimeError("游戏窗口已关闭或进程已变化，请重新开始。")
        if self.handle != foreground() or minimized_window(self.handle):
            raise WindowNotReady("游戏窗口已失去焦点。")
        return client_bounds(self.handle)

    def checked_bounds(self):
        x, y, w_, h_ = self.bounds()
        if (w_, h_) != self.size:
            raise RuntimeError("游戏窗口尺寸已改变，请重新启动。")
        probes = [(x + dx, y + dy) for dx in (8, w_ // 2, w_ - 9) for dy in (8, h_ // 2, h_ - 9)]
        if any(window_root(window_at(w.POINT(*p)), 2) != self.handle for p in probes):
            raise WindowNotReady("游戏窗口不完整可见，可能被遮挡或移出屏幕。")
        return x, y, w_, h_

    def check_hit(self, point):
        x, y = point
        hit = window_at(w.POINT(x, y))
        pid = window_pid(hit)
        if hit and pid == self.pid:
            root = window_root(hit, 2)
            if root == self.handle:
                return
            # 同一游戏进程拥有的无标题辅助窗口可覆盖客户区的一部分。
            title = c.create_unicode_buffer(2)
            if (root and window_root(root, 3) == self.handle
                    and not window_text(root, title, len(title))):
                return
        self.bounds()
        kind = c.create_unicode_buffer(128)
        if hit:
            window_class(hit, kind, len(kind))
        name = kind.value or "无窗口"
        raise PointerNotReady(
            f"点击位置 ({x}, {y}) 未命中当前游戏窗口，命中 {name}（PID {pid}，游戏 PID {self.pid}）。"
        )

    def capture(self):
        x, y, width, height = bounds = self.checked_bounds()
        screen = get_dc(None)
        memory = compatible_dc(screen) if screen else None
        bitmap = compatible_bitmap(screen, width, height) if memory else None
        image = P()
        try:
            if not bitmap:
                raise RuntimeError("无法分配截图缓冲区。")
            old = select_object(memory, bitmap)
            if not old:
                raise RuntimeError("无法选取截图缓冲区。")
            try:
                copied = bit_blt(memory, 0, 0, width, height, screen, x, y, 0x40CC0020)
            finally:
                select_object(memory, old)
            if self.checked_bounds() != bounds:
                raise WindowNotReady("截图期间游戏窗口发生移动。")
            if not copied:
                raise RuntimeError("无法截取游戏窗口。")
            checked(from_hbitmap(bitmap, None, c.byref(image)))
            return resized(image, 0, 0, width, height)
        finally:
            if image:
                dispose_image(image)
            if bitmap:
                delete_object(bitmap)
            if memory:
                delete_dc(memory)
            if screen:
                release_dc(None, screen)

    def move_pointer(self, point):
        self.require_input_access()
        x, y, width, height = bounds = self.checked_bounds()
        target = (
            x + width * (2 * point[0] + 1) // (2 * WIDTH),
            y + height * (2 * point[1] + 1) // (2 * HEIGHT),
        )
        self.check_hit(target)
        if near_target(cursor_position(), target):
            return bounds, target
        c.set_last_error(0)
        moved = set_cursor(*target)
        cursor_error = c.get_last_error()
        if moved and near_target(cursor_position(), target):
            return bounds, target
        if not moved and cursor_error == 5:
            self.bounds()
            raise RuntimeError("Windows 拒绝移动鼠标（SetCursorPos=5）。请检查游戏与工具的权限级别及当前桌面。")
        if self.checked_bounds() != bounds:
            raise WindowNotReady("备用鼠标定位前游戏窗口发生移动。")
        self.check_hit(target)
        injected_error = move_with_input(*target)
        if injected_error is not None:
            raise RuntimeError(
                f"Windows 未接受鼠标移动（SetCursorPos={cursor_error}，SendInput={injected_error}）。"
                "请检查游戏与工具是否在同一桌面、权限级别是否一致。"
            )
        for _ in range(6):
            actual = cursor_position()
            if near_target(actual, target):
                return bounds, target
            time.sleep(0.015)
        raise PointerNotReady(f"鼠标未到达点击位置，目标 {target}，实际 {actual}。")

    def require_input_access(self):
        if not getattr(self, "_access_checked", False):
            check_input_access(self.pid)
            self._access_checked = True

    def close_game(self):
        """仅请求本轮绑定的 BH3.exe 窗口正常退出，不强制终止进程。"""
        if not any(game.pid == self.pid for game in running_games()):
            raise RuntimeError("未找到本轮绑定的 BH3.exe 进程。")
        self.checked_bounds()
        if not post_message(self.handle, WM_CLOSE, 0, 0):
            raise c.WinError(c.get_last_error())
        for _ in range(40):
            if window_pid(self.handle) != self.pid:
                return True
            time.sleep(0.2)
        return window_pid(self.handle) != self.pid

    def click(self, point, *, hold=0, check_stop):
        bounds, target = self.move_pointer(point)
        if self.checked_bounds() != bounds:
            raise WindowNotReady("发送点击前游戏窗口发生移动。")
        actual = cursor_position()
        if not near_target(actual, target):
            self.bounds()
            raise PointerNotReady(f"发送点击前鼠标离开了目标，目标 {target}，实际 {actual}。")
        self.check_hit(actual)
        if self.bounds() != bounds:
            raise WindowNotReady("发送点击前游戏窗口发生移动。")
        check_stop()
        if hold > 0:
            self.send_mouse(2)
            try:
                deadline = time.monotonic() + hold
                while (remaining := deadline - time.monotonic()) > 0:
                    check_stop()
                    time.sleep(min(remaining, 0.05))
            finally:
                self.send_mouse(4)
        else:
            self.send_mouse(2, 4)

    @staticmethod
    def send_mouse(*flags):
        mouse = (Input * len(flags))(*(Input(0, MouseInput(flags=flag)) for flag in flags))
        c.set_last_error(0)
        sent = send_input(len(flags), mouse, c.sizeof(Input))
        error = c.get_last_error()
        if sent == len(flags):
            return
        if sent == 1 or flags == (4,):
            up = Input(0, MouseInput(flags=4))
            send_input(1, c.byref(up), c.sizeof(Input))
        raise RuntimeError(
            f"Windows 只接受了 {sent}/{len(flags)} 个点击事件（SendInput={error}）。"
            "请检查游戏和工具的权限级别。"
        )
