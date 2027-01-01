"""安装版启动检查和用户确认更新。工作线程不访问 Qt，交接在主线程完成。"""

from queue import Empty, SimpleQueue
from threading import Event, Thread

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QCheckBox, QDialog, QHBoxLayout, QPlainTextEdit, QProgressBar, QVBoxLayout

from bh3.storage.game_settings import save_setting
from bh3.updates.client import current_version, prepare_update
from bh3.updates.github import RELEASES, UpdateCancelled, UpdateError, check_latest

from .qt_layout import button, label, refresh_style


def setup_updates(window, settings):
    try:
        version = current_version()
    except (OSError, UpdateError) as error:
        window.append_log(f"无法读取安装版本，请通过 GitHub 发布页更新。{error}")
        version = None
    if not version:
        window.update_button.setText("发布页")
        window.update_button.setToolTip("打开 GitHub Releases。仅安装版支持自动更新。")
        window.update_button.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(RELEASES)))
        return None
    window.setWindowTitle(f"崩坏3日常清理 · v{version}")
    dialog = UpdateDialog(window, version, settings)
    window.update_button.clicked.connect(dialog.manual_check)
    return dialog


def _request(messages, current, release, cancel):
    def progress(received, size):
        messages.put(("progress", (received, size)))

    try:
        if release is None:
            result = check_latest(current)
        else:
            result = prepare_update(release, progress, cancel.is_set)
    except UpdateCancelled:
        messages.put(("cancelled", None))
    except (UpdateError, OSError, ValueError) as error:
        messages.put(("error", str(error)))
    except Exception as error:
        # 每个后台请求都要发送结束事件，避免异常使窗口一直停在取消状态。
        messages.put(("error", f"更新遇到异常（{type(error).__name__}），请稍后重试。"))
    else:
        messages.put(("finished", result))


