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

    def test_damaged_event_blocks_resume(self):
        plan = dict(事件="本轮计划", 模式="run", 委托上限=1, 任务=["commissions", "home_gold"])
        for middle in ("{bad", "null", "{}", '{"事件":"准备确认资源","任务键":[]}',
                       '{"事件":"准备确认资源","任务键":"home_gold"}',
                       '{"事件":"损坏事件","任务键":"commissions"}',
                       '{"事件":"任务结果","任务键":"commissions","结果":"已完XX"}', None):
            with self.subTest(middle=middle):
                lines = [json.dumps(dict(plan, 序号=1)), json.dumps(dict(事件="中止", 序号=3))]
                if middle is not None:
                    lines = [json.dumps(plan), middle, json.dumps(dict(事件="中止"))]
                self.log.write_text("\n".join(lines) + "\n", encoding="utf-8")
                progress = latest_progress(self.root)
                self.assertFalse(progress.remaining)
                self.assertTrue(progress.damaged)

    def test_corrupt_settings(self):
        from bh3.storage.game_settings import read_settings

        path = self.root / "settings.json"
        path.write_text("[" * 50000 + "]" * 50000, encoding="utf-8")
        with self.assertRaises(ValueError):
            read_settings(path)

    def test_unknown_preset_survives_saving_other_selection(self):
        from bh3.storage.game_settings import read_settings
        from bh3.storage.task_presets import TaskSelection, load_presets, save_presets

        path = self.root / "settings.json"
        unknown = {"steps": ["future"], "commissions": 1}
        path.write_text(json.dumps({"presets": {"新版": unknown}}), encoding="utf-8")
        presets = load_presets(path)
        presets["金币"] = TaskSelection(("home_gold",))
        save_presets(path, presets)
        self.assertEqual(read_settings(path)["presets"]["新版"], unknown)

    def test_clicked_or_final_task_cannot_be_downgraded_to_interrupted(self):
        from bh3.storage.run_history import RunProgress

        for key, event in (("commissions", "准备确认资源"), ("shop_reward", "准备免费领取")):
            plan = dict(事件="本轮计划", 模式="run", 委托上限=1, 任务=[key, "home_gold"])
            attempt = dict(事件=event, 任务键=key)
            abort = dict(事件="任务结果", 任务键=key, 结果="中止")
            for previous in ([attempt, dict(事件="已点击")], [dict(事件="任务结果", 任务键=key, 结果="已完成")],
                             [dict(事件="任务结果", 任务键=key, 结果="待核对")]):
                with self.subTest(key=key, previous=previous):
                    progress = RunProgress()
                    progress.consume([plan, *previous])
                    progress.consume([abort, dict(事件="中止")])
                    self.assertFalse(progress.remaining)
                    self.assertTrue(progress.damaged)
            # 重定位失败时尚未按下，可以安全续跑。
            progress = RunProgress()
            progress.consume([plan, attempt, dict(事件="重新定位鼠标"), attempt, abort, dict(事件="中止")])
            self.assertEqual(progress.remaining, (key, "home_gold"))
