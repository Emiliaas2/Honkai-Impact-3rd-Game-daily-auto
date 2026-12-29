"""从运行记录读取本轮任务结论及可续跑项目。"""

from datetime import datetime
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from bh3.automation.steps import STEP_BY_KEY

from .task_presets import TaskSelection


SOURCE = ".续跑来源"


class TraceReader:
    def __init__(self, directory):
        self.directory = directory
        self.offset = 0
        self.damaged = False

    def entries(self):
        return list(self.iter_entries())

    def iter_entries(self, *, strict=False):
        """按完整行读取。实时预览忽略坏行并等候末行写完，清理时遇到异常则保留记录。"""
        path = self.directory / "步骤.jsonl"
        if not path.is_file():
            return
        with path.open("rb") as stream:
            stream.seek(self.offset)
            for line in stream:
                if not line.endswith(b"\n"):
                    if strict:
                        raise ValueError("步骤日志末行未写完。")
                    return
                self.offset += len(line)
                try:
                    entry = json.loads(line)
                except (ValueError, RecursionError):
                    self.damaged = True
                    if strict:
                        raise
                    continue
                if isinstance(entry, dict):
                    yield entry
                else:
                    self.damaged = True
                    if strict:
                        raise ValueError("步骤日志包含无效记录。")


class RunProgress:
    def __init__(self):
        self.selection = None
        self.mode = None
        self.results = {}
        self.reasons = {}
        self.stop_reason = ""
        self.damaged = False
        self.sequence = 0
        self.preparing = None
        self.clicked = False
        self.terminal = None
        self.source = None
        self.token = ""
        self.awaiting_window = False
        self.returned_to_bridge = False

    def consume(self, entries):
        for entry in entries:
            event = entry.get("事件")
            if not isinstance(event, str) or not event:
                self.damaged = True
                continue
            if "序号" in entry or (self.sequence and self.selection):
                self.sequence += 1
                if type(entry.get("序号")) is not int or entry["序号"] != self.sequence:
                    self.damaged = True
            if self.terminal:
                self.damaged = True
            reason = entry.get("原因")
            if not isinstance(reason, str):
                reason = ""
            if event == "开始":
                self.awaiting_window = True
            if event == "游戏窗口":
                self.awaiting_window = False
                if self.source is None and isinstance(entry.get("续跑标识"), str):
                    self.token = entry["续跑标识"]
            if event == "运行冲突":
                self.selection = None
                continue
            if event == "本轮计划":
                mode = entry.get("模式")
                plan = TaskSelection.from_data({"steps": entry.get("任务"), "commissions": entry.get("委托上限")})
                if plan and mode in ("run", "debug") and not self.selection:
                    self.selection, self.mode = plan, mode
                else:
                    self.damaged = True
                continue
            if not self.selection:
                continue
            if event in ("中止", "完成"):
                self.terminal = event
                self.stop_reason = reason
                self.returned_to_bridge = event == "完成" and entry.get("步骤") == "返回舰桥"
                continue
            self._consume_task(entry, event, reason)

    def _consume_task(self, entry, event, reason):
        if event == "已点击" and self.preparing:
            self.clicked = True
        key = entry.get("任务键")
        if key is not None and event not in ("执行项目", "准备确认资源", "准备免费领取", "任务结果"):
            self.damaged = True
        if key not in self.selection.steps:
            if event in ("任务结果", "准备确认资源", "准备免费领取"):
                self.damaged = True
            return
        if event in ("准备确认资源", "准备免费领取", "任务结果") and key in self.reasons:
            # 已有明确结果，不能让后续矛盾记录将任务改回可续跑。
            self.damaged = True
            return
        if event in ("准备确认资源", "准备免费领取"):
            if self.preparing and self.preparing != key:
                self.damaged = True
            self.preparing = key
            if (event == "准备确认资源" and not STEP_BY_KEY[key].spends
                    or event == "准备免费领取" and key != "shop_reward"):
                self.damaged = True
            self.results[key] = "待核对"
        elif event == "任务结果" and entry.get("结果") in ("已完成", "部分完成", "已跳过", "待核对", "失败", "中止"):
            result = entry["结果"]
            if self.preparing == key:
                # 仅在按下前的定位/窗口异常才可能安全退回“中止”。
                if self.clicked and result == "中止":
                    self.damaged = True
                    return
                self.preparing = None
                self.clicked = False
            # 旧版月卡在领取后特意暂停取样，新版可从已知奖励弹窗续跑。
            if (key == "month" and result == "待核对"
                    and entry.get("原因") == "已点击月卡领取，保留领取结果画面，等待核对。"):
                result = "中止"
            self.results[key] = result
            self.reasons[key] = reason
        elif event == "任务结果":
            self.damaged = True

    def with_result(self, *states):
        if not self.selection:
            return ()
        return tuple(key for key in self.selection.steps if self.results.get(key) in states)

    @property
    def processed(self):
        return len(self.with_result("已完成", "部分完成", "已跳过"))

    def finish_status(self, total):
        if self.damaged:
            return "记录损坏", "error"
        if self.with_result("失败"):
            return "任务失败", "error"
        if self.with_result("待核对"):
            return "有待核对", "error"
        if self.terminal != "完成" or self.processed != total:
            return "结果不完整", "error"
        if self.with_result("部分完成"):
            return "部分完成", "idle"
        if self.with_result("已跳过"):
            return "有跳过项", "idle"
        return "已完成", "done"

    @property
    def remaining(self):
        if self.terminal != "中止" or self.damaged or self.awaiting_window:
            return ()
        return self.with_result(None, "中止")


