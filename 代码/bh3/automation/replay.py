"""用运行记录的截图复核当前流程，历史点击是各段画面的边界。"""

from dataclasses import dataclass, field
from types import SimpleNamespace

from bh3.storage.run_history import RunProgress, TraceReader, record_time
from bh3.windows.win32 import Images

from .daily import Daily
from .interaction import WaitTimeout
from .targets import F8, F9
from .steps import STEP_BY_KEY, check_cancel


# 同一返回键和奖励确认键用于多个页面。只比较两端都能确定语义的动作，
# 旧版泛称（如“从当前页面返回舰桥”）和未知名称仍只核对坐标。
ACTION_GROUPS = (
    ("商城返回舰桥",), ("任务主菜单",), ("舰团主菜单",), ("委托回收主菜单",), ("材料活动主菜单",),
    ("记忆战场主菜单", "记忆战场返回舰桥", "战场读数不完整，返回舰桥"),
    ("远征返回家园", "重试远征返回家园"), ("打工返回家园", "续跑前从打工返回家园", "从打工返回家园"),
    ("家园返回舰桥",), ("委托回收返回舰团大厅",), ("返回舰团大厅",), ("关闭登录福利页",),
    ("舰团奖池奖励确定",), ("舰团贡献奖励确定",), ("远征奖励确定",), ("打工奖励确定",),
    ("吼姆秘宝奖励确定",), ("作战任务奖励确定",), ("每日历练值奖励确定",), ("减负奖励确定",),
    ("月卡奖励确定",), ("月卡累计奖励确定",), ("签到奖励确定", "每日签到奖励确定"),
    *((f"战场减负 · 首领 {n}", f"自动确认 战场减负 · 首领 {n}") for n in range(1, 4)),
)
ACTION_BY_LABEL = {label: group[0] for group in ACTION_GROUPS for label in group}


class ReplayGap(Exception):
    """当前动作之后的画面没有录到，不能沿用历史结果。"""


class ReplayDifference(Exception):
    """当前脚本的点击与历史动作不同。"""


@dataclass
class Segment:
    frames: list = field(default_factory=list)
    click: dict | None = None


def segments(entries):
    result = [Segment()]
    for entry in entries:
        if isinstance(entry.get("截图"), str):
            result[-1].frames.append(entry)
        if entry.get("事件") == "已点击":
            result[-1].click = entry
            result.append(Segment())
    return result


def replay_args(directory, entries, cancel_file):
    progress = RunProgress()
    progress.consume(entries)
    if progress.damaged:
        raise ReplayGap("步骤事件不连续或结果异常，请检查原始记录。")
    plan = progress.selection
    if plan:
        steps, count, mode = plan.steps, plan.commissions, progress.mode
    else:
        labels = {step.label: key for key, step in STEP_BY_KEY.items()}
        labels["期初作战任务奖励"] = "early_tasks"
        steps = tuple(dict.fromkeys(labels.get(entry.get("步骤")) for entry in entries
                                   if entry.get("事件") == "执行项目" and isinstance(entry.get("步骤"), str)))
        steps = tuple(key for key in steps if key is not None)
        if not steps:
            raise ReplayGap("旧日志缺少任务计划，也没有记录过进入任务。")
        count = min(8, max(1, sum(entry.get("事件") == "已点击" and entry.get("步骤") == "打开回收委托确认"
                                  for entry in entries)))
        mode = "debug" if directory.name.startswith("调试-") or any(
            entry.get("事件") in ("等待单步", "等待资源确认") for entry in entries
        ) else "run"
        # 旧版自动运行也会停在资源确认时等 F8，只有单步记录才需要逐次等键。
        if directory.name.startswith("运行-"):
            mode = "run"
        print("旧日志没有保存任务计划，仅回放其中已记录的任务和委托轮次。", flush=True)
    connection = any(entry.get("事件") == "开始" and entry.get("步骤") == "连接崩坏3" for entry in entries)
    resume = any(entry.get("事件") == "本轮计划" and entry.get("步骤") == "剩余任务" for entry in entries)
    return SimpleNamespace(steps=steps, commissions=count, debug=mode == "debug", resume=resume,
                           replay_time=record_time(directory),
                           launch_game=connection, cancel_file=cancel_file)


class ReplayTrace:
    """接收流程事件，使单步回放沿用日志分支，且不生成新的实机记录。"""

    def record(self, *_args, **_detail):
        return None


