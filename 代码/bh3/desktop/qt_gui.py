"""Qt 桌面界面，显示运行子进程的实时状态或历史截图。"""

import sys

from PySide6.QtCore import QTimer
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox

from bh3.automation.steps import STEP_BY_KEY, STEPS
from bh3.paths import APP_ICON, DEFAULT_GAME_SETTINGS, DEFAULT_OUTPUT, ENTRY_SCRIPT, FROZEN
from bh3.storage.game_settings import load_game_path, read_settings, save_setting
from bh3.storage.run_history import RunProgress, latest_progress, resume_record
from bh3.storage.task_presets import BUILT_IN_PRESETS, TaskSelection, load_presets, save_presets
from bh3.windows.win_access import reopen_gui_as_admin

from .game_overlay import GameLogOverlay
from .game_path_dialog import GamePathDialog
from .qt_layout import DailyLayout
from .qt_run import RunController
from .qt_theme import apply_theme


class DailyWindow(RunController, DailyLayout):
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

    def selected(self):
        return [step.key for step in STEPS if self.checks[step.key].isChecked()]

    def set_selection(self, keys):
        for key, check in self.checks.items():
            check.blockSignals(True)
            check.setChecked(key in keys)
            check.blockSignals(False)
        self.refresh_selection()

    def apply_defaults(self):
        self.set_selection(STEP_BY_KEY)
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
        pending = result.with_result("待核对") if result.terminal else ()
        failed = result.with_result("失败")
        remaining = result.remaining
        failures = f" · 失败 {len(failed)} 项" if failed else ""
        self.history_text.setText(f"已处理 {result.processed} 项{failures} · 待核对 {len(pending)} 项 · 可续跑 {len(remaining)} 项")
        groups = (("已完成", result.with_result("已完成")), ("已跳过", result.with_result("已跳过")),
                  ("部分完成", result.with_result("部分完成")), ("失败", failed), ("待核对", pending), ("可续跑", remaining))
        self.history_text.setToolTip("\n".join(f"{title} · " + "、".join(STEP_BY_KEY[key].label for key in keys)
                                               for title, keys in groups if keys))

    def resume_run(self):
        if self.worker is not None:
            return
        if self.run_result.source is not None:
            try:
                if self.run_result.source != resume_record(self.output.resolve()):
                    self.run_result = latest_progress(self.output)
                    self.refresh_run_result()
                    self.refresh_selection()
                    self.append_log("续跑记录已变化，请核对最新任务后再运行。")
                    return
            except OSError as error:
                self.append_log(f"无法核对续跑记录。{error}")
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
        self.cleanup_button.setEnabled(not busy)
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
            self.game_location.setText("可从登录页、登录福利页或舰桥开始。")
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
        arguments = ["--gui", "--output", str(self.output), "--game-settings", str(self.settings_file)]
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


def application():
    app = QApplication(sys.argv[:1])
    app.setWindowIcon(QIcon(str(APP_ICON)))
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    return app


def launch(*, steps=None, commissions=0, output=None, settings_file=None, no_history=None):
    app = application()
    window = DailyWindow(output=output, settings_file=settings_file, no_history=no_history)
    if steps is not None:
        window.set_selection(steps)
    if commissions:
        window.commissions.setValue(commissions)
    window.show()
    return app.exec()
