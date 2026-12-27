"""在 Qt 界面后台查找并保存 BH3.exe 路径。"""

from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event, Thread

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QPushButton, QVBoxLayout,
)

from bh3.storage.game_settings import read_settings, save_game_path, validate_game_path
from bh3.windows.find_game import find_game


class GamePathDialog(QDialog):
    def __init__(self, settings_file, parent=None):
        super().__init__(parent)
        self.settings_file = settings_file
        self.saved_path = None
        self.results = SimpleQueue()
        self.cancel = None
        self.setObjectName("gamePathDialog")
        self.setWindowTitle("游戏路径")
        self.setMinimumWidth(560)
        self.resize(650, 270)
        self.build()
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self.poll)
        self.refresh_buttons()
        self.restore()

    def build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)
        title = QLabel("设置游戏路径")
        title.setObjectName("currentTitle")
        layout.addWidget(title)
        description = QLabel("自动查找本机的 BH3.exe，或手动选择游戏程序。")
        description.setObjectName("muted")
        description.setWordWrap(True)
        layout.addWidget(description)

        row = QHBoxLayout()
        self.path = QLineEdit()
        self.path.setObjectName("gameExePath")
        self.path.setAccessibleName("BH3.exe 完整路径")
        self.path.setPlaceholderText("BH3.exe 的完整路径")
        self.path.textChanged.connect(self.refresh_buttons)
        row.addWidget(self.path, 1)
        self.browse_button = QPushButton("浏览…")
        self.browse_button.setAutoDefault(False)
        self.browse_button.clicked.connect(self.browse)
        row.addWidget(self.browse_button)
        layout.addLayout(row)

        self.candidates = QListWidget()
        self.candidates.setObjectName("gameExeResults")
        self.candidates.setAccessibleName("BH3.exe 搜索结果")
        self.candidates.setMaximumHeight(132)
        self.candidates.setHorizontalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.candidates.currentItemChanged.connect(self.choose)
        self.candidates.hide()
        layout.addWidget(self.candidates)

        self.feedback = QLabel()
        self.feedback.setObjectName("pathFeedback")
        self.feedback.setWordWrap(True)
        self.feedback.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.feedback)
        layout.addStretch(1)

        controls = QHBoxLayout()
        self.search_button = QPushButton("自动查找")
        self.search_button.setAutoDefault(False)
        self.search_button.clicked.connect(self.search)
        controls.addWidget(self.search_button)
        controls.addStretch()
        close = QPushButton("关闭")
        close.setProperty("role", "quiet")
        close.setAutoDefault(False)
        close.clicked.connect(self.reject)
        controls.addWidget(close)
        self.save_button = QPushButton("保存路径")
        self.save_button.setProperty("role", "primary")
        self.save_button.clicked.connect(self.save)
        controls.addWidget(self.save_button)
        layout.addLayout(controls)

    def restore(self):
        try:
            existing = read_settings(self.settings_file).get("game_executable", "")
            if not isinstance(existing, str):
                raise ValueError("保存的游戏路径格式无效，请重新选择。")
            if existing:
                self.path.setText(existing)
                validate_game_path(existing)
                self.notice("已保存游戏路径，可以重新查找或更换。", "done")
                return
        except (OSError, ValueError) as error:
            self.notice(str(error), "error")
            return
        QTimer.singleShot(0, self, self.search)

    def notice(self, message, tone="idle"):
        self.feedback.setText(message)
        self.feedback.setProperty("tone", tone)
        self.feedback.style().unpolish(self.feedback)
        self.feedback.style().polish(self.feedback)

    def refresh_buttons(self):
        busy = self.cancel is not None
        self.browse_button.setEnabled(not busy)
        self.path.setReadOnly(busy)
        self.candidates.setEnabled(not busy)
        self.search_button.setText("取消查找" if busy else "自动查找")
        self.save_button.setEnabled(bool(self.path.text().strip()) and not busy)

    def search(self):
        if self.cancel is not None:
            self.cancel.set()
            self.notice("正在取消查找…")
            return
        self.cancel = Event()
        cancellation, results = self.cancel, self.results
        self.candidates.clear()
        self.candidates.hide()
        self.notice("正在查找 BH3.exe…")
        self.refresh_buttons()

        def lookup():
            try:
                results.put((find_game(cancel=cancellation.is_set), None))
            except (OSError, RuntimeError, ValueError) as error:
                results.put((None, str(error)))

        Thread(target=lookup, daemon=True).start()
        self.timer.start()

    def poll(self):
        try:
            result, error = self.results.get_nowait()
        except Empty:
            return
        self.timer.stop()
        cancelled = self.cancel.is_set() if self.cancel is not None else False
        self.cancel = None
        self.refresh_buttons()
        if cancelled or (result is not None and result.cancelled):
            self.notice("查找已取消，可以手动浏览。")
        elif error is not None:
            self.notice(f"查找遇到问题，可以手动浏览。{error}", "error")
        elif not result.matches:
            message = "查找已超时" if result.timed_out else "未找到 BH3.exe"
            self.notice(f"{message}，请点击「浏览」或粘贴完整路径。", "error")
        elif len(result.matches) == 1:
            match = result.matches[0]
            self.path.setText(str(match.path))
            self.notice(f"找到 BH3.exe · {match.source}。确认路径后点击保存。", "done")
        else:
            for match in result.matches:
                item = QListWidgetItem(f"{match.path}  [{match.source}]")
                item.setToolTip(str(match.path))
                item.setData(Qt.ItemDataRole.UserRole, str(match.path))
                self.candidates.addItem(item)
            self.candidates.show()
            self.notice(f"找到 {len(result.matches)} 个候选，请选中要使用的路径。")

    def choose(self, current, _previous):
        if current is not None:
            self.path.setText(current.data(Qt.ItemDataRole.UserRole))

    def browse(self):
        text = self.path.text().strip()
        start = str(Path(text).parent) if text else ""
        selected, _ = QFileDialog.getOpenFileName(self, "选择 BH3.exe", start, "可执行程序 (*.exe)")
        if selected:
            self.path.setText(str(Path(selected)))
            try:
                validate_game_path(selected)
            except (OSError, ValueError) as error:
                self.notice(str(error), "error")
            else:
                self.notice("已选中 BH3.exe，可以保存。", "done")

    def save(self):
        if self.cancel is not None:
            return
        try:
            self.saved_path = save_game_path(self.settings_file, self.path.text())
        except (OSError, ValueError) as error:
            self.notice(str(error), "error")
            return
        self.accept()

    def done(self, result):
        if self.cancel is not None:
            self.cancel.set()
        self.timer.stop()
        super().done(result)