class ReplayDaily(Daily):
    shop_record = None
    fleet_record = None

    def __init__(self, vision, directory, args, entries, terminal):
        super().__init__(vision, None, directory, args, ReplayTrace())
        self.shop_claimed = any(e.get("事件") == "商城周记录" and e.get("步骤") == "本周已领取" for e in entries)
        self.fleet_claimed = any(e.get("事件") == "舰团贡献周记录" and e.get("步骤") == "本周已领取" for e in entries)
        self.chunks = iter(segments(entries))
        self.chunk = next(self.chunks)
        self.position = 0
        self.cache = {}
        self.missing = set()
        self.terminal = terminal

    def sample(self, entry):
        name = entry["截图"]
        if name not in self.cache:
            path = (self.output / name).resolve()
            image = None
            if path.parent == self.output and path.suffix.lower() == ".png" and path.is_file():
                try:
                    image = Images.from_file(path, None)
                except (OSError, RuntimeError):
                    pass
            if image is None:
                self.missing.add(name)
            self.cache[name] = (path, image)
        return self.cache[name]

    def read(self):
        check_cancel(self.args)
        if self.last is None:
            raise ReplayGap("这一段缺少可用截图。")
        return self.last

    def wait(self, label, *conditions, timeout=10, stable_for=0, during_login=False, probe=False, sample_at=()):
        del timeout, stable_for, during_login, sample_at
        self.stage = label
        print(f"等待 · {label}", flush=True)
        has_terminal_frame = False
        remaining = range(self.position, len(self.chunk.frames))
        start = next((index for index in remaining if self.chunk.frames[index].get("步骤") == label
                      and self.chunk.frames[index].get("事件") == "界面匹配"), self.position)
        for index in range(start, len(self.chunk.frames)):
            check_cancel(self.args)
            entry = self.chunk.frames[index]
            path, image = self.sample(entry)
            if image is None:
                continue
            if entry is self.terminal:
                has_terminal_frame = True
            self.last = image
            for branch, condition in enumerate(conditions):
                if condition(image):
                    self.position = index
                    print(f"匹配 · {label} · {path.name}", flush=True)
                    print(f"回放图：{path}", flush=True)
                    return branch, image
        check_cancel(self.args)
        if not probe and self.chunk.click is None and has_terminal_frame and self.terminal.get("事件") == "中止":
            reason = self.terminal.get("原因")
            if isinstance(reason, str) and "超时" in reason:
                raise WaitTimeout(f"等待{label}超时。最后的有效截图未通过当前判定。")
        tail = self.chunk.click.get("步骤", "") if self.chunk.click else "记录结束"
        raise ReplayGap(f"等待「{label}」时缺少匹配的截图。历史下一步为「{tail}」。")

    def wait_key(self, label, condition, point, *, keys, timeout, during_login=False, can_confirm=None):
        # 回放不发送按键，下一次 tap 会对录制的确认画面执行同一可用性检查。
        del condition, point, timeout, during_login
        check_cancel(self.args)
        if F9 in keys and any(e.get("事件") == "取消资源操作" and e.get("步骤") == label
                             for e in self.chunk.frames):
            return F9
        if self.chunk.click is None:
            raise ReplayGap(f"「{label}」没有录到确认或取消。")
        step = self.chunk.click.get("步骤", "")
        return F9 if F9 in keys and isinstance(step, str) and step.startswith("取消 ") else F8

    def tap(self, label, point, condition, *, confirmed=False, hold=0, spends=False, during_login=False,
            already_there=None, observe=None, free_claim=False):
        del confirmed, hold, during_login
        click = self.chunk.click
        if already_there is not None and (click is None or click.get("步骤") != label):
            try:
                # 探测是否已到下一页，不能让旧超时记录阻止本次点击条件的检查。
                self.wait(label, already_there, probe=True)
            except ReplayGap:
                pass
            else:
                print(f"已到达目标界面 · 跳过点击 {label}", flush=True)
                return
        self.wait(label, condition)
        print(f"模拟点击 · {label} · {point}", flush=True)
        if self.chunk.click is None:
            raise ReplayGap(f"当前流程会点击「{label}」，历史记录到此结束。")
        recorded = self.chunk.click.get("点击坐标")
        previous = self.chunk.click.get("步骤")
        old = ACTION_BY_LABEL.get(previous) if isinstance(previous, str) else None
        current = ACTION_BY_LABEL.get(label)
        if recorded != list(point) or (old and current and old != current):
            raise ReplayDifference(f"当前会点击「{label}」{point}，历史点击「{self.chunk.click.get('步骤', '')}」{recorded}。")
        if (spends or free_claim) and self.current_step:
            self.resource_attempted = True
        self.chunk = next(self.chunks)
        self.position = 0
        self.cache.clear()
        self.last = None
        if observe is not None:
            observe(0)


def replay_run(vision, directory, cancel_file=None):
    directory = directory.resolve()
    try:
        entries = list(TraceReader(directory).iter_entries(strict=True))
    except (ValueError, RecursionError):
        print("回放样本不足 · 步骤日志损坏或尚未写完。", flush=True)
        return 3
    terminal = next((entry for entry in reversed(entries) if entry.get("事件") in ("完成", "中止")), {})
    worker = None
    print(f"回放记录 · {directory.name}", flush=True)
    if terminal:
        print(f"原运行 · {terminal['事件']} · {terminal.get('步骤', '')}", flush=True)
    try:
        if not any(isinstance(entry.get("截图"), str) for entry in entries):
            raise ReplayGap("该目录没有包含截图的步骤日志。")
        worker = ReplayDaily(vision, directory, replay_args(directory, entries, cancel_file), entries, terminal)
        worker.run()
        if worker.chunk.click is not None:
            raise ReplayDifference(f"当前流程已经结束，历史记录还有「{worker.chunk.click.get('步骤', '')}」等动作。")
    except ReplayGap as error:
        print(f"回放样本不足 · {error}", flush=True)
        return 3
    except ReplayDifference as error:
        print(f"回放流程有变化 · {error}", flush=True)
        return 2
    except RuntimeError as error:
        print(f"回放中止 · {error}", flush=True)
        return 1
    finally:
        if worker and worker.missing:
            print("缺失或无法读取的截图 · " + "、".join(sorted(worker.missing)), flush=True)
    print("回放完成 · 当前流程已通过所录画面的检查。", flush=True)
    return 0