def record_time(directory):
    fields = directory.name.split("-", 3)
    if len(fields) < 3 or len(fields[1]) != 8 or len(fields[2]) != 6:
        return None
    try:
        return datetime.strptime(f"{fields[1]}-{fields[2]}", "%Y%m%d-%H%M%S")
    except ValueError:
        return None


def latest_record(output, *, exclude=None):
    candidates = (directory for directory in output.glob("*")
                  if directory != exclude and directory.name.startswith(("运行-", "调试-")) and record_time(directory) is not None
                  and (directory / "步骤.jsonl").is_file())
    return max(candidates, key=lambda directory: directory.name.split("-", 1)[-1], default=None)


def marker_token(output):
    """无日志时以空来源文件的身份区分各轮，文件中不写任务或个人信息。"""
    try:
        info = (output / SOURCE).stat()
    except FileNotFoundError:
        return ""
    return f"live-{info.st_ino}-{info.st_mtime_ns}" if info.st_size == 0 else ""


def select_run(output, directory, *, live=False):
    """取得游戏操作权后再切换来源。无日志的 GUI 只替换一个空标记。"""
    if directory is None and not live and not (output / SOURCE).exists() and latest_record(output) is None:
        return
    output.mkdir(parents=True, exist_ok=True)
    source = directory.name if directory is not None else ""
    pending = None
    try:
        with NamedTemporaryFile(dir=output, delete=False) as stream:
            pending = Path(stream.name)
            stream.write(source.encode("utf-8"))
        pending.replace(output / SOURCE)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


def resume_record(output, *, fallback=True, exclude=None):
    try:
        name = (output / SOURCE).read_bytes().decode("utf-8")
    except FileNotFoundError:
        return latest_record(output, exclude=exclude) if fallback else None
    except UnicodeError:
        return None
    if not name.startswith(("运行-", "调试-")) or Path(name).name != name:
        return None
    directory = output / name
    return directory if (directory / "步骤.jsonl").is_file() else None


def latest_progress(output, *, exclude=None):
    progress = RunProgress()
    latest = resume_record(output.resolve(), exclude=exclude)
    if latest is not None:
        progress.source = latest
        progress.token = latest.name
        reader = TraceReader(latest)
        progress.consume(reader.iter_entries())
        progress.damaged |= reader.damaged
    else:
        progress.token = marker_token(output)
    return progress
