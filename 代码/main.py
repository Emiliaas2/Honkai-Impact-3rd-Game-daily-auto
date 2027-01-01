"""崩坏3日常工具入口。运行 python main.py --help 查看模式。"""

import argparse
from pathlib import Path
import subprocess
import sys
import time


HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from bh3.automation.arena import BOSSES, CONFIRM_RESULT, DISMISS_UNLOCK, SWEEP
from bh3.automation.arena_vision import arena_page, arena_result, arena_unlock
from bh3.automation.daily import Daily
from bh3.automation.preview import preview_action
from bh3.automation.regression import TASK_BY_FRAME, check_samples, sample_action
from bh3.automation.targets import (
    BACK, BRIDGE, CONFIRM, ENTER_GAME, EXPEDITION_CLAIM, HOME_GOLD_POINT, MAIN, RECYCLE_SUBMIT,
    SHOP_CONFIRM, SHOP_FREE, SHOP_GIFTS, SHOP_PERIOD, WORK_DISPATCH_CONFIRM,
)
from bh3.automation.steps import STEP_BY_KEY, check_cancel, selected_steps
from bh3.automation.vision import (
    BENEFIT_CLAIMS, DAILY_REWARD_POINTS, LOGIN_EVENT_CLOSE, MONTH_REWARD_CONFIRM, RECOMMEND_HOME,
    RECOMMEND_MATERIAL_POINT, SIGN_REWARD_CONFIRM, SORTIE_MATERIAL_POINT, TASKS_CATEGORY_POINT,
    MONTH_BONUS_CLAIM, WEEKLY_SETTLEMENT_CLOSE, WORK_DISPATCH_CANCEL, Vision, frame_key, login_preview,
)
from bh3.paths import DEFAULT_FRAMES, DEFAULT_GAME_SETTINGS, DEFAULT_OUTPUT, ENTRY_SCRIPT, FROZEN
from bh3.runtime.worker import restore_worker_output
from bh3.storage.debug_trace import DebugTrace, LiveTrace
from bh3.storage.run_history import latest_progress, marker_token, select_run
from bh3.storage.weekly_reward import FLEET_STATE, SHOP_STATE, claimed, reward_week
from bh3.windows.game_lock import GameBusy, exclusive_game
from bh3.windows.win32 import GameWindow, Images, enable_dpi_awareness, pressed, write_preview


