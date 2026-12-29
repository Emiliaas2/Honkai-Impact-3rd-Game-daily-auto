"""各任务按独立文件保存周领取记录，共用北京时间刷新规则。"""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from bh3.paths import DATA_DIR


BEIJING = timezone(timedelta(hours=8))
SHOP_STATE = DATA_DIR / "商城奖励.json"
FLEET_STATE = DATA_DIR / "舰团贡献奖励.json"


def reward_week(now: datetime | None = None) -> str:
    """按北京时间周一 04:00 刷新。未带时区的时间视为北京时间。"""
    if now is None:
        now = datetime.now(BEIJING)
    elif now.tzinfo is not None:
        now = now.astimezone(BEIJING)
    day = (now - timedelta(hours=4)).date()
    return (day - timedelta(days=day.weekday())).isoformat()


def claimed(week: str, path: Path) -> bool:
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError, RecursionError):
        return False
    return isinstance(state, dict) and state.get("claimed_week") == week


def mark_claimed(week: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                prefix=".weekly-", suffix=".tmp", delete=False) as stream:
            pending = Path(stream.name)
            stream.write(json.dumps({"claimed_week": week}) + "\n")
        pending.replace(path)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)
