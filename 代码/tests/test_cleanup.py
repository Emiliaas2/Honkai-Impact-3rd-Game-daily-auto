"""使用临时记录和模拟回收站，绝不访问用户的历史目录。"""

from datetime import datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from bh3.storage.cleanup import cleanup_candidates, recycle_records
from bh3.storage.run_history import select_run


def make_record(root, name, event="完成", **extra):
    folder = root / name
    folder.mkdir()
    entry = {"序号": 1, "事件": event, **extra}
    (folder / "步骤.jsonl").write_text(json.dumps(entry) + "\n", encoding="utf-8")
    return folder


class CleanupTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.cutoff = datetime(2026, 1, 1)

    def candidates(self):
        return cleanup_candidates(self.root, self.cutoff)

    def test_implicit_pending_resource_is_protected(self):
        make_record(self.root, "运行-20251231-120000-abcdefgh")
        plan = {"事件": "本轮计划", "模式": "run", "委托上限": 2, "任务": ["commissions"]}
        attempt = {"事件": "准备确认资源", "任务键": "commissions"}
        result = {"事件": "任务结果", "任务键": "commissions", "结果": "已完成"}
        for index, entries in enumerate(([attempt], [plan, attempt], [plan, attempt, result])):
            folder = make_record(self.root, f"运行-2025010{index+1}-120000-abcdefgh")
            with (folder / "步骤.jsonl").open("w", encoding="utf-8") as stream:
                for entry in [*entries, {"事件": "中止"}]:
                    stream.write(json.dumps(entry) + "\n")
        self.assertEqual([r.path for r in self.candidates()], [folder])

    def test_keep_latest_and_only_move_approved_expired_records(self):
        old = make_record(self.root, "运行-20250101-091000-a2345678", "中止", 截图="001 中止.png")
        (old / "001 中止.png").write_bytes(b"sample")
        make_record(self.root, "调试-20251231-235959-a2345678", "中止")
        make_record(self.root, "预演-20260101-000000-a2345678", "预演")
        approved = self.candidates()
        self.assertEqual([item.path for item in approved], [old])
        self.assertEqual(approved[0].size, sum(p.stat().st_size for p in old.iterdir()))
        make_record(self.root, "预演-20251215-091000-b2345678", "预演")
        move = Mock(return_value=True)
        self.assertEqual(recycle_records(self.root, self.cutoff, approved, move), 1)
        move.assert_called_once_with(old)

    def test_skip_incomplete_unverified_and_unrelated_files(self):
        make_record(self.root, "运行-20251231-120000-abcdefgh")
        make_record(self.root, "运行-20250101-120000-abcdefgh", "等待界面")
        make_record(self.root, "运行-20250102-120000-abcdefgh", "中止", 结果="待核对")
        make_record(self.root, "实测-20250103-120000-abcdefgh")
        make_record(self.root, "运行-20259999-120000-abcdefgh")
        broken = make_record(self.root, "运行-20250104-120000-abcdefgh")
        (broken / "步骤.jsonl").write_bytes(b'invalid\n{"event":1}\n')
        unfinished = make_record(self.root, "预演-20250105-120000-abcdefgh", "预演")
        with (unfinished / "步骤.jsonl").open("ab") as stream:
            stream.write(b'{"partial":')
        for index, name in enumerate(("备注.txt", "001 自留.png", "子目录")):
            folder = make_record(self.root, f"运行-20250301-12000{index}-abcdefgh")
            if index == 2:
                (folder / name).mkdir()
            else:
                (folder / name).touch()
        self.assertEqual(self.candidates(), [])

    def test_keep_failed_dispatch_even_after_newer_run(self):
        make_record(self.root, "运行-20251231-120000-abcdefgh")
        failed = make_record(self.root, "运行-20250101-120000-abcdefgh", "本轮计划",
                             模式="run", 委托上限=1, 任务=["expedition_dispatch"])
        with (failed / "步骤.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"事件": "任务结果", "任务键": "expedition_dispatch", "结果": "失败"}) + "\n")
            stream.write(json.dumps({"事件": "中止"}) + "\n")
        self.assertEqual(self.candidates(), [])

    def test_changed_or_failed_records_are_not_deleted(self):
        folder = make_record(self.root, "预演-20250101-120000-abcdefgh", "预演")
        approved = self.candidates()
        self.assertEqual(len(approved), 1)
        move = Mock(return_value=False)
        self.assertEqual(recycle_records(self.root, self.cutoff, approved, move), 0)
        move.assert_called_once_with(folder)
        self.assertTrue(folder.is_dir())
        (folder / "运行日志.txt").touch()
        move.reset_mock()
        self.assertEqual(recycle_records(self.root, self.cutoff, approved, move), 0)
        move.assert_not_called()

    def test_recheck_each_record_just_before_moving(self):
        first = make_record(self.root, "预演-20250101-120000-abcdefgh", "预演")
        second = make_record(self.root, "预演-20250102-120000-abcdefgh", "预演")
        approved = self.candidates()
        self.assertEqual([item.path for item in approved], [first, second])

        def move(path):
            self.assertEqual(path, first)
            (second / "个人备注.txt").touch()
            return True

        self.assertEqual(recycle_records(self.root, self.cutoff, approved, move), 1)

    def test_protect_new_resume_source_and_reject_unrelated_paths(self):
        old = make_record(self.root, "运行-20250101-120000-abcdefgh")
        make_record(self.root, "运行-20250102-120000-abcdefgh")
        approved = self.candidates()
        self.assertEqual([item.path for item in approved], [old])
        other = self.root / "其他记录"
        other.mkdir()
        make_record(other, "预演-20250101-120000-abcdefgh", "预演")
        approved.extend(cleanup_candidates(other, self.cutoff))
        select_run(self.root, old)
        move = Mock(return_value=True)
        self.assertEqual(recycle_records(self.root, self.cutoff, approved, move), 0)
        move.assert_not_called()

    def test_protect_resume_source_changed_between_moves(self):
        first = make_record(self.root, "运行-20250101-120000-abcdefgh")
        second = make_record(self.root, "运行-20250102-120000-abcdefgh")
        make_record(self.root, "运行-20250103-120000-abcdefgh")
        approved = self.candidates()
        self.assertEqual([item.path for item in approved], [first, second])

        def move(path):
            self.assertEqual(path, first)
            select_run(self.root, second)
            return True

        self.assertEqual(recycle_records(self.root, self.cutoff, approved, move), 1)

    def test_preserve_unparseable_logs_and_match_images_across_lines(self):
        for day, invalid in enumerate((b"", b"null\n", b"[]\n", b"\xff\n"), 1):
            folder = make_record(self.root, f"预演-2025010{day}-120000-abcdefgh", "预演")
            log = folder / "步骤.jsonl"
            log.write_bytes(invalid + log.read_bytes() if invalid else b"")
        folder = make_record(self.root, "预演-20250105-120000-abcdefgh", "界面匹配",
                             截图="001 界面匹配.png", 目标图="001 点击目标.png")
        (folder / "001 界面匹配.png").touch()
        (folder / "001 点击目标.png").touch()
        with (folder / "步骤.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"事件": "预演"}) + "\n")
        self.assertEqual([item.path for item in self.candidates()], [folder])