# 每张标注图的页面及点击点，用于本地离线验收。
FIXTURES = {
    1: ("login", "进入游戏", ENTER_GAME),
    2: ("sign", "每日签到领取", BENEFIT_CLAIMS["sign"]),
    3: ("sign_reward", "签到奖励确定", SIGN_REWARD_CONFIRM),
    4: ("sign", "已签到返回", BACK),
    5: ("month", "月卡领取 ×60", BENEFIT_CLAIMS["month"]),
    6: ("month_reward", "月卡奖励确定", MONTH_REWARD_CONFIRM),
    "06a": ("month_bonus", "月卡累计15天领取500水晶", MONTH_BONUS_CLAIM),
    "06b": ("month_bonus_reward", "月卡累计奖励确定", MONTH_REWARD_CONFIRM),
    7: ("month", "月卡已领取返回", BACK),
    8: ("weekly_settlement", "关闭超弦空间结算", WEEKLY_SETTLEMENT_CLOSE),
    "08a": ("weekly_settlement", "关闭三项奖励的超弦空间结算", WEEKLY_SETTLEMENT_CLOSE),
    9: ("login_event", "关闭登录活动弹窗", LOGIN_EVENT_CLOSE),
    10: ("bridge", "任务", BRIDGE["任务"]),
    11: ("tasks_other", "从作战奖励切换到作战任务", TASKS_CATEGORY_POINT),
    12: ("tasks", "一键领取", (623, 63)),
    13: ("tasks", "主菜单", MAIN),
    "13a": ("shop_entry", "舰桥 商城", BRIDGE["商城"]),
    "13b": ("shop_hot", "商城 礼包", SHOP_GIFTS),
    "13c": ("shop_gifts", "商城 周期", SHOP_PERIOD),
    "13d": ("shop_free", "吼姆秘宝 免费", SHOP_FREE),
    "13e": ("shop_confirm", "吼姆秘宝 确认免费领取", SHOP_CONFIRM),
    "13f": ("shop_reward", "吼姆秘宝奖励确定", CONFIRM),
    "13g": ("shop_period", "商城领奖后返回舰桥", MAIN),
    14: ("bridge", "舰团", BRIDGE["舰团"]),
    15: ("hall", "委托回收", (266, 353)),
    16: ("recycle", "委托回收 第一格提交", RECYCLE_SUBMIT),
    17: ("recycle_confirm", "委托回收 提交委托确认", (429, 298)),
    18: ("recycle_reward", "委托回收 放入舰团奖励池", (340, 292)),
    19: ("recycle", "委托剩余次数", None),
    20: ("recycle", "委托回收 返回列表再提交", RECYCLE_SUBMIT),
    21: ("recycle_confirm", "委托回收 再次提交确认", (429, 298)),
    22: ("recycle_reward", "委托回收 放入舰团奖励池参考", (340, 292)),
    23: ("recycle", "舰团奖池", (636, 123)),
    24: ("pool", "领取舰团奖池", (485, 344)),
    25: ("pool_reward", "奖池奖励确定", CONFIRM),
    26: ("pool", "返回舰团", BACK),
    27: ("hall", "舰团贡献", (499, 353)),
    28: ("contribution", "检查可领档位", (39, 286)),
    "28a": ("contribution", "领取舰团贡献 5000 档水晶", (39, 107)),
    29: ("contribution_reward", "贡献奖励确定", CONFIRM),
    30: ("contribution", "主菜单", MAIN),
    31: ("contribution", "贡献领取完毕", MAIN),
    32: ("bridge", "家园", BRIDGE["家园"]),
    33: ("home", "家园金币", HOME_GOLD_POINT),
    34: ("home", "满仓金币", HOME_GOLD_POINT),
    35: ("home", "远征", (430, 354)),
    36: ("expedition", "完成远征", EXPEDITION_CLAIM),
    37: ("reward_expedition", "远征奖励确定", CONFIRM),
    38: ("expedition", "一键远征", (616, 353)),
    39: ("expedition", "开始远征与一键远征", (616, 353)),
    40: ("expedition_dispatch", "远征派遣", (446, 336)),
    "40a": ("expedition_dispatch", "确认远征派遣", (446, 336)),
    41: ("expedition", "返回家园", BACK),
    42: ("expedition", "远征中，返回家园", BACK),
    "42a": ("expedition", "等待远征成功提示消失", None),
    43: ("home", "打工", (514, 354)),
    44: ("work", "领取打工奖励", (625, 361)),
    45: ("work_reward", "打工奖励确定", CONFIRM),
    46: ("work", "一键打工", (534, 361)),
    47: ("work", "一键打工入口", (534, 361)),
    48: ("work_dispatch", "确认打工", WORK_DISPATCH_CONFIRM),
    49: ("work_dispatch", "确认派遣打工", WORK_DISPATCH_CONFIRM),
    50: ("work_dispatch_unavailable", "无可派遣打工 取消", WORK_DISPATCH_CANCEL),
    51: ("work", "打工取消后返回", BACK),
    52: ("work_success", "等待派遣成功提示消失", None),
    53: ("work", "派遣后返回家园", BACK),
    54: ("home", "返回舰桥", BACK),
    55: ("bridge", "出击", BRIDGE["出击"]),
    56: ("recommend", "记忆战场中间入口", (339, 297)),
    57: ("recommend", "记忆战场右侧入口", (550, 297)),
    "57a": ("recommend", "推荐页无战场，切换到挑战", (387, 56)),
    "57b": ("challenge", "挑战页记忆战场", (237, 205)),
    58: (arena_page, "第一位首领", SWEEP),
    59: (arena_result, "战场结算确定", CONFIRM_RESULT),
    60: (arena_page, "第一位首领继续减负", SWEEP),
    "60a": (arena_page, "第一位首领最后一次减负", SWEEP),
    61: (arena_unlock, "关闭难度开启提示", DISMISS_UNLOCK),
    "61a": (arena_page, "首领达到上限，选择第二位首领", BOSSES[1]),
    "61b": (arena_page, "选择已有进度的第二位首领", BOSSES[1]),
    62: (arena_page, "第二位首领", SWEEP),
    "62a": (arena_page, "今日减负完成，返回舰桥", MAIN),
    63: (arena_page, "第三位首领", SWEEP),
    "63a": (arena_page, "第三位首领最后一次减负", SWEEP),
    "63b": (arena_page, "第三位首领达到上限，切回第二位", BOSSES[1]),
    64: (arena_page, "战场减负完成", MAIN),
    65: ("recommend", "材料远征", RECOMMEND_MATERIAL_POINT),
    66: ("recommend_no_material", "推荐页返回舰桥", RECOMMEND_HOME),
    67: ("sortie_material_entry", "出击页材料远征", SORTIE_MATERIAL_POINT),
    68: ("materials", "一键减负", (612, 351)),
    69: ("materials", "减负前次数", (612, 351)),
    70: ("reduce_confirm", "确认减负", (340, 281)),
    71: ("reward_medium", "减负奖励确定", CONFIRM),
    72: ("materials", "主菜单", MAIN),
    73: ("materials", "减负后次数耗尽", MAIN),
    74: ("bridge", "任务", BRIDGE["任务"]),
    75: ("tasks", "一键领取", (623, 63)),
    76: ("reward_high", "任务奖励确定", CONFIRM),
    77: ("tasks", "每日历练值", DAILY_REWARD_POINTS[0]),
    78: ("reward_high", "历练奖励确定", CONFIRM),
    79: ("tasks", "主菜单", MAIN),
    80: ("tasks", "历练值全部领完", MAIN),
    81: ("tasks", "历练值已达成", MAIN),
    82: ("bridge", "邮件", BRIDGE["邮件"]),
    83: ("mail", "一键领取邮件", (606, 345)),
    84: ("mail", "主菜单", MAIN),
}


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--gui", action="store_true", help="打开步骤选择和运行界面")
    modes.add_argument("--check-update", action="store_true", help="打开安装版界面并立即检查 GitHub 正式版")
    modes.add_argument("--gui-admin", action="store_true", help="以管理员权限打开新版界面")
    modes.add_argument("--gui-legacy", action="store_true", help="打开原生 Windows 界面")
    modes.add_argument("--setup-gui", action="store_true", help="把 Qt 界面依赖安装到本项目")
    modes.add_argument("--find-game", action="store_true", help="查找本机的 BH3.exe")
    modes.add_argument("--run", action="store_true", help="运行日常流程并点击游戏窗口")
    modes.add_argument("--debug", action="store_true", help="逐步确认点击，保存截图和步骤日志")
    modes.add_argument("--check-frames", action="store_true", help=f"离线检查 {len(FIXTURES)} 张关键帧")
    modes.add_argument("--preview-frames", type=frame_key, nargs="+", metavar="编号", help="离线导出指定帧的点击预览")
    modes.add_argument("--inspect-frame", type=Path, metavar="图片", help="离线查看截图的模板匹配分数")
    modes.add_argument("--replay-run", type=Path, metavar="记录目录", help="用保存的运行记录离线回放当前流程")
    parser.add_argument("--template", help="诊断时指定一个 vision.py 中的模板名称")
    parser.add_argument("--spend", action="store_true", help="启用资源消耗步骤，自动运行时直接确认，单步调试时按 F8 确认")
    parser.add_argument("--commissions", type=int, default=0, help="最多打开几次委托回收确认，默认 0")
    parser.add_argument("--early-tasks", action="store_true", help="启用开场的体力领取（作战任务一键领取）")
    parser.add_argument("--steps", nargs="+", choices=STEP_BY_KEY, metavar="步骤", help="仅执行指定步骤")
    parser.add_argument("--cancel-file", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--monitor", action="store_true", help=argparse.SUPPRESS)
    history = parser.add_mutually_exclusive_group()
    history.add_argument("--no-history", action="store_true", help="只显示本轮实时状态，不保存运行日志和截图")
    history.add_argument("--save-history", action="store_false", dest="no_history", help="启用运行记录保存")
    parser.set_defaults(no_history=None)
    parser.add_argument("--record-dir", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--live-events", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--launch-game", action="store_true", help="运行前启动 BH3.exe 或连接已打开的游戏")
    parser.add_argument("--resume-source", help=argparse.SUPPRESS)
    parser.add_argument("--resume", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--game-settings", type=Path, default=DEFAULT_GAME_SETTINGS, help=argparse.SUPPRESS)
    parser.add_argument("--continue-login", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--wait", type=int, default=6, help="等待你切到游戏窗口的秒数，默认 6")
    parser.add_argument("--frames", type=Path, default=DEFAULT_FRAMES, help="关键帧目录")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="预演图和出错画面的目录")
    args = parser.parse_args()
    if args.check_update:
        args.gui = True
    if FROZEN and len(sys.argv) == 1:
        args.gui = True
    if not 0 <= args.commissions <= 8:
        parser.error("--commissions 必须在 0 到 8 之间")
    if args.steps is not None:
        if args.spend or args.early_tasks:
            parser.error("--steps 已指定执行范围，不与 --spend 或 --early-tasks 同用")
        if "commissions" in args.steps:
            args.commissions = args.commissions or 1
        elif args.commissions:
            parser.error("设置委托次数时，--steps 须包含 commissions")
    elif args.commissions and not args.spend:
        parser.error("设置委托次数时，须选 commissions 或加 --spend")
    if args.wait < 1 or args.wait > 60:
        parser.error("--wait 须在 1 到 60 秒之间")
    if args.preview_frames and any(n not in FIXTURES for n in args.preview_frames):
        unknown = "、".join(str(n) for n in args.preview_frames if n not in FIXTURES)
        parser.error(f"--preview-frames 未收录的关键帧编号：{unknown}")
    if args.template and not args.inspect_frame:
        parser.error("--template 须和 --inspect-frame 一起使用")
    if args.launch_game and not (args.run or args.debug):
        parser.error("--launch-game 须和 --run 或 --debug 一起使用")
    if args.resume and (not (args.run or args.debug) or args.steps is None):
        parser.error("--resume 须指定运行模式和剩余任务")
    return args


def offline(args, vision):
    failed = []
    numbers = args.preview_frames or list(FIXTURES)
    if args.preview_frames:
        args.output.mkdir(parents=True, exist_ok=True)
    for number in numbers:
        expected, label, point = FIXTURES[number]
        image = vision.read(number)
        matched = expected(image) if callable(expected) else vision.page(image, expected)
        if not matched:
            failed.append(number)
            print(f"{str(number).zfill(2)} 未识别 {label}")
        elif args.preview_frames:
            write_preview(args.output / f"{str(number).zfill(2)} {label}.png", image, point)
        elif number in TASK_BY_FRAME:
            action = sample_action(vision, image, number)
            if action.point != point:
                failed.append(number)
                print(f"{str(number).zfill(2)} 预期「{label}」{point}，实际「{action.label}」{action.point}")
    if args.check_frames:
        for number in check_samples(vision):
            print(f"{str(number).zfill(2)} 状态或读数未通过 {FIXTURES[number][1]}")
            if number not in failed:
                failed.append(number)
    if failed:
        raise RuntimeError("关键帧识别未通过：" + ", ".join(str(n).zfill(2) for n in failed))
    detail = f"，其中 {len(TASK_BY_FRAME)} 张已核对下一步操作" if args.check_frames else ""
    print(f"已验证 {len(numbers)} 张关键帧{detail}")
    if args.preview_frames:
        print(f"点击预览图：{args.output}")


def inspect_frame(args, vision):
    image = Images.from_file(args.inspect_frame.resolve(), None)
    action = preview_action(vision, image)
    print(f"页面判断：{action.label}")
    if args.template == "reduce_button" and vision.page(image, "materials"):
        print(f"一键减负入口：{'已识别' if vision.reduce_available(image) else '未识别'}")
    if args.template and args.template not in vision.patterns:
        raise ValueError(f"找不到模板 {args.template}")
    candidates = []
    for name, pattern in vision.patterns.items():
        if args.template is None or args.template == name:
            error = pattern.error(image)
            candidates.append((error / pattern.limit, name, error, pattern.limit))
    print("模板                   平均颜色差 / 上限")
    for _, name, error, limit in sorted(candidates)[:10]:
        print(f"{name:22s} {error:6.2f} / {limit}")


def interact(args, vision):
    kind = "调试" if args.debug else "运行"
    trace = None
    if args.no_history:
        if args.live_events:
            trace = LiveTrace()
    elif args.debug or args.monitor or args.record_dir is not None:
        trace = DebugTrace(args.output, kind=kind, directory=args.record_dir)
    instance = None

    def check_start():
        check_cancel(args)
        if pressed(0x1B):
            raise RuntimeError("已按 Esc 中止。")
        return False

    def report(message):
        print(message, flush=True)
        if trace:
            trace.record("启动状态", message)

    try:
        if trace and (args.run or args.debug):
            trace.record("开始", "连接崩坏3" if args.launch_game else "切换到游戏窗口")
            keys = selected_steps(args)
            trace.record("本轮计划", "剩余任务" if args.resume else "本轮任务",
                         模式="debug" if args.debug else "run", 任务=[key for key in STEP_BY_KEY if key in keys],
                         委托上限=args.commissions or 1)
            if isinstance(trace, DebugTrace) and args.record_dir is None:
                print(f"{kind}记录：{trace.directory}", flush=True)
        if args.launch_game:
            from bh3.runtime.game_launch import launch_or_attach

            window = launch_or_attach(args.game_settings, check_start, report)
            report("已连接崩坏3窗口，正在识别当前页面。")
        else:
            print(f"{args.wait} 秒内切到崩坏3窗口，Esc 可中止。", flush=True)
            deadline = time.monotonic() + args.wait
            while time.monotonic() < deadline:
                check_start()
                time.sleep(0.1)
            window = GameWindow()
        instance = Daily(vision, window, args.output, args, trace)
        if args.run or args.debug:
            instance.stage = "检查游戏是否正在执行任务"
            with exclusive_game(window.pid):
                instance.stage = "检查 Windows 输入权限"
                window.require_input_access()
                check_start()
                directory = trace.directory if isinstance(trace, DebugTrace) else None
                # GUI 核对后可能还有别的窗口先完成了任务。旧记录没有来源文件，
                # 此时回查须排除本进程刚写入的计划。
                source = getattr(args, "resume_source", None)
                if source is not None:
                    previous = latest_progress(args.output, exclude=directory)
                    if not source or previous.token != source:
                        raise GameBusy("续跑记录已变化，未执行任务。请核对最新记录。")
                    if previous.source and (previous.mode != ("debug" if args.debug else "run")
                                            or set(previous.remaining) != selected_steps(args)
                                            or ("commissions" in args.steps
                                                and previous.selection.commissions != args.commissions)):
                        raise GameBusy("续跑任务已变化，未执行任务。请核对最新记录。")
                live = args.no_history and args.live_events
                select_run(args.output, directory, live=live)
                if trace:
                    identity = {"续跑标识": marker_token(args.output)} if live else {}
                    trace.record("游戏窗口", "已连接崩坏3", 窗口句柄=window.handle, 进程号=window.pid, **identity)
                instance.run()
                if trace:
                    trace.record("完成", instance.stage)
                if args.run:
                    instance.close_after_full_run()
        else:
            image = instance.read()
            keys = selected_steps(args)
            week = reward_week()
            action = preview_action(vision, image, keys,
                                    shop_claimed="shop_reward" in keys and claimed(week, SHOP_STATE),
                                    fleet_claimed="fleet_contribution" in keys and claimed(week, FLEET_STATE))
            if vision.page(image, "login"):
                image = instance.last = login_preview(image)
            print(action.label)
            if trace:
                trace.record("预演", action.label, image, action.point)
            elif not args.no_history:
                args.output.mkdir(parents=True, exist_ok=True)
                path = args.output / "当前界面预演.png"
                write_preview(path, image, action.point)
                print(f"预演图：{path}")
    except (RuntimeError, OSError, KeyboardInterrupt) as error:
        if trace:
            stage = instance.stage if instance is not None else "绑定游戏窗口"
            if isinstance(error, GameBusy):
                trace.record("运行冲突", stage)
            trace.record("中止", stage, instance.record_frame(instance.last) if instance else None,
                         原因=str(error) or "键盘中断")
            location = "" if args.no_history else f"，{kind}记录：{trace.directory}"
            print(f"停在步骤「{stage}」{location}", file=sys.stderr)
        elif not args.no_history and instance is not None and instance.last is not None:
            args.output.mkdir(parents=True, exist_ok=True)
            path = args.output / (time.strftime("%Y%m%d-%H%M%S") + " 中止.png")
            write_preview(path, instance.record_frame(instance.last))
            print(f"停在步骤「{instance.stage}」，保存最后截图：{path}", file=sys.stderr)
        raise


def main():
    restore_worker_output()
    args = arguments()
    try:
        if args.find_game:
            from bh3.windows.find_game import main as find_game_main

            return find_game_main([])
        if args.setup_gui:
            return subprocess.call([
                sys.executable, "-B", "-m", "pip", "install", "--only-binary=:all:",
                "--target", str(HERE / ".gui-deps"), "--upgrade",
                "-r", str(HERE / "requirements-gui.txt"),
            ])
        if args.gui_admin:
            from bh3.windows.win_access import AdminLaunchCancelled, process_access, reopen_gui_as_admin

            access = process_access()
            if access is None or access.level < 0x3000:
                child_args = ["--gui", "--output", str(args.output.resolve()),
                              "--game-settings", str(args.game_settings.resolve())]
                if args.no_history is not None:
                    child_args.append("--no-history" if args.no_history else "--save-history")
                if args.steps:
                    child_args.extend(("--steps", *args.steps))
                if args.commissions:
                    child_args.extend(("--commissions", str(args.commissions)))
                try:
                    reopen_gui_as_admin(None, ENTRY_SCRIPT, child_args)
                except AdminLaunchCancelled:
                    pass
                return 0
        if args.gui or args.gui_admin:
            qt_deps = HERE / ".gui-deps"
            if qt_deps.is_dir():
                sys.path.insert(0, str(qt_deps))
            try:
                from bh3.desktop.qt_gui import launch
            except ModuleNotFoundError as error:
                if error.name != "PySide6":
                    raise
                print("启动新版界面需要 PySide6。请运行 setup-gui.cmd 安装项目依赖，或用 --gui-legacy 打开原界面。",
                      file=sys.stderr)
                return 1
            return launch(steps=args.steps, commissions=args.commissions, output=args.output,
                          settings_file=args.game_settings, no_history=args.no_history, check_update=args.check_update)
        if args.gui_legacy:
            from bh3.desktop.gui import launch

            return launch()
        if args.no_history is None:
            args.no_history = FROZEN
        elif not args.no_history and args.run:
            args.monitor = True
        enable_dpi_awareness()
        with Images():
            vision = Vision(args.frames)
            if args.inspect_frame:
                inspect_frame(args, vision)
            elif args.check_frames or args.preview_frames:
                offline(args, vision)
            elif args.replay_run:
                from bh3.automation.replay import replay_run

                return replay_run(vision, args.replay_run, args.cancel_file)
            else:
                interact(args, vision)
        return 0
    except (RuntimeError, OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("已中止。", file=sys.stderr)
        return 1


if __name__ == "__main__":
    if FROZEN:
        # 主窗口和执行子进程各持有一份共享句柄，最后一个进程退出后才允许安装。
        from bh3.updates.client import hold_installation

        try:
            installation_lock = hold_installation()
        except OSError as error:
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, f"正在更新或无法访问运行目录，请稍后重试。\n{error}",
                                             "崩坏3日常清理", 0x30)
            sys.exit(1)
    sys.exit(main())