class UpdateDialog(QDialog):
    def __init__(self, window, version, settings):
        super().__init__(window)
        self.host = window
        self.current = version
        self.release = None
        self.skip_version = settings.get("skip_version")
        self.startup = settings.get("check_updates") is not False
        self.automatic = False
        self.cancel = None
        self.messages = SimpleQueue()
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self.poll)
        self.setWindowTitle("软件更新")
        self.setMinimumWidth(480)
        self.resize(530, 220)
        self.build()
        if self.startup:
            QTimer.singleShot(1200, self, self.startup_check)

    def build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)
        self.heading = label("", "currentTitle")
        layout.addWidget(self.heading)
        layout.addWidget(label(f"当前版本 v{self.current}  ·  GitHub 正式版", "muted"))
        self.notes = QPlainTextEdit()
        self.notes.setObjectName("log")
        self.notes.setAccessibleName("更新说明")
        self.notes.setReadOnly(True)
        layout.addWidget(self.notes, 1)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        layout.addWidget(self.progress)
        self.status = label("", "pathFeedback")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.auto_check = QCheckBox("启动时自动检查更新")
        self.auto_check.setChecked(self.startup)
        self.auto_check.clicked.connect(self.toggle_check)
        layout.addWidget(self.auto_check)

        row = QHBoxLayout()
        self.skip = button("跳过此版本", "quiet")
        self.skip.clicked.connect(self.skip_release)
        row.addWidget(self.skip)
        row.addStretch()
        self.later = button("关闭")
        self.later.clicked.connect(self.reject)
        row.addWidget(self.later)
        self.action = button("立即更新", "primary")
        self.action.clicked.connect(self.proceed)
        row.addWidget(self.action)
        layout.addLayout(row)

    def save(self, key, value):
        try:
            save_setting(self.host.settings_file, key, value)
            return True
        except (OSError, ValueError) as error:
            self.notice(f"无法保存更新设置。{error}", "error")
            return False

    def toggle_check(self, checked):
        if not self.save("check_updates", checked):
            self.auto_check.setChecked(not checked)

    def skip_release(self):
        if self.release and self.save("skip_version", self.release.version):
            self.skip_version = self.release.version
            self.indicate(False)
            self.reject()

    def indicate(self, available):
        control = self.host.update_button
        control.setText("有新版本" if available else "检查更新")
        control.setProperty("role", "primary" if available else "quiet")
        refresh_style(control)

    def notice(self, message, tone="idle"):
        self.status.setText(message)
        self.status.setProperty("tone", tone)
        refresh_style(self.status)

    def startup_check(self):
        if self.startup and not self.host.closing:
            self.startup = False
            self.automatic = True
            self.begin()

    def manual_check(self):
        if self.host.worker is not None or self.host.closing or self.isVisible():
            return
        self.startup = self.automatic = False
        if not self.timer.isActive():
            self.release = None
            self.begin()
        self.open()

    def begin(self):
        self.skip.hide()
        self.action.hide()
        self.progress.show()
        if self.release is None:
            self.heading.setText("正在检查更新")
            self.notes.hide()
            self.resize(self.width(), 220)
            self.progress.setRange(0, 0)
            self.notice("正在获取 GitHub 最新正式版…")
            self.later.setText("关闭")
        else:
            self.cancel = Event()
            self.heading.setText(f"正在下载 v{self.release.version}")
            self.progress.setRange(0, 100)
            self.progress.setValue(0)
            self.notice("正在连接 GitHub…")
            self.later.setText("取消下载")
        Thread(target=_request, args=(self.messages, self.current, self.release, self.cancel), daemon=True).start()
        self.timer.start()

    def proceed(self):
        if not self.timer.isActive() and self.host.worker is None and not self.host.closing:
            self.begin()

    def poll(self):
        while True:
            try:
                event, result = self.messages.get_nowait()
            except Empty:
                return
            if event != "progress":
                break
            if not self.cancel.is_set():
                received, size = result
                self.progress.setValue(100 * received // size)
                self.notice("正在验证安装包和签名…" if received == size else
                            f"{received / 1024**2:.1f} / {size / 1024**2:.1f} MB  ·  {self.progress.value()}%")
        self.timer.stop()
        self.progress.hide()
        self.later.setEnabled(True)
        self.later.setText("关闭")
        self.action.show()
        if self.cancel is not None:
            cancelled = self.cancel.is_set() or event == "cancelled"
            self.cancel = None
            if event == "finished" and not cancelled and self.host.worker is None and not self.host.closing:
                try:
                    result.launch()
                except (OSError, UpdateError) as error:
                    result.cleanup()
                    result = str(error)
                else:
                    self.accept()
                    self.host.close()
                    return
            elif event == "finished":
                result.cleanup()
                cancelled = True
            if self.host.closing:
                self.reject()
                self.host.close()
                return
            self.heading.setText("下载已取消" if cancelled else "更新失败")
            self.notice("已保留当前版本。" if cancelled else result, "idle" if cancelled else "error")
            self.action.setText("重新下载")
            return

        if event == "error":
            self.heading.setText("检查更新失败")
            self.notice(result, "error")
            self.action.setText("重试")
            return
        self.release = result
        self.indicate(bool(result and result.version != self.skip_version))
        if not result:
            self.heading.setText("已是最新版本")
            self.action.hide()
            self.notice("没有更新的正式版。", "done")
            return
        self.heading.setText(f"发现新版本 v{result.version}")
        self.notes.setPlainText(result.notes or "此版本没有提供更新说明。")
        self.notes.show()
        self.resize(self.width(), 380)
        self.notice(f"{result.size / 1024**2:.1f} MB  ·  验证通过后将退出工具，安装更新并重新启动。")
        self.skip.show()
        self.action.setText("立即更新")
        self.later.setText("稍后")
        if (self.automatic and result.version != self.skip_version and self.host.worker is None
                and self.host.isActiveWindow() and not self.host.closing and not QApplication.activeModalWidget()):
            self.open()

    def reject(self):
        if self.cancel is not None:
            self.cancel.set()
            self.later.setEnabled(False)
            self.notice("正在取消下载并清理文件…")
            return
        super().reject()

    def shutdown(self):
        # 关闭主窗口时先等下载线程清理完毕。仅查询版本的线程不持有窗口或安装文件。
        self.startup = False
        self.reject()
        if self.cancel is not None:
            return False
        self.timer.stop()
        return True
