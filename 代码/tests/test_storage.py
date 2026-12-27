"""步骤日志的增量读取和续跑进度。"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from bh3.storage.run_history import TraceReader, latest_progress


class TraceReaderTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.folder = self.root / "运行-20250101-120000-abcdefgh"
        self.folder.mkdir()
        self.log = self.folder / "步骤.jsonl"

    def test_partial_utf8_and_bad_lines_do_not_lose_or_duplicate_events(self):
        reader = TraceReader(self.folder)
        self.assertEqual(reader.entries(), [])
        complete = '{"事件":"开始"}\r\n'.encode() + b'null\n\xff\n'
        pending = '{"事件":"中止"}\r\n'.encode()
        split = pending.index("止".encode()) + 1
        self.log.write_bytes(complete + pending[:split])
        self.assertEqual(reader.entries(), [{"事件": "开始"}])
        self.assertEqual(reader.offset, len(complete))
        self.assertEqual(reader.entries(), [])
        with self.log.open("ab") as stream:
            stream.write(pending[split:])
        self.assertEqual(reader.entries(), [{"事件": "中止"}])
        self.assertEqual(reader.entries(), [])

    def test_resume_tracks_pending_confirmations_and_ignores_partial_last_line(self):
        plan = {"事件": "本轮计划", "模式": "run", "委托上限": 1, "任务": ["commissions", "home_gold"]}
        attempt = {"事件": "准备确认资源", "任务键": "commissions"}
        with self.log.open("w", encoding="utf-8") as stream:
            for entry in (plan, attempt, {"事件": "中止"}):
                stream.write(json.dumps(entry) + "\n")
            stream.write(json.dumps({"事件": "完成"}))
        progress = latest_progress(self.root)
        self.assertEqual(progress.remaining, ("home_gold",))
        self.assertEqual(progress.with_result("待核对"), ("commissions",))

    def test_failed_dispatch_stays_out_of_resume_after_restart(self):
        entries = [
            {"事件": "本轮计划", "模式": "run", "委托上限": 1,
             "任务": ["home_gold", "expedition_dispatch", "work_rewards"]},
            {"事件": "任务结果", "任务键": "home_gold", "结果": "已完成"},
            {"事件": "准备确认资源", "任务键": "expedition_dispatch"},
            {"事件": "任务结果", "任务键": "expedition_dispatch", "结果": "失败"},
            {"事件": "中止"},
        ]
        self.log.write_text("".join(json.dumps(entry) + "\n" for entry in entries), encoding="utf-8")
        progress = latest_progress(self.root)
        self.assertEqual(progress.with_result("失败"), ("expedition_dispatch",))
        self.assertFalse(progress.with_result("待核对"))
        self.assertEqual(progress.processed, 1)
        self.assertEqual(progress.remaining, ("work_rewards",))
        self.assertEqual(progress.finish_status(3), ("任务失败", "error"))
