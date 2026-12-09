"""Qt 桌面界面，显示运行子进程的实时状态或历史截图。"""

from base64 import b64decode
from datetime import datetime
from pathlib import Path
from queue import Empty
import sys

from PySide6.QtCore import QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QCloseEvent, QDesktopServices, QFont, QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QMainWindow,
    QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSizePolicy,
    QSpinBox, QSplitter, QVBoxLayout, QWidget,
)

from bh3.automation.steps import DEFAULT_STEPS, STEP_BY_KEY, STEPS
from bh3.paths import APP_ICON, DEFAULT_GAME_SETTINGS, DEFAULT_OUTPUT, ENTRY_SCRIPT, FROZEN
from bh3.runtime.game_launch import STARTUP_UNAVAILABLE_EXIT
from bh3.runtime.worker import Worker
from bh3.storage.debug_trace import create_record_directory
from bh3.storage.game_settings import load_game_path, read_settings, save_setting
from bh3.storage.run_history import RunProgress, TraceReader, latest_progress
from bh3.storage.task_presets import BUILT_IN_PRESETS, TaskSelection, load_presets, save_presets
from bh3.windows.win32 import allow_foreground
from bh3.windows.win_access import reopen_gui_as_admin

from .game_overlay import GameLogOverlay
from .game_path_dialog import GamePathDialog
from .qt_theme import apply_theme


GROUPS = (
    ("登录福利", ("sign", "month")),
    ("舰团", ("fleet_pool", "fleet_contribution", "commissions")),
    ("家园", ("home_gold", "expedition_rewards", "work_rewards", "expedition_dispatch", "work_dispatch")),
    ("材料", ("material_sweep",)),
    ("日常", ("early_tasks", "daily_rewards")),
)


def label(text, name=""):
    entry = QLabel(text)
    entry.setTextFormat(Qt.TextFormat.PlainText)
    if name:
        entry.setObjectName(name)
    return entry


def button(text, role="secondary"):
    entry = QPushButton(text)
    entry.setProperty("role", role)
    entry.setCursor(Qt.CursorShape.PointingHandCursor)
    return entry


def panel(name, padding=16):
    widget = QFrame()
    widget.setObjectName(name)
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(padding, padding, padding, padding)
    layout.setSpacing(10)
    return widget, layout


def refresh_style(widget):
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


class ThemeButton(QPushButton):
    def __init__(self, text):
        super().__init__(text)
        self.setObjectName("themeToggle")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setToolTip("在浅色和深色主题之间切换")

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.hasFocus():
            self.clearFocus()
        super().mousePressEvent(event)


class OverlayCheckBox(QCheckBox):
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.hasFocus():
            self.clearFocus()
        super().mousePressEvent(event)


class Screenshot(QLabel):
    def __init__(self):
        super().__init__()
        self.setObjectName("screen")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(225, 162)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.setWordWrap(True)
        self.original = QPixmap()
        self.placeholder("启动预演或运行后，这里会显示游戏截图")

    def placeholder(self, message):
        self.original = QPixmap()
        self.clear()
        self.setText(message)

    def load(self, path):
        image = QPixmap(str(path))
        return self.show_image(image)

    def load_data(self, png):
        image = QPixmap()
        image.loadFromData(png, "PNG")
        return self.show_image(image)

    def show_image(self, image):
        if image.isNull():
            return False
        self.original = image
        self.fit()
        return True

    def fit(self):
        if not self.original.isNull():
            size = self.contentsRect().size()
            self.setPixmap(self.original.scaled(
                size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation,
            ))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()


