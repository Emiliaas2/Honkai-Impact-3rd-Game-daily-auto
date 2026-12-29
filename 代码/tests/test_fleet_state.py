"""舰团贡献和商城共用刷新规则，分别记录领取结果。"""

from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from bh3.paths import DATA_DIR
from bh3.storage import shop_reward
from bh3.storage.weekly_reward import FLEET_STATE, claimed, mark_claimed, reward_week


class FleetStateTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.fleet = Path(root.name) / "BH3Daily" / FLEET_STATE.name
        self.shop = self.fleet.with_name(shop_reward.DEFAULT_STATE.name)

    def test_next_day_skips_until_monday_four_beijing(self):
        week = reward_week(datetime(2026, 12, 29, 23, 35))
        self.assertFalse(claimed(week, self.fleet))
        mark_claimed(week, self.fleet)
        self.assertTrue(claimed(reward_week(datetime(2026, 12, 30)), self.fleet))
        before = datetime(2027, 1, 3, 19, 59, 59, tzinfo=timezone.utc)
        reset = datetime(2027, 1, 3, 20, tzinfo=timezone.utc)
        self.assertTrue(claimed(reward_week(before), self.fleet))
        self.assertFalse(claimed(reward_week(reset), self.fleet))

    def test_existing_shop_state_is_independent_of_fleet(self):
        self.assertEqual(FLEET_STATE, DATA_DIR / "舰团贡献奖励.json")
        self.assertEqual(shop_reward.DEFAULT_STATE, DATA_DIR / "商城奖励.json")
        self.shop.parent.mkdir()
        self.shop.write_text('{"claimed_week": "2026-12-28"}', encoding="utf-8")
        self.assertTrue(shop_reward.claimed("2026-12-28", self.shop))
        self.assertFalse(claimed("2026-12-28", self.fleet))
        mark_claimed("2027-01-04", self.fleet)
        self.assertFalse(shop_reward.claimed("2027-01-04", self.shop))
        self.assertTrue(shop_reward.claimed("2026-12-28", self.shop))
        shop_reward.mark_claimed("2027-01-04", self.shop)
        self.assertTrue(claimed("2027-01-04", self.fleet))
        self.fleet.write_bytes(b"{")
        self.assertFalse(claimed("2027-01-04", self.fleet))
        self.assertTrue(shop_reward.claimed("2027-01-04", self.shop))
