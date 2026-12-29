"""筛选已结束的旧记录。只处理确认过的目录，不递归删除文件。"""

from dataclasses import dataclass
from pathlib import Path
import re
import stat

from .run_history import RunProgress, TraceReader, latest_record, record_time, resume_record


RECORD = re.compile(r"(运行|调试|预演)-([0-9]{8}-[0-9]{6})-[a-z0-9_]{8}")
SCREENSHOT = re.compile(r"[0-9]{3,} [^/\\]+\.png")


@dataclass(frozen=True)
class Record:
    path: Path
    size: int
    files: tuple


def _not_link(info):
    return not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT


def _inspect(path, cutoff):
    match = RECORD.fullmatch(path.name)
    started = record_time(path) if match else None
    if started is None or started >= cutoff:
        return None
    directory = path.lstat()
    if not stat.S_ISDIR(directory.st_mode) or not _not_link(directory) or path.resolve() != path:
        return None
    files = []
    for child in path.iterdir():
        info = child.lstat()
        if not stat.S_ISREG(info.st_mode) or not _not_link(info):
            return None
        if child.name not in ("步骤.jsonl", "运行日志.txt") and not SCREENSHOT.fullmatch(child.name):
            return None
        files.append((child.name, info.st_size, info.st_mtime_ns, info.st_ino))
    # 逐行核对，只跟踪目录中尚未被日志引用的截图，避免移走用户另存的图片。
    unreferenced = {name for name, *_ in files if name.endswith(".png")}
    progress = RunProgress()
    attempts = set()
    last_event = None
    for entry in TraceReader(path).iter_entries(strict=True):
        last_event = entry.get("事件")
        if entry.get("结果") in ("待核对", "失败"):
            return None
        if last_event in ("准备确认资源", "准备免费领取"):
            task = entry.get("任务键")
            if not isinstance(task, str):
                return None
            attempts.add(task)
        for key in ("截图", "目标图"):
            if isinstance(entry.get(key), str):
                unreferenced.discard(entry[key])
        progress.consume((entry,))
    terminal = ("预演", "中止") if match[1] == "预演" else ("完成", "中止")
    if progress.damaged or last_event not in terminal or unreferenced:
        return None
    # 旧日志可能没有可解析的计划。无法将资源确认对应到明确结果时也保留。
    if progress.with_result("待核对") or not attempts.issubset(progress.results):
        return None
    return Record(path, sum(item[1] for item in files), tuple(sorted(files)))


def _eligible_records(output, cutoff, approved=None):
    if not output.is_dir() or not _not_link(output.lstat()):
        return
    root = output.resolve(strict=True)
    protected = {latest_record(root), resume_record(root, fallback=False)}
    paths = root.iterdir() if approved is None else approved
    for path in paths:
        if path.parent != root or path in protected:
            continue
        try:
            record = _inspect(path, cutoff)
        except (OSError, ValueError, RuntimeError):
            continue
        if not record or (approved is not None and record != approved[path]):
            continue
        # 其他窗口可能在上一份记录移入回收站期间切换续跑来源。
        if approved is not None and path == resume_record(root, fallback=False):
            continue
        yield record


def cleanup_candidates(output, cutoff):
    return sorted(_eligible_records(output, cutoff), key=lambda item: item.path.name)


def recycle_records(output, cutoff, approved, move_to_trash):
    # 逐份复核后立即移动，避免前一份移入回收站期间下一份记录已经变化。
    snapshots = {record.path: record for record in approved}
    moved = 0
    for record in _eligible_records(output, cutoff, snapshots):
        if move_to_trash(record.path):
            moved += 1
    return moved
