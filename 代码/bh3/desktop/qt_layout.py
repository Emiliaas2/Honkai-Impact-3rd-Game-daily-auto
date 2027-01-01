"""Qt 主窗口布局和可复用控件。"""

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from bh3.automation.steps import STEP_BY_KEY

GROUPS = (
    ("登录福利", ("sign", "month")),
    ("舰团", ("commissions", "fleet_pool", "fleet_contribution")),
    ("家园", ("home_gold", "expedition_rewards", "expedition_dispatch", "work_rewards", "work_dispatch")),
    ("出击", ("arena_sweep", "material_sweep")),
    ("日常", ("early_tasks", "shop_reward", "daily_rewards")),
)


def label(text, name=""):
    entry = QLabel(text)
    entry.setTextFormat(Qt.TextFormat.PlainText)
    if name:
        entry.setObjectName(name)
    return entry


def button(text, role="secondary"):
    entry = QPushButton(text)
    entry.setAutoDefault(False)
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


class DailyLayout(QMainWindow):
    def build(self, *, show_game_log, save_history):
        root = QWidget()
        root.setObjectName("app")
        self.setCentralWidget(root)
        page = QVBoxLayout(root)
        page.setContentsMargins(20, 16, 20, 16)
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
        self.update_button = button("检查更新", "quiet")
        header.addWidget(self.update_button, alignment=Qt.AlignmentFlag.AlignVCenter)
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
        picker, layout = panel("panel", 14)
        picker.setMinimumWidth(285)
        title = QHBoxLayout()
        title.addWidget(label("任务清单", "section"))
        title.addStretch()
        title.addWidget(label("编号为计划顺序", "muted"))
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
        self.order = {}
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
                number = label("", "order")
                number.setFixedWidth(21)
                number.setAlignment(Qt.AlignmentFlag.AlignCenter)
                self.order[key] = number
                line.addWidget(number)
                check = QCheckBox(step.label)
                check.setCursor(Qt.CursorShape.PointingHandCursor)
                check.toggled.connect(self.refresh_selection)
                self.checks[key] = check
                line.addWidget(check, 1)
                if step.spends:
                    line.addWidget(label("消耗资源", "cost"))
                if step.frequency:
                    line.addWidget(label(step.frequency, "muted"))
                group.addLayout(line)
                if key == "commissions":
                    self.commission_row = QWidget()
                    line = QHBoxLayout(self.commission_row)
                    line.setContentsMargins(24, 2, 0, 3)
                    line.addWidget(label("委托上限", "muted"))
                    self.commissions = QSpinBox()
                    self.commissions.setButtonSymbols(QSpinBox.ButtonSymbols.PlusMinus)
                    self.commissions.setRange(1, 8)
                    self.commissions.valueChanged.connect(self.refresh_plan)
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
        self.resume_note = label("", "resumeNote")
        self.resume_note.setWordWrap(True)
        self.resume_note.hide()
        layout.addWidget(self.resume_note)
        self.resume_button = button("运行剩余任务", "quiet")
        self.resume_button.clicked.connect(self.resume_run)
        layout.addWidget(self.resume_button)
        return picker

    def dashboard(self, save_history):
        dash = QWidget()
        layout = QVBoxLayout(dash)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(11)
        current, header = panel("current", 14)
        header.setSpacing(6)
        top = QHBoxLayout()
        self.context = label("当前步骤", "progressLabel")
        top.addWidget(self.context, 1)
        top.addStretch()
        self.status = label("待命", "status")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top.addWidget(self.status)
        header.addLayout(top)
        self.stage = label("选择任务后开始", "currentTitle")
        self.stage.setWordWrap(True)
        self.stage.setMaximumHeight(66)
        self.stage.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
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
        self.history_text.setWordWrap(True)
        self.history_text.hide()
        header.addWidget(self.history_text)
        self.result_detail = QPlainTextEdit()
        self.result_detail.setObjectName("resultDetail")
        self.result_detail.setReadOnly(True)
        self.result_detail.setAccessibleName("需要核对的结果和处理建议")
        self.result_detail.setFixedHeight(58)
        self.result_detail.hide()
        header.addWidget(self.result_detail)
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
        self.capture_note.setMaximumHeight(42)
        self.capture_note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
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
        self.logs.setAccessibleName("运行日志")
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
        summary = QVBoxLayout()
        summary.setSpacing(2)
        self.plan_summary = label("", "planSummary")
        self.plan_note = label("", "planNote")
        summary.addWidget(self.plan_summary)
        summary.addWidget(self.plan_note)
        row.addLayout(summary, 1)
        self.preview_button = button("预演")
        self.preview_button.clicked.connect(lambda: self.start("preview"))
        self.debug_button = button("单步调试", "primary")
        self.debug_button.clicked.connect(lambda: self.start("debug"))
        self.run_button = button("自动运行")
        self.run_button.setToolTip("自动确认本轮已勾选的资源操作")
        self.run_button.clicked.connect(lambda: self.start("run"))
        self.stop_button = button("停止", "danger")
        self.stop_button.setMinimumWidth(86)
        self.stop_button.clicked.connect(self.stop)
        self.history_menu = button("记录", "quiet")
        menu = QMenu(self.history_menu)
        self.replay_button = menu.addAction("回放记录…", self.open_replay)
        self.records = menu.addAction("运行记录", self.open_records)
        menu.addSeparator()
        self.cleanup_button = menu.addAction("清理记录…", self.cleanup_records)
        self.history_menu.setMenu(menu)
        self.setTabOrder(self.history_menu, self.stop_button)
        for entry in (self.preview_button, self.debug_button, self.run_button, self.history_menu, self.stop_button):
            row.addWidget(entry)
        layout.addLayout(row)
        return bar
