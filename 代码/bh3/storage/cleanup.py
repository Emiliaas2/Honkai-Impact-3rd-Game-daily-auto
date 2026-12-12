"""筛选已结束的旧记录。只处理确认过的目录，不递归删除文件。"""

from dataclasses import dataclass
import json
from pathlib import Path
import re
import stat

from .run_history import RunProgress, latest_record, record_time, resume_record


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
    # 实时读取可以忽略坏行，清理时则保留任何无法完整解析的记录。
    entries = []
    with (path / "步骤.jsonl").open("rb") as stream:
        for line in stream:
            if not line.endswith(b"\n"):
                return None
            entry = json.loads(line)
            if not isinstance(entry, dict):
                return None
            entries.append(entry)
    if not entries:
        return None
    terminal = ("预演", "中止") if match[1] == "预演" else ("完成", "中止")
    if entries[-1].get("事件") not in terminal or any(e.get("结果") == "待核对" for e in entries):
        return None
    progress = RunProgress()
    progress.consume(entries)
    if progress.with_result("待核对"):
        return None
    # 旧日志可能没有可解析的计划。无法将资源确认对应到明确结果时也保留。
    for entry in entries:
        if entry.get("事件") == "准备确认资源":
            key = entry.get("任务键")
            if not isinstance(key, str) or key not in progress.results:
                return None
    # 只接受步骤日志实际引用的截图，避免连同用户另存的图片一起移走。
    images = {e[key] for e in entries for key in ("截图", "目标图") if isinstance(e.get(key), str)}
    if any(name.endswith(".png") and name not in images for name, *_ in files):
        return None
    return Record(path, sum(item[1] for item in files), tuple(sorted(files)))


def cleanup_candidates(output, cutoff):
    if not output.is_dir() or not _not_link(output.lstat()):
        return []
    root = output.resolve(strict=True)
    protected = {latest_record(root), resume_record(root)}
    records = []
    for path in root.iterdir():
        if path in protected:
            continue
        try:
            record = _inspect(path, cutoff)
        except (OSError, ValueError, RuntimeError):
            continue
        if record:
            records.append(record)
    return sorted(records, key=lambda item: item.path.name)


def recycle_records(output, cutoff, approved, move_to_trash):
    # 确认框打开期间目录内容或最新续跑记录可能发生变化。
    current = set(cleanup_candidates(output, cutoff))
    moved = 0
    for record in approved:
        if record in current and move_to_trash(record.path):
            moved += 1
    return moved
