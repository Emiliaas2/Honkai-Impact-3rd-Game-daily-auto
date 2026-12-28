"""商城免费礼包的每周领取记录，独立于运行日志。"""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from bh3.paths import DATA_DIR


BEIJING = timezone(timedelta(hours=8))
DEFAULT_STATE = DATA_DIR / "商城奖励.json"


def shop_week(now: datetime | None = None) -> str:
    """按北京时间周一 04:00 刷新。未带时区的时间视为北京时间。"""
    if now is None:
        now = datetime.now(BEIJING)
    elif now.tzinfo is not None:
        now = now.astimezone(BEIJING)
    day = (now - timedelta(hours=4)).date()
    return (day - timedelta(days=day.weekday())).isoformat()


def claimed(week: str, path: Path = DEFAULT_STATE) -> bool:
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError, RecursionError):
        return False
    return isinstance(state, dict) and state.get("claimed_week") == week


def mark_claimed(week: str, path: Path = DEFAULT_STATE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                prefix=".shop-", suffix=".tmp", delete=False) as stream:
            pending = Path(stream.name)
            stream.write(json.dumps({"claimed_week": week}) + "\n")
        pending.replace(path)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)
