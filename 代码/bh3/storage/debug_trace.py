"""发送实时运行事件，或为一轮运行保存截图和步骤日志。"""

from base64 import b64encode
from datetime import datetime
import json
from pathlib import Path
import tempfile

from bh3.windows.win32 import preview_png, write_preview


LIVE_EVENT_PREFIX = "\x1e"


class LiveTrace:
    """通过工作进程的管道发送当前运行状态，供界面即时显示。"""

    def record(self, event, stage, frame=None, point=None, **detail):
        entry = {"事件": event, "步骤": stage, **detail}
        if frame is not None:
            # 实时预览只经过本机管道，使用最快的无损压缩。落盘截图仍用默认压缩率。
            entry["截图数据"] = b64encode(preview_png(frame, point, compression=1)).decode("ascii")
        if point is not None:
            entry["点击坐标"] = list(point)
        print(LIVE_EVENT_PREFIX + json.dumps(entry, ensure_ascii=False), flush=True)


def create_record_directory(output, kind):
    output.mkdir(parents=True, exist_ok=True)
    # Windows 的 strftime 可能使用无法编码中文的系统区域设置。
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    prefix = f"{kind}-{timestamp}-"
    return Path(tempfile.mkdtemp(prefix=prefix, dir=output))


class DebugTrace:
    def __init__(self, output, *, kind="调试", directory=None):
        self.directory = directory if directory is not None else create_record_directory(output, kind)
        self.log = self.directory / "步骤.jsonl"
        self.index = 0

    def record(self, event, stage, frame=None, point=None, **detail):
        self.index += 1
        entry = {
            "序号": self.index,
            "时间": datetime.now().astimezone().isoformat(timespec="milliseconds"),
            "事件": event,
            "步骤": stage,
            **detail,
        }
        if frame is not None:
            name = f"{self.index:03d} {event}.png"
            write_preview(self.directory / name, frame)
            entry["截图"] = name
            if point is not None:
                target = f"{self.index:03d} 点击目标.png"
                write_preview(self.directory / target, frame, point)
                entry["目标图"] = target
        if point is not None:
            entry["点击坐标"] = list(point)
        with self.log.open("a", encoding="utf-8") as file:
            file.write(json.dumps(entry, ensure_ascii=False) + "\n")
