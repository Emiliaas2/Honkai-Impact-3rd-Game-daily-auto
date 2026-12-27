"""与游戏窗口对齐的只读运行日志。"""

from ctypes import wintypes
import sys
import time

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter
from PySide6.QtWidgets import QWidget

from bh3.windows.win32 import (
    client_bounds, foreground, minimized_window, set_display_affinity, set_window_pos,
    window_at, window_pid, window_root,
)


class GameLogOverlay(QWidget):
    def __init__(self, colors):
        flags = Qt.WindowType
        super().__init__(None, flags.Tool | flags.FramelessWindowHint | flags.WindowStaysOnTopHint
                         | flags.WindowTransparentForInput | flags.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle("崩坏3游戏内日志")
        self.native_handle = None
        self.colors = colors
        self.reset()

    def reset(self):
        self.hide()
        self.target = None
        self.placed = None
        self.task = "崩坏3日常清理"
        self.action = ""
        self.phase = "等待游戏窗口"
        self.tone = "accent_text"
        self.expires = None

    def set_colors(self, colors):
        self.colors = colors
        self.update()

    def consume(self, entries):
        for entry in entries:
            event = entry.get("事件")
            step = entry.get("步骤", "")
            if event == "游戏窗口":
                handle, pid = entry.get("窗口句柄"), entry.get("进程号")
                if isinstance(handle, int) and isinstance(pid, int) and handle > 0 and pid > 0:
                    self.target = handle, pid
            elif event == "执行项目":
                self.task = step
                self.phase = "开始执行"
                self.tone = "accent_text"
            elif event == "已点击":
                self.action = f"点击 · {step}"
            elif event == "等待界面":
                self.phase = f"等待 · {step}"
            elif event == "运行暂停":
                self.phase = "已暂停 · 请切回游戏"
            elif event == "恢复运行":
                self.phase = f"{'F8 确认' if entry.get('等待确认') else '继续'} · {step}"
            elif event in {"等待单步", "等待资源确认"}:
                self.phase = f"F8 确认 · {step}"
            elif event == "任务结果":
                self.action = f"{entry.get('结果', '')} · {step}"
                self.phase = entry.get("原因", "")
                self.tone = "warning_text" if entry.get("结果") in ("待核对", "部分完成", "失败") else "success_text"
            elif event == "中止":
                self.task = f"中止 · {step}"
                self.phase = entry.get("原因", "请查看运行记录")
                self.tone = "warning_text"
            elif event == "完成":
                self.task = "本轮已完成"
                self.phase = step
                self.tone = "success_text"
        if entries:
            self.update()

    def finish(self):
        self.expires = time.monotonic() + 6

    @property
    def active(self):
        return self.target is not None and (self.expires is None or time.monotonic() < self.expires)

    def sync(self):
        if not self.active:
            self.hide()
            return
        handle, pid = self.target
        if foreground() != handle or minimized_window(handle) or window_pid(handle) != pid:
            self.hide()
            return
        try:
            x, y, width, height = client_bounds(handle)
        except RuntimeError:
            self.hide()
            return
        placement = (x + round(width * 32 / 1920), y + round(height * 744 / 1080),
                     round(width * 400 / 1920), round(height * 90 / 1080))
        if self.isVisible() and placement == self.placed:
            return
        hwnd = int(self.winId())
        if hwnd != self.native_handle:
            # 在旧版 Windows 上，同一个参数会将捕获区域变成黑色。
            if sys.getwindowsversion().build < 19041 or not set_display_affinity(hwnd, 0x11):
                raise RuntimeError("Windows 未能将浮层排除在截图之外。")
            self.native_handle = hwnd
        if not self.isVisible():
            # Qt 在首次显示时会应用缓存的尺寸，显示后再设置最终物理像素位置。
            self.resize(1, 1)
            self.show()
        if not set_window_pos(hwnd, -1, *placement, 0x0010):  # HWND_TOPMOST, SWP_NOACTIVATE
            self.hide()
            raise RuntimeError("Windows 未能定位游戏内日志。")
        left, top, overlay_width, overlay_height = placement
        center = wintypes.POINT(left + overlay_width // 2, top + overlay_height // 2)
        if foreground() != handle:
            self.hide()
            return
        if window_root(window_at(center), 2) != handle:
            self.hide()
            raise RuntimeError("浮层未通过鼠标穿透检查。")
        self.placed = placement

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        background = QColor(self.colors["window"])
        background.setAlpha(235)
        painter.setBrush(background)
        scale = self.height() / 90
        painter.drawRoundedRect(QRectF(self.rect()), 9 * scale, 9 * scale)
        padding = round(12 * scale)
        row_height = (self.height() - 2 * padding) / 3
        rows = ((self.task, "title"), (self.action, "text"), (self.phase, self.tone))
        for i, (text, color) in enumerate(rows):
            font = self.font()
            font.setPixelSize(max(8, round((15 if i == 0 else 13) * scale)))
            font.setBold(i == 0)
            painter.setFont(font)
            painter.setPen(QColor(self.colors[color]))
            width = self.width() - 2 * padding
            text = QFontMetrics(font).elidedText(text, Qt.TextElideMode.ElideRight, width)
            box = QRectF(padding, padding + i * row_height, width, row_height)
            painter.drawText(box, Qt.AlignmentFlag.AlignVCenter, text)
