"""桌面界面共用的子进程与停止信号。"""

import ctypes
import json
import msvcrt
import os
from pathlib import Path
from queue import SimpleQueue
import subprocess
import sys
import tempfile
from threading import Thread


from bh3.paths import APP_DIR, ENTRY_SCRIPT, FROZEN
from bh3.storage.debug_trace import LIVE_EVENT_PREFIX


def restore_worker_output():
    """Windows 无控制台的程序仍可使用父进程传入的输出管道。"""
    if "--cancel-file" not in sys.argv:
        return
    if sys.stdout is not None:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
        if sys.stderr is not None:
            sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
        return
    get_handle = ctypes.windll.kernel32.GetStdHandle
    get_handle.argtypes = [ctypes.c_uint32]
    get_handle.restype = ctypes.c_void_p
    handle = get_handle(-11)
    if handle in (None, ctypes.c_void_p(-1).value):
        return
    stream = os.fdopen(msvcrt.open_osfhandle(handle, os.O_WRONLY | os.O_BINARY), "w",
                       encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = stream


def worker_arguments(mode, keys, commissions, flag, *, output=None, monitor=False, game_settings=None, resume=False,
                     replay=None, no_history=FROZEN, record_dir=None, resume_source=None):
    args = [sys.executable]
    if not FROZEN:
        args.extend(("-B", "-X", "utf8", "-u", str(ENTRY_SCRIPT)))
    if replay is not None:
        return args + ["--replay-run", str(replay), "--cancel-file", str(flag)]
    if mode in ("debug", "run"):
        args.append("--" + mode)
        if game_settings is not None:
            args.extend(("--launch-game", "--game-settings", str(game_settings)))
    if no_history:
        args.append("--no-history")
        if monitor:
            args.append("--live-events")
    else:
        if FROZEN or record_dir is not None:
            args.append("--save-history")
        if monitor and mode == "run":
            args.append("--monitor")
        if record_dir is not None:
            args.extend(("--record-dir", str(record_dir)))
    if resume:
        args.append("--resume")
        if resume_source is not None:
            args.extend(("--resume-source", resume_source))
    if output is not None:
        args.extend(("--output", str(output)))
    args.extend(("--wait", "8", "--cancel-file", str(flag), "--steps", *keys))
    if "commissions" in keys:
        args.extend(("--commissions", str(commissions)))
    return args


class Worker:
    def __init__(self, mode, keys, commissions, *, output=None, monitor=False, game_settings=None, resume=False,
                 replay=None, no_history=FROZEN, record_dir=None, resume_source=None):
        self.cancel_directory = tempfile.TemporaryDirectory(prefix="bh3-stop-")
        self.flag = Path(self.cancel_directory.name) / "stop"
        self.messages = SimpleQueue()
        self.stopping = False
        try:
            self.process = subprocess.Popen(
                worker_arguments(mode, keys, commissions, self.flag, output=output, monitor=monitor,
                                 game_settings=game_settings, resume=resume, replay=replay, no_history=no_history,
                                 record_dir=record_dir, resume_source=resume_source),
                cwd=APP_DIR, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace",
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except OSError:
            self.cancel_directory.cleanup()
            raise
        Thread(target=self.collect, daemon=True).start()

    def collect(self):
        try:
            with self.process.stdout as stream:
                for line in stream:
                    if line.startswith(LIVE_EVENT_PREFIX):
                        try:
                            entry = json.loads(line[1:])
                        except (ValueError, RecursionError):
                            # 将缺失的事件交给进度模型处理，不能静默丢弃确认记录。
                            entry = {}
                        self.messages.put(("trace", entry))
                    else:
                        self.messages.put(("line", line.rstrip("\r\n")))
        finally:
            self.messages.put(("finished", self.process.wait()))

    def stop(self):
        self.flag.touch()
        self.stopping = True

    def cleanup(self):
        self.cancel_directory.cleanup()
