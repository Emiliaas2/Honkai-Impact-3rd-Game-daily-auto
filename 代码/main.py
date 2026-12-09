"""崩坏3日常工具入口。运行 python main.py --help 查看模式。"""

import argparse
from pathlib import Path
import subprocess
import sys
import time


HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from bh3.automation.daily import (
    Action, BACK, BENEFIT_TABS, BRIDGE, CONFIRM, Daily, ENTER_GAME, EXPEDITION_CLAIM,
    EXPEDITION_OFFSETS, HOME_GOLD_POINT, MAIN, MONTH_LOGIN_TAB, RECYCLE_FIRST, RECYCLE_SUBMIT, TIER_OFFSETS,
    WORK_DISPATCH_CONFIRM,
)
from bh3.automation.steps import FLEET_STEPS, HOME_STEPS, STEP_BY_KEY, check_cancel, selected_steps
from bh3.automation.vision import (
    BENEFIT_CLAIMS, DAILY_REWARD_POINTS, LOGIN_EVENT_CLOSE, MONTH_REWARD_CONFIRM, RECOMMEND_HOME,
    SIGN_REWARD_CONFIRM, TASKS_CATEGORY_POINT, WORK_DISPATCH_CANCEL, Vision, daily_reward_target, login_preview, yellow,
)
from bh3.paths import DEFAULT_FRAMES, DEFAULT_GAME_SETTINGS, DEFAULT_OUTPUT, ENTRY_SCRIPT, FROZEN
from bh3.runtime.game_launch import STARTUP_UNAVAILABLE_EXIT, StartupUnavailable, launch_or_attach
from bh3.runtime.worker import restore_worker_output
from bh3.storage.debug_trace import DebugTrace, LiveTrace
from bh3.windows.win32 import GameWindow, Images, enable_dpi_awareness, pressed, write_preview


