"""商城免费礼包的刷新时间与本地领取记录。"""

from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from bh3.storage.shop_reward import claimed, mark_claimed, shop_week


class ShopStateTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "BH3Daily" / "商城奖励.json"

    def test_week_changes_at_monday_four_in_beijing(self):
        for moment, expected in (
            (datetime(2026, 12, 31, 23, 59), "2026-12-28"),
            (datetime(2027, 1, 1), "2026-12-28"),
            (datetime(2027, 1, 4, 3, 59, 59), "2026-12-28"),
            (datetime(2027, 1, 4, 4), "2027-01-04"),
            (datetime(2027, 1, 3, 19, 59, 59, tzinfo=timezone.utc), "2026-12-28"),
            (datetime(2027, 1, 3, 20, tzinfo=timezone.utc), "2027-01-04"),
        ):
            with self.subTest(moment=moment):
                self.assertEqual(shop_week(moment), expected)

    def test_claim_is_persisted_only_for_current_week(self):
        self.assertFalse(claimed("2026-12-28", self.path))
        self.assertFalse(self.path.parent.exists())
        mark_claimed("2026-12-28", self.path)
        self.assertTrue(claimed(shop_week(datetime(2027, 1, 2)), self.path))
        self.assertFalse(claimed("2027-01-04", self.path))
        mark_claimed("2027-01-04", self.path)
        self.assertTrue(claimed("2027-01-04", self.path))

    def test_invalid_state_is_replaced_after_verified_claim(self):
        self.path.parent.mkdir()
        for raw in (b"\xff", b"{", b'["2026-12-28"]', b'{"claimed_week":true}'):
            with self.subTest(raw=raw):
                self.path.write_bytes(raw)
                self.assertFalse(claimed("2026-12-28", self.path))
                mark_claimed("2026-12-28", self.path)
                self.assertTrue(claimed("2026-12-28", self.path))

    def test_failed_replacement_keeps_previous_record_and_cleans_temp_file(self):
        mark_claimed("2026-12-28", self.path)
        with patch.object(Path, "replace", side_effect=PermissionError), self.assertRaises(PermissionError):
            mark_claimed("2027-01-04", self.path)
        self.assertTrue(claimed("2026-12-28", self.path))
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
