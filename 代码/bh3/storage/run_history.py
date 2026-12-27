"""从运行记录读取本轮任务结论及可续跑项目。"""

from datetime import datetime
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from .task_presets import TaskSelection


SOURCE = ".续跑来源"


class TraceReader:
    def __init__(self, directory):
        self.directory = directory
        self.offset = 0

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
                    if strict:
                        raise
                    continue
                if isinstance(entry, dict):
                    yield entry
                elif strict:
                    raise ValueError("步骤日志包含无效记录。")


class RunProgress:
    def __init__(self):
        self.selection = None
        self.mode = None
        self.results = {}
        self.terminal = None
        self.source = None
        self.returned_to_bridge = False

    def consume(self, entries):
        for entry in entries:
            event = entry.get("事件")
            if event == "运行冲突":
                self.selection = None
                continue
            if event == "本轮计划" and not self.selection:
                mode = entry.get("模式")
                plan = TaskSelection.from_data({"steps": entry.get("任务"), "commissions": entry.get("委托上限")})
                if plan and mode in ("run", "debug"):
                    self.selection, self.mode = plan, mode
                continue
            if not self.selection:
                continue
            if event in ("中止", "完成"):
                self.terminal = event
                self.returned_to_bridge = event == "完成" and entry.get("步骤") == "返回舰桥"
                continue
            key = entry.get("任务键")
            if key not in self.selection.steps:
                continue
            if event == "准备确认资源":
                self.results[key] = "待核对"
            elif event == "任务结果" and entry.get("结果") in ("已完成", "部分完成", "已跳过", "待核对", "失败", "中止"):
                result = entry["结果"]
                # 旧版月卡在领取后特意暂停取样，新版可从已知奖励弹窗续跑。
                if (key == "month" and result == "待核对"
                        and entry.get("原因") == "已点击月卡领取，保留领取结果画面，等待核对。"):
                    result = "中止"
                self.results[key] = result

    def with_result(self, *states):
        if not self.selection:
            return ()
        return tuple(key for key in self.selection.steps if self.results.get(key) in states)

    @property
    def processed(self):
        return len(self.with_result("已完成", "部分完成", "已跳过"))

    def finish_status(self, total):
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
        return self.with_result(None, "中止") if self.terminal == "中止" else ()


def record_time(directory):
    fields = directory.name.split("-", 3)
    if len(fields) < 3 or len(fields[1]) != 8 or len(fields[2]) != 6:
        return None
    try:
        return datetime.strptime(f"{fields[1]}-{fields[2]}", "%Y%m%d-%H%M%S")
    except ValueError:
        return None


def latest_record(output):
    candidates = (directory for directory in output.glob("*")
                  if directory.name.startswith(("运行-", "调试-")) and record_time(directory) is not None
                  and (directory / "步骤.jsonl").is_file())
    return max(candidates, key=lambda directory: directory.name.split("-", 1)[-1], default=None)


def select_run(output, directory):
    """取得游戏操作权后再切换来源。无日志运行只使旧记录失效。"""
    if directory is None and latest_record(output) is None:
        return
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


def resume_record(output, *, fallback=True):
    try:
        name = (output / SOURCE).read_bytes().decode("utf-8")
    except FileNotFoundError:
        return latest_record(output) if fallback else None
    except UnicodeError:
        return None
    if not name.startswith(("运行-", "调试-")) or Path(name).name != name:
        return None
    directory = output / name
    return directory if (directory / "步骤.jsonl").is_file() else None


def latest_progress(output):
    progress = RunProgress()
    latest = resume_record(output.resolve())
    if latest is not None:
        progress.source = latest
        progress.consume(TraceReader(latest).iter_entries())
    return progress