class DailyWindow(QMainWindow):
    def __init__(self, output=None, settings_file=None, *, no_history=None):
        super().__init__()
        self.setWindowTitle("崩坏3日常清理")
        self.setMinimumSize(940, 660)
        screen = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1180, max(940, screen.width() - 48)),
                    min(780, max(660, screen.height() - 48)))
        self.output = output if output is not None else DEFAULT_OUTPUT
        self.settings_file = settings_file if settings_file is not None else DEFAULT_GAME_SETTINGS
        self.presets_file = self.settings_file.with_name("任务预设.json")
        self.saved_presets = {}
        self.run_result = RunProgress()
        self.worker = None
        self.run_log = None
        self.trace = None
        self.mode = None
        self.closing = False
        self.total_steps = 0
        self.checks = {}
        try:
            settings = read_settings(self.settings_file)
        except (OSError, ValueError):
            settings = {}
        self.theme = "light" if settings.get("theme") == "light" else "dark"
        save_history = settings.get("save_history")
        if no_history is not None:
            save_history = not no_history
        elif not isinstance(save_history, bool):
            save_history = not FROZEN
        self.overlay_blocked = False
        self.overlay = GameLogOverlay(apply_theme(QApplication.instance(), self.theme))
        self.build(show_game_log=settings.get("show_game_log") is not False, save_history=save_history)
        try:
            self.saved_presets = load_presets(self.presets_file)
        except (OSError, ValueError) as error:
            self.append_log(f"读取任务预设失败。{error}")
        if save_history:
            try:
                self.run_result = latest_progress(self.output)
            except OSError as error:
                self.append_log(f"读取运行记录失败。{error}")
        self.refresh_presets()
        self.refresh_run_result()
        self.refresh_game_path()
        self.apply_defaults()
        self.timer = QTimer(self)
        self.timer.setInterval(130)
        self.timer.timeout.connect(self.poll)
        self.timer.timeout.connect(self.sync_overlay)
        self.timer.start()

    def build(self, *, show_game_log, save_history):
        root = QWidget()
        root.setObjectName("app")
        self.setCentralWidget(root)
        page = QVBoxLayout(root)
        page.setContentsMargins(25, 19, 25, 17)
        page.setSpacing(13)

        header = QHBoxLayout()
        header.setSpacing(10)
        avatar = label("", "brandMark")
        avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        avatar.setFixedSize(48, 48)
        avatar.setPixmap(self.windowIcon().pixmap(QSize(38, 38), self.devicePixelRatioF()))
        header.addWidget(avatar, alignment=Qt.AlignmentFlag.AlignVCenter)
        heading = QVBoxLayout()
        heading.setSpacing(1)
        heading.addWidget(label("崩坏3日常清理", "title"))
        self.game_location = label("", "muted")
        heading.addWidget(self.game_location)
        header.addLayout(heading)
        header.addStretch()
        self.overlay_check = OverlayCheckBox("游戏内显示日志")
        self.overlay_check.setCursor(Qt.CursorShape.PointingHandCursor)
        self.overlay_check.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.overlay_check.setChecked(show_game_log)
        self.overlay_check.setToolTip("在游戏左下角显示当前任务和最新状态")
        self.overlay_check.clicked.connect(self.toggle_game_log)
        header.addWidget(self.overlay_check, alignment=Qt.AlignmentFlag.AlignVCenter)
        self.theme_button = ThemeButton(self.theme_button_text())
        self.theme_button.clicked.connect(self.toggle_theme)
        header.addWidget(self.theme_button, alignment=Qt.AlignmentFlag.AlignVCenter)
        self.admin_button = button("管理员重开", "quiet")
        self.admin_button.hide()
        self.admin_button.clicked.connect(self.reopen_as_admin)
        header.addWidget(self.admin_button, alignment=Qt.AlignmentFlag.AlignVCenter)
        self.game_path_button = button("游戏路径", "quiet")
        self.game_path_button.clicked.connect(self.open_game_path)
        header.addWidget(self.game_path_button, alignment=Qt.AlignmentFlag.AlignVCenter)
        page.addLayout(header)

        body = QSplitter(Qt.Orientation.Horizontal)
        body.setChildrenCollapsible(False)
        body.setHandleWidth(11)
        body.addWidget(self.task_picker())
        body.addWidget(self.dashboard(save_history))
        body.setStretchFactor(0, 0)
        body.setStretchFactor(1, 1)
        body.setSizes([300, 823])
        page.addWidget(body, 1)
        page.addWidget(self.toolbar())
        # 首次打开时由内容区接收焦点，按 Tab 后再进入第一个控件。
        root.setFocus(Qt.FocusReason.OtherFocusReason)

    def task_picker(self):
        picker, layout = panel("panel")
        picker.setMinimumWidth(285)
        title = QHBoxLayout()
        title.addWidget(label("任务清单", "section"))
        title.addStretch()
        self.count = label("", "count")
        title.addWidget(self.count)
        layout.addLayout(title)

        presets = QHBoxLayout()
        presets.setSpacing(8)
        self.preset_box = QComboBox()
        self.preset_box.setAccessibleName("任务预设")
        self.preset_box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.preset_box.setMinimumContentsLength(8)
        self.preset_box.activated.connect(self.use_preset)
        presets.addWidget(self.preset_box, 1)
        self.save_preset_button = button("保存预设", "quiet")
        self.save_preset_button.clicked.connect(self.save_preset)
        presets.addWidget(self.save_preset_button)
        layout.addLayout(presets)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        groups = QWidget()
        groups.setObjectName("taskList")
        content = QVBoxLayout(groups)
        content.setContentsMargins(0, 0, 6, 0)
        content.setSpacing(0)
        for index, (name, keys) in enumerate(GROUPS):
            box, group = panel("group", 0)
            box.setProperty("divider", index < len(GROUPS) - 1)
            group.setContentsMargins(5, 5, 3, 5)
            group.setSpacing(1)
            group.addWidget(label(name, "groupTitle"))
            for key in keys:
                step = STEP_BY_KEY[key]
                line = QHBoxLayout()
                line.setSpacing(3)
                check = QCheckBox(step.label)
                check.setCursor(Qt.CursorShape.PointingHandCursor)
                check.toggled.connect(self.refresh_selection)
                self.checks[key] = check
                line.addWidget(check, 1)
                if step.spends:
                    line.addWidget(label("消耗资源", "cost"))
                group.addLayout(line)
            if "commissions" in keys:
                self.commission_row = QWidget()
                line = QHBoxLayout(self.commission_row)
                line.setContentsMargins(0, 3, 0, 0)
                line.addWidget(label("委托上限", "muted"))
                self.commissions = QSpinBox()
                self.commissions.setRange(1, 8)
                self.commissions.setSuffix(" 次")
                self.commissions.setAccessibleName("舰团委托次数上限")
                line.addWidget(self.commissions)
                line.addStretch()
                group.addWidget(self.commission_row)
            content.addWidget(box)
        content.addStretch()
        scroll.setWidget(groups)
        layout.addWidget(scroll, 1)

        tools = QHBoxLayout()
        self.defaults = button("恢复默认", "quiet")
        self.defaults.clicked.connect(self.apply_defaults)
        self.clear = button("清空", "quiet")
        self.clear.clicked.connect(lambda: self.set_selection(()))
        tools.addWidget(self.defaults)
        tools.addWidget(self.clear)
        tools.addStretch()
        layout.addLayout(tools)
        self.resume_button = button("运行剩余任务", "quiet")
        self.resume_button.clicked.connect(self.resume_run)
        layout.addWidget(self.resume_button)
        return picker

    def dashboard(self, save_history):
        dash = QWidget()
        layout = QVBoxLayout(dash)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(11)
        current, header = panel("current")
        top = QHBoxLayout()
        top.addWidget(label("当前步骤", "progressLabel"))
        top.addStretch()
        self.status = label("待命", "status")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top.addWidget(self.status)
        header.addLayout(top)
        self.stage = label("尚未开始", "currentTitle")
        self.stage.setWordWrap(True)
        header.addWidget(self.stage)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setAccessibleName("本轮任务进度")
        progress_row = QHBoxLayout()
        progress_row.setSpacing(12)
        progress_row.addWidget(self.progress, 1)
        self.progress_text = label("等待开始", "muted")
        progress_row.addWidget(self.progress_text)
        header.addLayout(progress_row)
        self.history_text = label("", "muted")
        self.history_text.hide()
        header.addWidget(self.history_text)
        layout.addWidget(current)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(10)
        preview, left = panel("panel")
        head = QHBoxLayout()
        head.addWidget(label("游戏画面", "section"))
        head.addStretch()
        self.screenshot_kind = label("暂无截图", "muted")
        head.addWidget(self.screenshot_kind)
        left.addLayout(head)
        self.screenshot = Screenshot()
        left.addWidget(self.screenshot, 1)
        self.capture_note = label("单步暂停时会标出下一次点击的位置。", "muted")
        self.capture_note.setWordWrap(True)
        left.addWidget(self.capture_note)
        split.addWidget(preview)

        activity, right = panel("panel")
        log_header = QHBoxLayout()
        log_header.addWidget(label("运行日志", "section"))
        log_header.addStretch()
        self.save_history_check = QCheckBox("保存日志")
        self.save_history_check.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_history_check.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.save_history_check.setChecked(save_history)
        self.save_history_check.setToolTip("保存本轮日志、识别截图和步骤记录。请在运行前选择。")
        self.save_history_check.clicked.connect(self.toggle_save_history)
        log_header.addWidget(self.save_history_check)
        right.addLayout(log_header)
        self.logs = QPlainTextEdit()
        self.logs.setObjectName("log")
        self.logs.setReadOnly(True)
        self.logs.setPlaceholderText("本轮操作和识别结果将显示在这里。")
        self.logs.document().setMaximumBlockCount(600)
        self.logs.setMinimumWidth(156)
        right.addWidget(self.logs, 1)
        split.addWidget(activity)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setSizes([488, 300])
        layout.addWidget(split, 1)
        return dash

    def toolbar(self):
        bar, layout = panel("bar", 12)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.preview_button = button("预演")
        self.preview_button.clicked.connect(lambda: self.start("preview"))
        self.debug_button = button("单步调试", "primary")
        self.debug_button.clicked.connect(lambda: self.start("debug"))
        self.run_button = button("自动运行")
        self.run_button.setToolTip("自动确认本轮已勾选的资源操作")
        self.run_button.clicked.connect(lambda: self.start("run"))
        self.stop_button = button("停止", "danger")
        self.stop_button.clicked.connect(self.stop)
        self.records = button("运行记录", "quiet")
        self.records.clicked.connect(self.open_records)
        self.replay_button = button("回放记录", "quiet")
        self.replay_button.clicked.connect(self.open_replay)
        for entry in (self.preview_button, self.debug_button, self.run_button, self.stop_button):
            row.addWidget(entry)
        row.addStretch()
        note = label("单步 F7 指向  ·  F8 确认  ·  F9 跳过  ·  Esc 中止", "muted")
        row.addWidget(note)
        row.addWidget(self.replay_button)
        row.addWidget(self.records)
        layout.addLayout(row)
        return bar

    def selected(self):
        return [step.key for step in STEPS if self.checks[step.key].isChecked()]

    def set_selection(self, keys):
        for key, check in self.checks.items():
            check.blockSignals(True)
            check.setChecked(key in keys)
            check.blockSignals(False)
        self.refresh_selection()

    def apply_defaults(self):
        self.set_selection(DEFAULT_STEPS)
        self.commissions.setValue(1)

    def refresh_presets(self):
        self.preset_box.clear()
        self.preset_box.addItem("载入预设")
        self.preset_box.addItems([*BUILT_IN_PRESETS, *self.saved_presets])

    def use_preset(self, index):
        if index == 0 or self.worker is not None:
            return
        name = self.preset_box.itemText(index)
        preset = (BUILT_IN_PRESETS | self.saved_presets).get(name)
        if preset:
            self.set_selection(preset.steps)
            self.commissions.setValue(preset.commissions)
        self.preset_box.setCurrentIndex(0)

    def save_preset(self):
        keys = self.selected()
        if self.worker is not None or not keys:
            return
        name, accepted = QInputDialog.getText(self, "保存任务预设", "预设名称")
        name = name.strip()
        if not accepted or not name:
            return
        if name in BUILT_IN_PRESETS or len(name) > 40:
            QMessageBox.information(self, "无法保存预设", "请使用 1–40 个字符的自定义名称。")
            return
        try:
            presets = load_presets(self.presets_file)
            if name in presets and QMessageBox.question(self, "更新预设", f"用当前勾选更新「{name}」？") != QMessageBox.StandardButton.Yes:
                return
            presets[name] = TaskSelection(tuple(keys), self.commissions.value())
            save_presets(self.presets_file, presets)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "预设保存失败", str(error))
            return
        self.saved_presets = presets
        self.refresh_presets()
        self.append_log(f"已保存任务预设 · {name}")

    def refresh_run_result(self):
        result = self.run_result
        self.history_text.setVisible(result.selection is not None)
        completed = result.with_result("已完成", "已跳过")
        pending = result.with_result("待核对") if result.terminal else ()
        remaining = result.remaining
        self.history_text.setText(f"已处理 {len(completed)} 项 · 待核对 {len(pending)} 项 · 可续跑 {len(remaining)} 项")
        groups = (("已完成", result.with_result("已完成")), ("已跳过", result.with_result("已跳过")),
                  ("待核对", pending), ("可续跑", remaining))
        self.history_text.setToolTip("\n".join(f"{title} · " + "、".join(STEP_BY_KEY[key].label for key in keys)
                                               for title, keys in groups if keys))

    def resume_run(self):
        if self.worker is not None:
            return
        if not self.run_result.remaining:
            self.refresh_run_result()
            self.refresh_selection()
            return
        self.set_selection(self.run_result.remaining)
        self.commissions.setValue(self.run_result.selection.commissions)
        self.start(self.run_result.mode, resume=True)

    def refresh_selection(self):
        keys = self.selected()
        busy = self.worker is not None
        self.count.setText(f"已选 {len(keys)} 项")
        for check in self.checks.values():
            check.setEnabled(not busy)
        self.commission_row.setVisible("commissions" in keys)
        self.commissions.setEnabled(not busy and "commissions" in keys)
        self.defaults.setEnabled(not busy)
        self.clear.setEnabled(not busy and bool(keys))
        self.preset_box.setEnabled(not busy)
        self.save_preset_button.setEnabled(not busy and bool(keys))
        self.resume_button.setEnabled(not busy and bool(self.run_result.remaining))
        for control in (self.preview_button, self.debug_button, self.run_button):
            control.setEnabled(not busy and bool(keys))
        self.stop_button.setEnabled(busy and not self.worker.stopping)
        self.save_history_check.setEnabled(not busy)
        self.records.setEnabled(not busy)
        self.replay_button.setEnabled(not busy)
        self.game_path_button.setEnabled(not busy)
        self.admin_button.setEnabled(not busy)

    def refresh_game_path(self):
        self.game_location.setToolTip("")
        try:
            path = load_game_path(self.settings_file)
        except (OSError, ValueError) as error:
            self.game_location.setText("游戏路径需要检查")
            self.game_location.setToolTip(str(error))
            return
        if path is None:
            self.game_location.setText("运行时自动识别当前游戏页面。")
        else:
            self.game_location.setText(f"已设置游戏路径 · {path.name}")
            self.game_location.setToolTip(str(path))

    def theme_button_text(self):
        return "浅色主题" if self.theme == "dark" else "深色主题"

    def toggle_theme(self):
        self.theme = "light" if self.theme == "dark" else "dark"
        self.overlay.set_colors(apply_theme(QApplication.instance(), self.theme))
        self.theme_button.setText(self.theme_button_text())
        try:
            save_setting(self.settings_file, "theme", self.theme)
        except (OSError, ValueError) as error:
            self.append_log(f"主题已切换，保存主题失败。{error}")

    def toggle_game_log(self, enabled):
        self.overlay_blocked = False
        try:
            save_setting(self.settings_file, "show_game_log", enabled)
        except (OSError, ValueError) as error:
            self.append_log(f"无法保存游戏内日志设置。{error}")
        self.sync_overlay()

    def toggle_save_history(self, enabled):
        try:
            save_setting(self.settings_file, "save_history", enabled)
        except (OSError, ValueError) as error:
            self.append_log(f"无法保存日志开关设置。{error}")

    def open_game_path(self):
        if self.worker is not None:
            return
        dialog = GamePathDialog(self.settings_file, self)
        dialog.exec()
        self.refresh_game_path()
        if dialog.saved_path is not None:
            self.append_log(f"已保存游戏路径 · {dialog.saved_path}")
        dialog.deleteLater()

    def reopen_as_admin(self):
        if self.worker is not None:
            return
        keys = self.selected()
        arguments = ["--gui", "--no-autostart", "--output", str(self.output), "--game-settings", str(self.settings_file)]
        arguments.append("--save-history" if self.save_history_check.isChecked() else "--no-history")
        if keys:
            arguments.extend(("--steps", *keys))
        if "commissions" in keys:
            arguments.extend(("--commissions", str(self.commissions.value())))
        try:
            reopen_gui_as_admin(int(self.winId()), ENTRY_SCRIPT, arguments)
        except RuntimeError as error:
            self.append_log(str(error))
            return
        self.close()

    def set_status(self, text, tone="idle"):
        self.status.setText(text)
        self.status.setProperty("tone", tone)
        refresh_style(self.status)

    def append_log(self, text):
        self.logs.appendPlainText(text)
        if self.run_log is not None:
            try:
                timestamp = datetime.now().astimezone().isoformat(timespec="milliseconds")
                self.run_log.write(f"{timestamp} {text}\n")
            except OSError as error:
                self.logs.appendPlainText(f"写入运行日志失败。{error}")
                self.close_run_log()

    def close_run_log(self):
        stream, self.run_log = self.run_log, None
        if stream is not None:
            try:
                stream.close()
            except OSError as error:
                self.logs.appendPlainText(f"关闭运行日志失败。{error}")

    def start(self, mode, *, resume=False, replay=None, auto_start=False):
        keys = self.selected()
        if self.worker is not None or (not keys and mode != "replay"):
            return
        self.mode = mode
        self.overlay_blocked = False
        self.overlay.reset()
        self.total_steps = 1 if mode in ("preview", "replay") else len(keys)
        self.trace = None
        self.logs.clear()
        self.admin_button.hide()
        self.screenshot.placeholder("正在等待游戏截图…")
        self.screenshot_kind.setText("暂无截图")
        self.capture_note.setText("切到游戏后会收集当前画面。")
        self.progress.setRange(0, self.total_steps)
        self.progress.setValue(0)
        self.progress_text.setText(f"0 / {self.total_steps}")
        self.stage.setText("正在加载识别模板")
        self.set_status("准备中", "active")
        record_dir = None
        try:
            if self.save_history_check.isChecked() and mode != "replay":
                kind = {"preview": "预演", "debug": "调试", "run": "运行"}[mode]
                record_dir = create_record_directory(self.output, kind).resolve()
                self.run_log = (record_dir / "运行日志.txt").open("w", encoding="utf-8", buffering=1)
                self.trace = TraceReader(record_dir)
                self.append_log(f"运行记录已创建 · {record_dir.name}")
            self.worker = Worker(mode, keys, self.commissions.value(), output=self.output, monitor=True,
                                 game_settings=self.settings_file, resume=resume, replay=replay,
                                 no_history=record_dir is None, record_dir=record_dir, attach_only=auto_start)
        except OSError as error:
            self.set_status("启动失败", "error")
            self.stage.setText("未能启动运行程序")
            self.append_log(str(error))
            self.close_run_log()
            return
        if mode == "preview":
            self.append_log("看到倒计时后，请切到崩坏3窗口。")
        elif mode == "replay":
            self.history_text.hide()
            self.screenshot.placeholder("正在读取回放截图…")
            self.capture_note.setText("回放仅使用历史截图。")
            self.stage.setText("正在读取运行记录")
            self.set_status("回放中", "active")
        else:
            self.run_result = RunProgress()
            self.refresh_run_result()
            allow_foreground(self.worker.process.pid)
            if resume:
                self.append_log("只运行剩余任务 · " + "、".join(STEP_BY_KEY[key].label for key in keys))
            elif auto_start:
                self.append_log("正在识别已打开的崩坏3和当前页面。")
            else:
                self.append_log("正在连接崩坏3。游戏未打开时会尝试启动 BH3.exe。")
        self.refresh_selection()

    def stop(self):
        if self.worker is None or self.worker.stopping:
            return
        try:
            self.worker.stop()
        except OSError as error:
            self.append_log(f"停止请求失败：{error}")
            return
        self.set_status("正在停止", "active")
        self.refresh_selection()

    def open_records(self):
        try:
            if not self.output.is_dir():
                self.append_log("暂无已保存的运行记录。")
            elif not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.output.resolve()))):
                self.append_log(f"运行记录位于 {self.output}")
        except OSError as error:
            self.append_log(str(error))

    def open_replay(self):
        if self.worker is not None:
            return
        start = self.output if self.output.is_dir() else self.output.parent
        directory = QFileDialog.getExistingDirectory(self, "选择包含步骤日志的运行目录", str(start))
        if directory:
            self.start("replay", replay=Path(directory))

    def accept_line(self, text):
        if text.startswith("回放图：") and self.mode == "replay":
            if self.screenshot.load(Path(text.split("：", 1)[1])):
                self.screenshot_kind.setText("回放截图")
                self.capture_note.setText("显示最近匹配的原始截图。")
            return
        if text.startswith(("调试记录：", "运行记录：")):
            kind, path = text.split("：", 1)
            self.trace = TraceReader(Path(path))
            self.append_log(f"{kind}已创建 · {self.trace.directory.name}")
            return
        self.append_log(text)
        if text.startswith("Windows 输入权限不足"):
            self.admin_button.show()
            self.stage.setText("崩坏3与工具的输入权限不一致")
        if self.mode == "replay" and text.startswith(("等待 · ", "模拟点击 · ")):
            self.stage.setText(text.split(" · ", 1)[1])
        elif text.startswith("预演图："):
            if self.screenshot.load(Path(text.split("：", 1)[1])):
                self.screenshot_kind.setText("预演截图")
                self.capture_note.setText("十字标出了识别到的点击目标。")
        elif text.startswith("执行 "):
            current = text.removeprefix("执行 ")
            self.stage.setText(current)
            if not self.worker.stopping:
                self.set_status("运行中", "active")
        elif "秒内切到崩坏3窗口" in text and not self.worker.stopping:
            self.stage.setText("请切到崩坏3窗口")
            self.set_status("等待游戏", "active")
        elif text.startswith("正在识别当前游戏页面") and not self.worker.stopping:
            self.stage.setText("正在识别当前游戏页面")
            self.set_status("识别页面", "active")
        elif text.startswith(("正在启动 BH3.exe", "正在查找 BH3.exe", "等待崩坏3游戏窗口", "等待进入舰桥。",
                              "检测到崩坏3已运行", "已检测到游戏窗口", "已连接崩坏3窗口",
                              "游戏已打开，请完成当前提示")) and not self.worker.stopping:
            self.stage.setText(text.split(" · ", 1)[0].rstrip("。"))
            self.set_status("等待游戏", "active")

    def update_screenshot(self, entries):
        if self.trace is not None:
            try:
                entries.extend(self.trace.entries())
            except OSError as error:
                self.append_log(f"读取截图记录失败：{error}")
                self.trace = None
        if not entries:
            return
        self.overlay.consume(entries)
        self.run_result.consume(entries)
        self.refresh_run_result()
        self.progress.setValue(len(self.run_result.with_result("已完成", "已跳过")))
        self.progress_text.setText(f"{self.progress.value()} / {self.total_steps} 已处理")
        latest = next((entry for entry in reversed(entries) if entry.get("截图") or entry.get("截图数据")), None)
        if latest:
            if payload := latest.get("截图数据"):
                target = latest.get("点击坐标")
                loaded = self.screenshot.load_data(b64decode(payload))
            else:
                target = latest.get("目标图")
                path = self.trace.directory / (target or latest["截图"])
                loaded = self.screenshot.load(path)
            if loaded:
                event, stage = latest["事件"], latest["步骤"]
                if event == "预演":
                    self.screenshot_kind.setText("预演截图")
                else:
                    self.screenshot_kind.setText("点击目标" if target else "游戏截图")
                self.capture_note.setText(f"{event} · {stage}")
        status = next((entry for entry in reversed(entries) if entry.get("截图") or entry.get("截图数据") or
                       entry.get("事件") in {"运行暂停", "恢复运行"}), None)
        if status and self.mode != "preview" and not self.worker.stopping:
            event, stage = status["事件"], status["步骤"]
            if event == "运行暂停":
                self.stage.setText(f"{stage} · 请切回崩坏3窗口")
                self.set_status("已暂停", "active")
            else:
                self.stage.setText(stage)
                confirming = event in {"等待单步", "等待资源确认"} or status.get("等待确认")
                self.set_status("等待确认" if confirming else "运行中", "active")

    def sync_overlay(self):
        if not self.overlay_check.isChecked() or self.mode not in {"run", "debug"}:
            self.overlay.hide()
            return
        if self.overlay_blocked:
            return
        try:
            self.overlay.sync()
        except RuntimeError as error:
            self.overlay_blocked = True
            self.overlay.hide()
            self.append_log(f"本轮无法显示游戏内日志。{error}")

    def poll(self):
        if self.worker is None:
            return
        entries = []
        for _ in range(120):
            try:
                event, value = self.worker.messages.get_nowait()
            except Empty:
                break
            if event == "line":
                self.accept_line(value)
            elif event == "trace":
                entries.append(value)
            else:
                self.update_screenshot(entries)
                self.finish(value)
                return
        self.update_screenshot(entries)

    def finish(self, exit_code):
        self.overlay.finish()
        stopped = self.worker.stopping
        self.worker.cleanup()
        self.worker = None
        if self.mode == "replay":
            outcome = {0: "回放完成", 2: "回放流程有变化", 3: "回放样本不足"}.get(exit_code, "回放中止")
            if stopped:
                outcome = "已停止回放"
            self.set_status(outcome, "done" if exit_code == 0 else "idle")
            self.stage.setText(outcome)
            self.progress.setValue(int(exit_code == 0))
            self.progress_text.setText(outcome)
            self.refresh_run_result()
        elif exit_code == 0:
            self.set_status("已完成", "done")
            self.stage.setText("预演完成" if self.mode == "preview" else "已返回舰桥")
            self.progress.setValue(self.total_steps)
            self.progress_text.setText(f"{self.total_steps} / {self.total_steps} 已处理")
        elif stopped:
            self.set_status("已停止")
        else:
            self.set_status("运行中止", "error")
            if self.screenshot.original.isNull():
                self.capture_note.setText("请查看右侧日志中的中止原因。")
        if self.mode in ("run", "debug") and self.run_result.terminal and self.history_text.toolTip():
            self.append_log(self.history_text.toolTip())
        if self.run_log is not None:
            self.append_log(f"本轮结束 · 退出码 {exit_code}")
            self.close_run_log()
        self.refresh_selection()
        if self.closing or exit_code == STARTUP_UNAVAILABLE_EXIT:
            self.close()

    def closeEvent(self, event: QCloseEvent):
        if self.worker is None:
            self.overlay.close()
            event.accept()
        else:
            self.closing = True
            self.stop()
            event.ignore()


def application():
    app = QApplication(sys.argv[:1])
    app.setWindowIcon(QIcon(str(APP_ICON)))
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    return app


def launch(*, steps=None, commissions=0, output=None, settings_file=None, no_history=None, auto_start=True):
    app = application()
    window = DailyWindow(output=output, settings_file=settings_file, no_history=no_history)
    if steps is not None:
        window.set_selection(steps)
    if commissions:
        window.commissions.setValue(commissions)
    window.show()
    if auto_start:
        QTimer.singleShot(0, window, lambda: window.start("run", auto_start=True))
    return app.exec()