# 每张标注图的页面及点击点，用于本地离线验收。
FIXTURES = (
    ("login", "进入游戏", ENTER_GAME), ("sign", "每日签到领取", BENEFIT_CLAIMS["sign"]),
    ("sign_reward", "签到奖励确定", SIGN_REWARD_CONFIRM),
    ("month", "月卡领取 ×60", BENEFIT_CLAIMS["month"]), ("month_reward", "月卡奖励确定", MONTH_REWARD_CONFIRM),
    ("login_event", "关闭登录活动弹窗", LOGIN_EVENT_CLOSE),
    ("bridge", "任务", BRIDGE["任务"]),
    ("tasks", "一键领取", (623, 63)), ("tasks", "主菜单", MAIN),
    ("bridge", "邮件", BRIDGE["邮件"]), ("mail", "一键领取邮件", (606, 345)),
    ("mail", "主菜单", MAIN), ("bridge", "舰团", BRIDGE["舰团"]),
    ("hall", "委托回收", (266, 353)), ("recycle", "委托回收 第一格提交", RECYCLE_SUBMIT),
    ("recycle_confirm", "委托回收 提交委托确认", (429, 298)),
    ("recycle_reward", "委托回收 放入舰团奖励池", (340, 292)),
    ("recycle", "委托回收 返回列表再提交", RECYCLE_SUBMIT),
    ("recycle_confirm", "委托回收 再次提交确认", (429, 298)),
    ("recycle_reward", "委托回收 放入舰团奖励池参考", (340, 292)), ("recycle", "舰团奖池", (636, 123)),
    ("pool", "领取舰团奖池", (485, 344)), ("pool_reward", "奖池奖励确定", CONFIRM),
    ("pool", "返回舰团", BACK), ("hall", "舰团贡献", (499, 353)),
    ("contribution", "检查可领档位", (39, 286)), ("contribution_reward", "贡献奖励确定", CONFIRM),
    ("contribution", "主菜单", MAIN), ("bridge", "家园", BRIDGE["家园"]),
    ("home", "家园金币", HOME_GOLD_POINT), ("home", "远征", (430, 354)),
    ("expedition", "完成远征", EXPEDITION_CLAIM), ("reward_expedition", "远征奖励确定", CONFIRM),
    ("expedition", "一键远征", (616, 353)), ("expedition_dispatch", "远征派遣", (446, 336)),
    ("expedition", "返回家园", BACK), ("home", "打工", (514, 354)),
    ("work", "领取打工奖励", (625, 361)), ("work_reward", "打工奖励确定", CONFIRM),
    ("work", "一键打工", (534, 361)), ("work_dispatch", "确认打工", WORK_DISPATCH_CONFIRM),
    ("work_dispatch_unavailable", "无可派遣打工 取消", WORK_DISPATCH_CANCEL),
    ("work", "返回家园", BACK), ("home", "返回舰桥", BACK),
    ("bridge", "出击", BRIDGE["出击"]), ("recommend", "材料远征", (129, 310)),
    ("materials", "一键减负", (612, 351)), ("reduce_confirm", "确认减负", (340, 281)),
    ("reward_medium", "减负奖励确定", CONFIRM), ("materials", "主菜单", MAIN),
    ("bridge", "任务", BRIDGE["任务"]), ("tasks", "一键领取", (623, 63)),
    ("reward_high", "任务奖励确定", CONFIRM), ("tasks", "每日历练值", DAILY_REWARD_POINTS[0]),
    ("reward_high", "历练奖励确定", CONFIRM), ("tasks", "主菜单", MAIN),
    ("tasks_other", "从作战奖励切换到作战任务", TASKS_CATEGORY_POINT),
    ("recommend_no_material", "推荐页返回舰桥", RECOMMEND_HOME),
)


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--gui", action="store_true", help="打开步骤选择和运行界面")
    modes.add_argument("--gui-admin", action="store_true", help="以管理员权限打开新版界面")
    modes.add_argument("--gui-legacy", action="store_true", help="打开原生 Windows 界面")
    modes.add_argument("--setup-gui", action="store_true", help="把 Qt 界面依赖安装到本项目")
    modes.add_argument("--find-game", action="store_true", help="查找本机的 BH3.exe")
    modes.add_argument("--run", action="store_true", help="运行日常流程并点击游戏窗口")
    modes.add_argument("--debug", action="store_true", help="逐步确认点击，保存截图和步骤日志")
    modes.add_argument("--check-frames", action="store_true", help=f"离线检查 {len(FIXTURES)} 张关键帧")
    modes.add_argument("--preview-frames", type=int, nargs="+", metavar="编号", help="离线导出指定帧的点击预览")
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
    game_window = parser.add_mutually_exclusive_group()
    game_window.add_argument("--launch-game", action="store_true", help="运行前启动 BH3.exe 或连接已打开的游戏")
    game_window.add_argument("--attach-game", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--no-autostart", action="store_true", help="打开图形界面，等待手动开始")
    parser.add_argument("--resume", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--game-settings", type=Path, default=DEFAULT_GAME_SETTINGS, help=argparse.SUPPRESS)
    parser.add_argument("--continue-login", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--wait", type=int, default=6, help="等待你切到游戏窗口的秒数，默认 6")
    parser.add_argument("--frames", type=Path, default=DEFAULT_FRAMES, help="关键帧目录")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="预演图和出错画面的目录")
    args = parser.parse_args()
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
    if args.preview_frames and any(not 1 <= n <= len(FIXTURES) for n in args.preview_frames):
        parser.error(f"--preview-frames 的编号须在 1 到 {len(FIXTURES)} 之间")
    if args.template and not args.inspect_frame:
        parser.error("--template 须和 --inspect-frame 一起使用")
    if (args.launch_game or args.attach_game) and not (args.run or args.debug):
        parser.error("--launch-game 或 --attach-game 须和 --run 或 --debug 一起使用")
    if args.resume and (not (args.run or args.debug) or args.steps is None):
        parser.error("--resume 须指定运行模式和剩余任务")
    return args


def preview_action(vision, image, selection=None):
    if vision.page(image, "recommend_no_material"):
        return Action("推荐页无材料远征，返回舰桥", RECOMMEND_HOME)
    if vision.page(image, "login_event"):
        return Action("关闭登录活动弹窗", LOGIN_EVENT_CLOSE)
    if vision.page(image, "sign_reward"):
        if selection is not None and "sign" not in selection:
            return Action("当前为签到奖励弹窗，签到项目未勾选")
        return Action("签到奖励已发放，点击确定", SIGN_REWARD_CONFIRM)
    if vision.page(image, "month_reward"):
        if selection is not None and "month" not in selection:
            return Action("当前为月卡奖励弹窗，月卡领取未勾选")
        return Action("月卡水晶 ×60，点击确定", MONTH_REWARD_CONFIRM)
    if vision.page(image, "bridge"):
        entry = "舰团"
        if selection is not None:
            if "early_tasks" in selection:
                entry = "任务"
            elif selection & FLEET_STEPS:
                entry = "舰团"
            elif selection & HOME_STEPS:
                entry = "家园"
            elif "material_sweep" in selection:
                entry = "出击"
            elif "daily_rewards" in selection:
                entry = "任务"
            else:
                return Action("当前已在舰桥，本轮未经过登录福利页。")
        return Action(f"舰桥已匹配，所选流程下一步为{entry}", BRIDGE[entry])
    if selection and "commissions" in selection and vision.page(image, "recycle"):
        if vision.has(image, "recycle_first_card") and not vision.has(image, "recycle_first_selected"):
            return Action("选中第一个回收材料", RECYCLE_FIRST)
        if (vision.has(image, "recycle_first_selected") and vision.has(image, "recycle_submit")
                and yellow(image, RECYCLE_SUBMIT)):
            return Action("打开回收委托确认", RECYCLE_SUBMIT)
        return Action("第一个回收材料当前不可提交")
    for page in BENEFIT_TABS:
        if vision.page(image, page):
            label = STEP_BY_KEY[page].label
            has_back = yellow(image, BACK)
            if page == "sign" and not has_back:
                next_month = selection is not None and "month" in selection and vision.has(image, "month_login_tab")
                if selection is not None and "sign" not in selection:
                    if next_month:
                        return Action("切换到月卡福利", MONTH_LOGIN_TAB)
                    return Action("当前为登录签到弹窗，签到项目未勾选")
                state = vision.benefit_state(image, page)
                if state == "claim":
                    return Action("登录签到可领取", BENEFIT_CLAIMS[page])
                if state == "done":
                    if next_month:
                        return Action("暂无可领签到，切换月卡", MONTH_LOGIN_TAB)
                    return Action("登录签到暂无可领奖励")
                return Action("登录签到按钮状态待识别")
            # 实时预演遵循勾选项和签到优先的顺序，离线诊断只描述当前页。
            if selection is not None and page == "month" and has_back and "sign" in selection:
                return Action("先切换到每日签到", BENEFIT_TABS["sign"])
            if selection is not None and page not in selection:
                if page == "sign" and "month" in selection:
                    return Action("切换到月卡福利", BENEFIT_TABS["month"])
                if has_back:
                    return Action("关闭登录福利页", BACK)
                return Action(label + "未勾选")
            state = vision.benefit_state(image, page)
            if state == "claim":
                return Action("月卡领取 ×60" if page == "month" else label + "可领取", BENEFIT_CLAIMS[page])
            if state is None:
                return Action(label + "按钮状态待识别")
            if page == "sign" and (selection is None or "month" in selection):
                return Action("暂无可领签到，切换月卡", BENEFIT_TABS["month"])
            if state == "inactive":
                return Action("未识别到有效月卡", BACK if has_back else None)
            return Action(label + "暂无可领奖励", BACK if has_back else None)
    for page, label, point in (
        ("login", "进入游戏", ENTER_GAME),
        ("mail", "邮件一键领取入口待实测", (606, 345)),
        ("recycle_confirm", "提交委托确认", (429, 298)),
        ("recycle_reward", "放入舰团奖励池", (340, 292)),
        ("hall", "舰团大厅：委托回收", (266, 353)),
        ("recycle", "打开舰团奖池", (636, 123)),
        ("pool", "检查舰团奖池", (485, 344) if vision.has(image, "pool_claim") else BACK),
        ("pool_reward", "舰团奖池奖励确定", CONFIRM),
        ("contribution_reward", "舰团贡献奖励确定", CONFIRM),
        ("reward_expedition", "远征奖励确定", CONFIRM),
        ("expedition_dispatch", "远征派遣确认", (446, 336)),
        ("work_reward", "打工奖励确定", CONFIRM),
        ("work_dispatch_unavailable", "无可派遣打工，取消并返回舰桥", WORK_DISPATCH_CANCEL),
        ("work_dispatch", "打工派遣确认", WORK_DISPATCH_CONFIRM),
        ("reduce_confirm", "日常减负确认", (340, 281)),
        ("reward_medium", "材料减负奖励确定", CONFIRM),
        ("reward_high", "任务奖励确定", CONFIRM),
        ("home", "检查家园金币", HOME_GOLD_POINT if vision.has(image, "gold") else (430, 354)),
        ("work", "检查打工奖励", (625, 361) if vision.has(image, "work_claim") else BACK),
        ("recommend", "推荐页材料远征", (129, 310)),
        ("materials", "材料活动", (612, 351) if vision.has(image, "reduce_button") else MAIN),
    ):
        if vision.page(image, page):
            return Action(label, point)
    if vision.page(image, "contribution"):
        for offset in TIER_OFFSETS:
            if vision.has(image, "tier_reached", dy=offset) and not vision.has(image, "tier_done", dy=offset):
                return Action("舰团贡献可领档位", (39, 286 + offset))
        return Action("舰团贡献暂无可领档位", MAIN)
    if vision.page(image, "tasks"):
        if vision.has(image, "tasks_claim"):
            return Action("作战任务一键领取", (623, 63))
        point = daily_reward_target(image)
        if point is not None:
            return Action("每日历练值奖励", point)
        return Action("作战任务主菜单", MAIN)
    point = vision.task_tab_target(image)
    if point is not None:
        return Action("切换到作战任务", point)
    if vision.page(image, "expedition"):
        for offset in EXPEDITION_OFFSETS:
            if vision.has(image, "expedition_claim", dy=offset):
                return Action("领取已完成远征", (EXPEDITION_CLAIM[0], EXPEDITION_CLAIM[1] + offset))
        return Action("远征列表", (616, 353) if vision.has(image, "expedition_new") else BACK)
    return Action("当前画面未匹配。请核对窗口和页面。")


def offline(args, vision):
    failed = []
    numbers = args.preview_frames or range(1, len(FIXTURES) + 1)
    if args.preview_frames:
        args.output.mkdir(parents=True, exist_ok=True)
    for number in numbers:
        expected, label, point = FIXTURES[number - 1]
        image = vision.read(number)
        if not vision.page(image, expected):
            failed.append(number)
            print(f"{number:02d} 未识别 {expected}")
        elif args.preview_frames:
            write_preview(args.output / f"{number:02d} {label}.png", image, point)
    if failed:
        raise RuntimeError("关键帧识别未通过：" + ", ".join(f"{n:02d}" for n in failed))
    print(f"已验证 {len(numbers)} 张关键帧。")
    if args.preview_frames:
        print(f"点击预览图：{args.output}")


def inspect_frame(args, vision):
    image = Images.from_file(args.inspect_frame.resolve(), None)
    action = preview_action(vision, image)
    print(f"页面判断：{action.label}")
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
    connect_game = args.launch_game or args.attach_game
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
            trace.record("开始", "连接崩坏3" if connect_game else "切换到游戏窗口")
            keys = selected_steps(args)
            trace.record("本轮计划", "剩余任务" if args.resume else "本轮任务",
                         模式="debug" if args.debug else "run", 任务=[key for key in STEP_BY_KEY if key in keys],
                         委托上限=args.commissions or 1)
            if isinstance(trace, DebugTrace) and args.record_dir is None:
                print(f"{kind}记录：{trace.directory}", flush=True)
        if connect_game:
            window = launch_or_attach(args.game_settings, check_start, report,
                                      timeout=8 if args.attach_game else 90, existing_only=args.attach_game)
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
            instance.stage = "检查 Windows 输入权限"
            window.require_input_access()
            if trace:
                trace.record("游戏窗口", "已连接崩坏3", 窗口句柄=window.handle, 进程号=window.pid)
            instance.run()
            if trace:
                trace.record("完成", instance.stage)
        else:
            image = instance.read()
            action = preview_action(vision, image, selected_steps(args))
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
            event = "启动退出" if isinstance(error, StartupUnavailable) else "中止"
            trace.record(event, stage, instance.last if instance else None,
                         原因=str(error) or "键盘中断")
            location = "" if args.no_history else f"，{kind}记录：{trace.directory}"
            print(f"停在步骤「{stage}」{location}", file=sys.stderr)
        elif not args.no_history and instance is not None and instance.last is not None:
            args.output.mkdir(parents=True, exist_ok=True)
            path = args.output / (time.strftime("%Y%m%d-%H%M%S") + " 中止.png")
            write_preview(path, instance.last)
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
                if args.no_autostart:
                    child_args.append("--no-autostart")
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
                          settings_file=args.game_settings, no_history=args.no_history,
                          auto_start=not args.no_autostart)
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
    except StartupUnavailable as error:
        print(error, file=sys.stderr)
        return STARTUP_UNAVAILABLE_EXIT
    except (RuntimeError, OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("已中止。", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
