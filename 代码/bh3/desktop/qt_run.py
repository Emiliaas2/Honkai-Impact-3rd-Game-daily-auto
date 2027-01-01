"""Qt 子进程管理、日志、截图和运行进度。"""

from base64 import b64decode
from datetime import datetime, timedelta
from pathlib import Path
from queue import Empty

from PySide6.QtCore import QFile, QUrl
from PySide6.QtGui import QCloseEvent, QDesktopServices
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

from bh3.automation.steps import STEP_BY_KEY
from bh3.runtime.worker import Worker
from bh3.storage.cleanup import cleanup_candidates, recycle_records
from bh3.storage.debug_trace import create_record_directory
from bh3.storage.run_history import RunProgress, TraceReader
from bh3.windows.win32 import allow_foreground

from .qt_layout import refresh_style


class RunController:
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

    def start(self, mode, *, resume=False, replay=None):
        keys = self.selected()
        if self.worker is not None or (not keys and mode != "replay") or self.closing:
            return
        if self.updates is not None and self.updates.isVisible():
            return
        self.mode = mode
        self.waiting = self.resource_prompt = False
        self.context.setText({"run": "自动运行", "debug": "单步调试", "preview": "画面预演", "replay": "历史回放"}[mode])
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
                                 resume_source=self.run_result.token if resume else None,
                                 no_history=record_dir is None, record_dir=record_dir)
        except OSError as error:
            self.set_status("启动失败", "error")
            self.stage.setText("未能启动运行程序")
            self.append_log(str(error))
            self.close_run_log()
            return
        self.timer.start()
        self.resume_note.hide()
        self.result_detail.hide()
        self.history_text.hide()
        if mode == "preview":
            self.append_log("看到倒计时后，请切到崩坏3窗口。")
        elif mode == "replay":
            self.screenshot.placeholder("正在读取回放截图…")
            self.capture_note.setText("回放仅使用历史截图。")
            self.stage.setText("正在读取运行记录")
            self.set_status("回放中", "active")
        else:
            self.run_result = RunProgress()
            self.run_result.source = record_dir
            if record_dir:
                self.run_result.token = record_dir.name
            self.refresh_run_result()
            allow_foreground(self.worker.process.pid)
            if resume:
                self.append_log("只运行剩余任务 · " + "、".join(STEP_BY_KEY[key].label for key in keys))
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

    def cleanup_records(self):
        if self.worker is not None:
            return
        if not QFile.supportsMoveToTrash():
            QMessageBox.warning(self, "清理记录", "系统不支持移入回收站，未清理任何记录。")
            return
        days, ok = QInputDialog.getInt(self, "清理记录", "保留最近多少天的记录？", 30, 1, 3650)
        if not ok:
            return
        cutoff = datetime.now() - timedelta(days=days)
        try:
            records = cleanup_candidates(self.output, cutoff)
            if not records:
                QMessageBox.information(self, "清理记录", "没有符合条件的旧记录。")
                return
            size = sum(record.size for record in records) / 1024**2
            prompt = QMessageBox(self)
            prompt.setWindowTitle("清理记录")
            prompt.setText(f"将 {days} 天前的 {len(records)} 份记录移入回收站？约 {size:.2f} MB。")
            prompt.setInformativeText("保留最近一次运行或调试的记录，以及尚未结束、含失败项或待核对项的记录。可展开详情查看目录。")
            prompt.setDetailedText("\n".join(str(record.path) for record in records))
            confirm = prompt.addButton("移入回收站", QMessageBox.ButtonRole.DestructiveRole)
            cancel = prompt.addButton("取消", QMessageBox.ButtonRole.RejectRole)
            prompt.setDefaultButton(cancel)
            prompt.exec()
            if prompt.clickedButton() != confirm or self.worker is not None:
                return
            moved = recycle_records(self.output, cutoff, records, lambda path: QFile.moveToTrash(str(path))[0])
            self.append_log(f"已将 {moved} 份旧记录移入回收站。")
            if moved != len(records):
                self.append_log(f"有 {len(records) - moved} 份记录已变化或无法移入回收站，已跳过。")
        except OSError as error:
            QMessageBox.warning(self, "清理记录", f"无法访问运行记录。{error}")

    def open_replay(self):
        if self.worker is not None:
            return
        start = self.output if self.output.is_dir() else self.output.parent
        directory = QFileDialog.getExistingDirectory(self, "选择包含步骤日志的运行目录", str(start))
        if directory:
            self.start("replay", replay=Path(directory))

    def accept_line(self, text):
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
            self.context.setText(("单步调试" if self.mode == "debug" else "自动运行") + " · " + current)
            if not self.worker.stopping:
                self.set_status("运行中", "active")
        elif "秒内切到崩坏3窗口" in text and not self.worker.stopping:
            self.stage.setText("请切到崩坏3窗口")
            self.set_status("等待游戏", "active")
        elif text.startswith("正在识别进入游戏入口") and not self.worker.stopping:
            self.stage.setText("正在识别进入游戏入口")
            self.set_status("等待进入游戏", "active")
        elif text.startswith(("正在启动 BH3.exe", "正在查找 BH3.exe", "等待崩坏3游戏窗口", "等待进入舰桥。",
                              "检测到崩坏3已运行", "已检测到游戏窗口", "已连接崩坏3窗口",
                              "游戏已打开，请完成当前提示")) and not self.worker.stopping:
            self.stage.setText(text.split(" · ", 1)[0].rstrip("。"))
            self.set_status("等待游戏", "active")

    def update_screenshot(self, entries):
        actual = self.mode in ("run", "debug")
        if self.trace is not None:
            try:
                entries.extend(self.trace.entries())
                if actual and self.trace.damaged:
                    self.run_result.damaged = True
            except OSError as error:
                self.append_log(f"读取截图记录失败：{error}")
                if actual:
                    self.run_result.damaged = True
                self.trace = None
        if not entries:
            return
        valid = []
        for entry in entries:
            if (isinstance(entry, dict) and isinstance(entry.get("事件"), str)
                    and all(isinstance(entry.get(key, ""), str) for key in ("步骤", "原因", "截图", "目标图", "截图数据"))):
                valid.append(entry)
            else:
                if actual:
                    self.run_result.damaged = True
                self.append_log("忽略格式无效的运行事件，请核对记录。")
        self.overlay.consume(valid)
        if actual:
            self.run_result.consume(valid)
            self.refresh_run_result()
            self.progress.setValue(self.run_result.processed)
            self.progress_text.setText(f"{self.progress.value()} / {self.total_steps} 已处理")
            if not self.worker.stopping:
                self.update_stage(valid)
        latest = next((entry for entry in reversed(valid) if entry.get("截图") or entry.get("截图数据")), None)
        if latest:
            self.display_capture(latest)

    def display_capture(self, latest):
        if payload := latest.get("截图数据"):
            target = latest.get("点击坐标")
            try:
                loaded = self.screenshot.load_data(b64decode(payload, validate=True))
            except ValueError:
                loaded = False
        else:
            target = latest.get("目标图")
            name = target or latest["截图"]
            loaded = (self.trace is not None and Path(name).name == name
                      and self.screenshot.load(self.trace.directory / name))
        if loaded:
            event, stage = latest["事件"], latest.get("步骤", "")
            if event == "预演":
                self.screenshot_kind.setText("预演截图")
            else:
                self.screenshot_kind.setText("点击目标" if target else "游戏截图")
            self.capture_note.setText(f"{event} · {stage}")
        else:
            self.capture_note.setText("最新截图不可用，请以游戏画面为准。")

    def update_stage(self, entries):
        # 依次处理同批事件，指向目标及失焦恢复后仍需记住原确认类型。
        for entry in entries:
            event, stage = entry["事件"], entry.get("步骤", "")
            if event == "运行暂停":
                self.waiting = False
                self.stage.setText(f"{stage} · 请切回崩坏3窗口")
                self.set_status("已暂停", "active")
                continue
            if event in ("等待单步", "等待资源确认"):
                self.waiting = True
                self.resource_prompt = event == "等待资源确认"
            elif event in ("指向目标", "指向失败"):
                self.waiting = True
            elif event == "恢复运行":
                self.waiting = bool(entry.get("等待确认"))
                if not self.waiting:
                    self.resource_prompt = False
            elif event in ("等待界面", "准备确认资源", "准备免费领取", "取消资源操作", "已点击", "执行项目", "任务结果",
                           "界面匹配", "结果取样"):
                self.waiting = self.resource_prompt = False
            else:
                continue
            if stage:
                self.stage.setText(stage)
            self.set_status("等待确认" if self.waiting else "运行中", "active")
        self.refresh_plan()

    def sync_overlay(self):
        # 同一次定时器回调中，poll 可能已完成停止并关闭窗口。
        if self.closing and self.worker is None:
            return
        # 任务结束后保留浮层的短暂展示时间，随后停止轮询。
        if self.worker is None and not self.overlay.active:
            self.timer.stop()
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
        replay_images = []
        exit_code = None
        for _ in range(120):
            try:
                event, value = self.worker.messages.get_nowait()
            except Empty:
                break
            if event == "line":
                if self.mode == "replay" and value.startswith("回放图："):
                    replay_images.append(value.removeprefix("回放图："))
                else:
                    self.accept_line(value)
            elif event == "trace":
                entries.append(value)
            else:
                exit_code = value
                break
        # 同一次刷新只会显示最后一张图。若文件已失效，向前找最近可用的截图。
        for path in reversed(replay_images):
            if self.screenshot.load(Path(path)):
                self.screenshot_kind.setText("回放截图")
                self.capture_note.setText("显示最近匹配的原始截图。")
                break
        try:
            self.update_screenshot(entries)
        finally:
            if exit_code is not None:
                self.finish(exit_code)

    def finish(self, exit_code):
        self.overlay.finish()
        stopped = self.worker.stopping
        try:
            self.worker.cleanup()
        except OSError as error:
            self.append_log(f"清理停止信号临时目录失败。{error}")
        self.worker = None
        if self.screenshot.original.isNull():
            self.screenshot.placeholder("未找到可回放的截图" if self.mode == "replay" else "本轮未取得截图")
            self.capture_note.setText("请查看运行日志了解详情。")
        if self.mode in ("run", "debug") and not self.run_result.token:
            self.run_result.awaiting_window = True
        if self.mode == "replay":
            outcome = {0: "回放完成", 2: "回放流程有变化", 3: "回放样本不足"}.get(exit_code, "回放中止")
            if stopped:
                outcome = "已停止回放"
            self.set_status(outcome, "done" if exit_code == 0 else "idle")
            self.stage.setText(outcome)
            self.progress.setValue(int(exit_code == 0))
            self.progress_text.setText(outcome)
        elif stopped:
            self.set_status("已停止")
            self.stage.setText("用户停止运行")
        elif exit_code == 0 and self.mode == "preview":
            self.set_status("已完成", "done")
            self.stage.setText("预演完成")
            self.progress.setValue(self.total_steps)
            self.progress_text.setText(f"{self.total_steps} / {self.total_steps} 已处理")
        elif exit_code == 0:
            status, tone = self.run_result.finish_status(self.total_steps)
            self.set_status(status, tone)
            stage = "已返回舰桥" if self.run_result.returned_to_bridge else "本轮结束"
            self.stage.setText(f"{stage} · {status}" if tone != "done" else stage)
            self.overlay.task = f"本轮 · {status}"
            self.overlay.tone = "success_text" if tone == "done" else "warning_text"
            # 后续任务仍可成功，结束时让浮层显示需要处理的项目。
            if not self.run_result.damaged:
                for outcome in ("失败", "待核对", "部分完成"):
                    if keys := self.run_result.with_result(outcome):
                        key = keys[0]
                        self.overlay.action = f"{outcome} · {STEP_BY_KEY[key].label}"
                        self.overlay.phase = self.run_result.reasons.get(key) or "请在主窗口核对任务结果。"
                        break
            self.overlay.update()
        else:
            if self.mode in ("run", "debug") and self.run_result.damaged:
                self.set_status("记录损坏", "error")
                self.stage.setText("请核对游戏中的实际结果")
            elif self.mode in ("run", "debug") and (failed := self.run_result.with_result("失败")):
                self.set_status(*self.run_result.finish_status(self.total_steps))
                self.stage.setText("、".join(STEP_BY_KEY[key].label for key in failed) + "失败")
            elif self.mode in ("run", "debug") and (pending := self.run_result.with_result("待核对")):
                self.set_status("有待核对", "error")
                self.stage.setText(f"{STEP_BY_KEY[pending[0]].label}需核对")
            else:
                self.set_status("运行中止", "error")
                if self.admin_button.isHidden():
                    self.stage.setText("本轮已中止，请检查运行日志")
        self.refresh_run_result()
        if self.mode in ("run", "debug") and self.run_result.terminal and self.history_text.toolTip():
            self.append_log(self.history_text.toolTip())
        if self.run_log is not None:
            self.append_log(f"本轮结束 · 退出码 {exit_code}")
            self.close_run_log()
        self.refresh_selection()
        if self.closing:
            self.close()

    def closeEvent(self, event: QCloseEvent):
        if self.updates is not None and not self.updates.shutdown():
            self.closing = True
            event.ignore()
            return
        if self.worker is None:
            self.timer.stop()
            self.overlay.close()
            event.accept()
        else:
            self.closing = True
            self.stop()
            event.ignore()
