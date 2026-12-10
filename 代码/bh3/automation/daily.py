"""按屏幕状态执行日常，并在每一步点击后验证状态。"""

from dataclasses import dataclass
from random import uniform
import time

from bh3.windows.win32 import PointerNotReady, PromptKeys, WIDTH, WindowNotReady, pressed, write_preview

from .expedition import read_expedition
from .steps import FLEET_STEPS, HOME_STEPS, STEP_BY_KEY, check_cancel, selected_steps
from .vision import (
    BENEFIT_CLAIMS, LOGIN_EVENT_CLOSE, MONTH_REWARD_CONFIRM, RECOMMEND_HOME, RECOMMEND_MATERIAL_POINT,
    REWARD_CONFIRM, SIGN_REWARD_CONFIRM, SORTIE_MATERIAL_POINT, WORK_DISPATCH_CANCEL,
    daily_reward_available, daily_reward_target, login_preview, yellow,
)


BACK = (31, 18)
MAIN = (122, 18)
ENTER_GAME = (340, 283)
CONFIRM = REWARD_CONFIRM
WORK_DISPATCH_CONFIRM = (433, 329)
BENEFIT_TABS = {"sign": (46, 62), "month": (46, 143)}
MONTH_LOGIN_TAB = (46, 102)
BENEFIT_TIMEOUT = 18
LOGIN_TIMEOUT = 300
BRIDGE = {"任务": (34, 63), "邮件": (54, 169), "舰团": (458, 347), "家园": (573, 347), "出击": (626, 179)}
HOME_GOLD_POINT = (190, 75)  # 30 号关键帧标记的中心。
RECYCLE_FIRST = (69, 123)
RECYCLE_SUBMIT = (503, 345)
TIER_OFFSETS = (-179, -119, -59, 0, 59)
EXPEDITION_OFFSETS = (0, 67, 134, 201)
EXPEDITION_CLAIM = (501, 132)
LEFT_MOUSE = 0x01
F7, F8, F9, ESC = 0x76, 0x77, 0x78, 0x1B
RESUME_MAIN_PAGES = ("tasks", "tasks_other", "hall", "recycle", "pool", "contribution", "expedition", "materials")


@dataclass(frozen=True)
class Action:
    label: str
    point: tuple[int, int] | None = None


def changed_text(before, after, box):
    """检验读数文字的像素结构是否变化，适用于固定背景的数字区域。"""
    x, y, w, h = box
    changes = 0
    for row in range(y, y + h):
        for column in range(x, x + w):
            i = (row * WIDTH + column) * 3
            old = min(before[i:i + 3]) > 170
            new = min(after[i:i + 3]) > 170
            changes += old != new
    return changes >= 12


class Daily:
    def __init__(self, vision, window, output, args, trace=None):
        self.v = vision
        self.window = window
        self.output = output
        self.args = args
        self.selected = selected_steps(args)
        self.trace = trace
        self.single_step = getattr(args, "debug", False)
        self.last = None
        self.stage = "启动"
        self.current_step = None
        self.step_reported = False
        self.resource_attempted = False
        self.paused_seconds = 0.0

    def guard(self, page, pattern=None, point=None):
        return lambda frame: self.v.page(frame, page) and (
            pattern is None or self.v.has(frame, pattern)
        ) and (point is None or yellow(frame, point))

    def check_stop(self):
        check_cancel(self.args)
        if pressed(ESC):
            raise RuntimeError("已按 Esc 中止。")

    def running_time(self):
        return time.monotonic() - self.paused_seconds

    def wait_for_game_window(self, error, *, waiting_for_key=False):
        started = time.monotonic()
        print(f"已暂停 · {self.stage} · 请切回崩坏3窗口。", flush=True)
        if self.trace:
            self.trace.record("运行暂停", self.stage, 原因=str(error))
        while True:
            self.check_stop()
            try:
                self.window.checked_bounds()
            except WindowNotReady:
                pass
            else:
                if not pressed(LEFT_MOUSE):
                    break
            time.sleep(0.15)
        elapsed = time.monotonic() - started
        self.paused_seconds += elapsed
        if self.trace:
            self.trace.record("恢复运行", self.stage, 暂停毫秒=round(elapsed * 1000), 等待确认=waiting_for_key)
        print(f"已恢复 · {self.stage}", flush=True)

    def read(self, *, remember=True):
        self.check_stop()
        frame = self.window.capture()
        if remember:
            self.last = frame
        return frame

    def wait(self, label, *conditions, timeout=10, stable_for=0, during_login=False):
        self.stage = label
        if self.trace:
            self.trace.record("等待界面", label)
        since = self.running_time()
        deadline = since + timeout
        previous = None
        while self.running_time() < deadline:
            try:
                frame = self.read(remember=not during_login)
            except WindowNotReady as error:
                self.wait_for_game_window(error)
                previous = None
                continue
            current = next((i for i, check in enumerate(conditions) if check(frame)), None)
            now = self.running_time()
            if current != previous:
                since = now
            elif current is not None and now - since >= (stable_for(frame) if callable(stable_for) else stable_for):
                if during_login and self.v.page(frame, "login"):
                    frame = login_preview(frame)
                self.last = frame
                if self.trace:
                    self.trace.record("界面匹配", label, frame, 匹配分支=current + 1)
                return current, frame
            previous = current
            time.sleep(0.22)
        raise RuntimeError(f"等待{label}超时。")

    def tap(self, label, point, condition, *, confirmed=False, hold=0, spends=False, during_login=False,
            already_there=None):
        guards = (condition, already_there) if already_there is not None else (condition,)
        branch, frame = self.wait(label, *guards, during_login=during_login)
        if branch == 1:
            return
        if self.single_step and not confirmed:
            if self.trace:
                self.trace.record("等待单步", label, frame, point)
            print(f"下一步 {label} {point}。F7 指向目标，F8 点击，Esc 中止。", flush=True)
            self.wait_key(label, condition, point, keys=(F7, F8), timeout=300, during_login=during_login)
        pointer_retries = 0
        while True:
            already_attempted = self.resource_attempted
            try:
                if hold:
                    self.window.move_pointer(point)
                    time.sleep(0.15)
                frame = self.read(remember=not during_login)
                if not condition(frame):
                    if already_there is not None and already_there(frame):
                        if self.trace:
                            self.trace.record("点击前已到达目标界面", label, frame)
                        return
                    raise RuntimeError(f"点击前界面已变化，停在{label}。")
                check_cancel(self.args)
                if spends and self.current_step and not self.resource_attempted:
                    if self.trace:
                        self.trace.record("准备确认资源", label, point=point, 任务键=self.current_step)
                    self.resource_attempted = True
                if hold:
                    self.window.click(point, hold=hold)
                else:
                    self.window.click(point)
            except WindowNotReady as error:
                # 窗口或定位异常只会在发送鼠标按键前抛出。
                self.resource_attempted = already_attempted
                self.wait_for_game_window(error)
            except PointerNotReady as error:
                self.resource_attempted = already_attempted
                if pointer_retries == 2:
                    raise
                pointer_retries += 1
                if self.trace:
                    self.trace.record("重新定位鼠标", label, point=point, 原因=str(error))
                time.sleep(0.18)
            else:
                break
        delay = uniform(2, 4)
        if self.trace:
            detail = {"按压毫秒": round(hold * 1000)} if hold else {}
            self.trace.record("已点击", label, point=point, 点击后等待毫秒=round(delay * 1000), **detail)
        print(f"点击 {label}", flush=True)
        deadline = self.running_time() + delay
        while (remaining := deadline - self.running_time()) > 0:
            self.check_stop()
            try:
                self.window.checked_bounds()
            except WindowNotReady as error:
                self.wait_for_game_window(error)
                continue
            time.sleep(min(remaining, 0.15))

    def wait_key(self, label, condition, point, *, keys, timeout, during_login=False):
        deadline = self.running_time() + timeout
        while self.running_time() < deadline:
            try:
                self.window.checked_bounds()
                with PromptKeys(keys) as keyboard:
                    unmatched_since = None
                    while self.running_time() < deadline:
                        frame = self.read(remember=not during_login)
                        new = keyboard.poll()
                        if not condition(frame):
                            now = self.running_time()
                            if unmatched_since is None:
                                unmatched_since = now
                            if now - unmatched_since >= 0.6:
                                raise RuntimeError(f"等待确认时界面已改变，停在{label}。")
                            time.sleep(0.09)
                            continue
                        unmatched_since = None
                        if F9 in new:
                            return F9
                        if F7 in new:
                            self.preview_pointer(label, point, login_preview(frame) if during_login else frame)
                        elif F8 in new:
                            return F8
                        time.sleep(0.09)
            except WindowNotReady as error:
                self.wait_for_game_window(error, waiting_for_key=True)
        raise RuntimeError(f"{label}等待确认超时。")

    def preview_pointer(self, label, point, frame):
        try:
            self.window.move_pointer(point)
        except PointerNotReady as error:
            if self.trace:
                self.trace.record("指向失败", label, frame, point, 原因=str(error))
            print(str(error), flush=True)
        else:
            if self.trace:
                self.trace.record("指向目标", label, frame, point)
            print(f"鼠标已移到 {label}，按 F8 点击。", flush=True)

    def confirm_resource(self, label, condition, point, cancel):
        if not self.single_step:
            # 检查按钮文字右侧的底色，避免点到灰色的确认按钮。
            button_fill = (point[0] + 35, point[1])
            self.tap("自动确认 " + label, point, lambda image: condition(image) and yellow(image, button_fill), spends=True)
            return True

        _, frame = self.wait(label, condition)
        if self.trace:
            self.trace.record("等待资源确认", label, frame, point)
        elif not getattr(self.args, "no_history", False):
            self.output.mkdir(parents=True, exist_ok=True)
            write_preview(self.output / "当前资源确认.png", frame, point)
        print(f"{label}。F7 指向目标，F8 确认消耗，F9 跳过，Esc 中止。", flush=True)
        key = self.wait_key(label, condition, point, keys=(F7, F8, F9), timeout=300)
        if key == F9:
            self.tap("取消 " + label, cancel, condition, confirmed=True)
            return False
        self.tap(label, point, condition, confirmed=True, spends=True)
        return True

    def bridge(self, entry):
        self.tap("舰桥 " + entry, BRIDGE[entry], self.guard("bridge"))

    def execute_step(self, key, action):
        self.current_step = key
        self.step_reported = False
        self.resource_attempted = False
        label = STEP_BY_KEY[key].label
        print(f"执行 {label}", flush=True)
        if self.trace:
            self.trace.record("执行项目", label, 任务键=key)
        try:
            action()
        except (RuntimeError, OSError, KeyboardInterrupt) as error:
            if not self.step_reported:
                result = "待核对" if self.resource_attempted else "中止"
                self.report_result(key, result, str(error) or "键盘中断")
            raise
        else:
            if not self.step_reported:
                self.report_result(key, "已完成")
        finally:
            self.current_step = None

    def report_result(self, key, result, reason=""):
        label = STEP_BY_KEY[key].label
        if self.trace:
            self.trace.record("任务结果", label, 任务键=key, 结果=result, 原因=reason)
        if key == self.current_step:
            self.step_reported = True
        print(f"{label} · {result}" + (f" · {reason}" if reason else ""), flush=True)

    def start(self):
        ready_pages = ("bridge", "sign", "month", "sign_reward", "month_reward", "login_event",
                       "recommend_no_material")
        pages = (*ready_pages, "login")
        entry = [self.guard(page) for page in pages]
        recovery = ()
        if getattr(self.args, "resume", False):
            if "expedition_rewards" in self.selected:
                recovery = ("reward_expedition",)
                entry.append(self.guard("reward_expedition"))
            subpages = (*RESUME_MAIN_PAGES, "home", "work")
            recovery += subpages
            entry.extend(self.guard(page, point=MAIN if page in RESUME_MAIN_PAGES else BACK) for page in subpages)
            if "fleet_contribution" in self.selected:
                recovery += ("contribution_reward",)
                entry.append(self.guard("contribution_reward", point=CONFIRM))
            if "work_dispatch" in self.selected:
                recovery += ("work_dispatch_unavailable",)
                entry.append(self.guard("work_dispatch_unavailable"))
            print("正在识别当前游戏页面。若停在未识别的弹窗，请先在游戏中处理。", flush=True)
        print("正在识别进入游戏入口。若游戏要求输入账号或完成验证，请在游戏窗口处理。", flush=True)
        current, frame = self.wait("进入游戏入口或游戏内页面", *entry, timeout=LOGIN_TIMEOUT,
                                   stable_for=1, during_login=True)
        page = (pages + recovery)[current]
        if page in recovery:
            if page == "reward_expedition":
                self.tap("远征奖励确定", CONFIRM, self.guard(page))
                page = "expedition"
            if page == "contribution_reward":
                self.tap("舰团贡献奖励确定", CONFIRM, self.guard("contribution_reward", point=CONFIRM))
                page = "contribution"
            if page == "work_dispatch_unavailable":
                self.execute_step("work_dispatch", self.cancel_unavailable_work)
                self.selected -= {"work_dispatch"}
                page = "work"
            if page == "work":
                self.tap("续跑前从打工返回家园", BACK, self.guard("work", point=BACK))
                page = "home"
            point = BACK if page == "home" else MAIN
            self.tap("续跑前返回舰桥", point, self.guard(page, point=point))
            self.wait("舰桥", entry[0])
            page = "bridge"
        if page == "login":
            self.tap("进入游戏", ENTER_GAME, self.guard("login"), during_login=True)
            self.last = None
            current, frame = self.wait("登录后的页面", *(self.guard(item) for item in ready_pages),
                                       timeout=LOGIN_TIMEOUT, stable_for=2, during_login=True)
            page = ready_pages[current]
        while page in ("sign_reward", "month_reward") and page.removesuffix("_reward") not in self.selected:
            print("游戏已打开，请完成当前提示。请手动确认未勾选的福利奖励，确认后自动继续。", flush=True)
            following = [item for item in ready_pages if item != page]
            current, frame = self.wait("手动确认福利奖励", *(self.guard(item) for item in following),
                                       timeout=LOGIN_TIMEOUT, stable_for=1, during_login=True)
            page = following[current]
        if page == "recommend_no_material":
            self.leave_recommendation()
            self.selected -= {"material_sweep"}
            page = "bridge"
        if page == "sign_reward":
            return self.login_sign(pending_reward=True)
        if page == "sign" and not yellow(frame, BACK):
            return self.login_sign()
        if page == "month_reward" or (page == "month" and not yellow(frame, BACK)):
            if "sign" in self.selected:
                self.report_result("sign", "已跳过", "当前已在登录弹出的月卡页。")
            return self.login_month(pending_reward=page == "month_reward")
        if page in BENEFIT_TABS:
            self.login_benefits(page)
        else:
            reason = ("当前已在登录活动弹窗，本轮没有待处理的福利页。" if page == "login_event"
                      else "当前已在舰桥，本轮没有经过登录弹出的福利页。")
            for key in BENEFIT_TABS:
                if key in self.selected:
                    self.report_result(key, "已跳过", reason)
            if page == "login_event":
                self.close_login_event()
        return True

    def login_sign(self, *, pending_reward=False):
        if "sign" in self.selected:
            action = self.confirm_sign_reward if pending_reward else lambda: self.claim_sign(login_popup=True)
            self.execute_step("sign", action)
        if "month" in self.selected:
            month_tab = self.guard("sign", "month_login_tab")
            manual = "sign" not in self.selected
            if manual and not month_tab(self.last):
                print("游戏已打开，请完成当前提示。未勾选签到，请手动处理签到页，随后自动继续。", flush=True)
            state, _ = self.wait("签到后的月卡、活动弹窗或舰桥", self.guard("month"), month_tab,
                                 self.guard("login_event"), self.guard("bridge"), self.guard("month_reward"),
                                 timeout=LOGIN_TIMEOUT if manual else BENEFIT_TIMEOUT)
            if state == 4:
                return self.login_month(pending_reward=True)
            if state == 1:
                self.tap("切换到月卡福利", MONTH_LOGIN_TAB, month_tab)
            if state < 2:
                return self.login_month()
            reason = ("签到后直接出现活动弹窗，本轮没有月卡领取页。" if state == 2
                      else "签到后已进入舰桥，当前没有月卡福利页。")
            self.report_result("month", "已跳过", reason)
            if state == 2:
                self.close_login_event()
            return True
        return self.finish_login_benefits("sign")

    def login_month(self, *, pending_reward=False):
        if "month" in self.selected:
            self.execute_step("month", self.confirm_month_reward if pending_reward else self.claim_month)
        return self.finish_login_benefits("month")

    def finish_login_benefits(self, page):
        if not self.selected - BENEFIT_TABS.keys():
            if self.v.page(self.last, "login_event"):
                self.close_login_event()
            print("本轮登录福利流程结束。", flush=True)
            return False
        self.wait_for_login_bridge(page)
        return True

    def wait_for_login_bridge(self, page):
        bridge = self.guard("bridge")
        event = self.guard("login_event")

        def back(image):
            return yellow(image, BACK) and any(self.v.page(image, key) for key in BENEFIT_TABS)

        manual = page not in self.selected or (page == "sign" and "month" not in self.selected)
        if manual and not (bridge(self.last) or event(self.last) or back(self.last)):
            print("游戏已打开，请完成当前提示。若停在未勾选的福利页，请手动处理，随后自动继续。", flush=True)
        state, _ = self.wait("登录福利后的舰桥、活动弹窗或福利页", bridge, event, back,
                             timeout=LOGIN_TIMEOUT if manual else 20)
        if state == 2:
            self.tap("关闭登录福利页", BACK, back)
            state, _ = self.wait("关闭福利后的舰桥或活动弹窗", bridge, event, timeout=20)
        if state == 1:
            self.close_login_event()

    def close_login_event(self):
        bridge = self.guard("bridge")
        self.tap("关闭登录活动弹窗", LOGIN_EVENT_CLOSE, self.guard("login_event"), already_there=bridge)
        self.wait("活动弹窗关闭后的舰桥", bridge, timeout=20)

    def confirm_sign_reward(self):
        self.tap("签到奖励确定", SIGN_REWARD_CONFIRM, self.guard("sign_reward"))
        self.wait("签到奖励弹窗关闭", lambda image: not self.v.has(image, "sign_reward"),
                  timeout=BENEFIT_TIMEOUT)

    def login_benefits(self, page):
        for key, tab in BENEFIT_TABS.items():
            if key not in self.selected:
                continue
            if key == "month" and self.v.page(self.last, "login_event"):
                self.report_result("month", "已跳过", "签到后直接出现活动弹窗，本轮没有月卡领取页。")
                break
            if page != key:
                self.tap("切换到" + STEP_BY_KEY[key].label, tab, self.guard(page))
                page = key
            self.execute_step(key, self.claim_sign if key == "sign" else self.claim_month)
        self.wait_for_login_bridge(page)

    def claim_sign(self, *, login_popup=False):
        label = STEP_BY_KEY["sign"].label

        def claim(frame):
            return self.v.benefit_state(frame, "sign") == "claim"

        def done(frame):
            return self.v.benefit_state(frame, "sign") == "done"

        state, _ = self.wait(label + "状态", claim, done, timeout=BENEFIT_TIMEOUT)
        if state:
            self.report_result("sign", "已跳过", "当前没有可领的签到奖励。")
            return

        self.tap(label, BENEFIT_CLAIMS["sign"], claim)

        def reward(frame):
            return self.v.benefit_reward(frame, CONFIRM)

        completed = (done,)
        if login_popup:
            completed += (self.guard("month"), self.guard("login_event"), self.guard("bridge"))
        state, _ = self.wait(label + "结果", self.guard("sign_reward"), reward, *completed,
                             timeout=BENEFIT_TIMEOUT)
        if state == 0:
            self.confirm_sign_reward()
        elif state == 1:
            self.tap(label + "奖励确定", CONFIRM, reward)
            self.wait(label + "已领取", *completed, timeout=BENEFIT_TIMEOUT)

    def claim_month(self):
        def claim(frame):
            return self.v.benefit_state(frame, "month") == "claim"

        def done(frame):
            return self.v.benefit_state(frame, "month") == "done"

        def inactive(frame):
            return self.v.benefit_state(frame, "month") == "inactive"

        state, _ = self.wait("月卡领取状态", claim, done, inactive, timeout=BENEFIT_TIMEOUT)
        if state:
            reason = "月卡奖励今日已领取。" if state == 1 else "未识别到有效月卡。"
            self.report_result("month", "已跳过", reason)
            return

        self.tap("月卡领取 ×60", BENEFIT_CLAIMS["month"], claim)
        state, _ = self.wait("月卡领取结果", self.guard("month_reward"), self.month_received,
                             timeout=BENEFIT_TIMEOUT)
        if state == 0:
            self.confirm_month_reward()

    def month_received(self, frame):
        return (self.v.benefit_state(frame, "month") == "done"
                or self.v.page(frame, "login_event") or self.v.page(frame, "bridge"))

    def confirm_month_reward(self):
        self.tap("月卡奖励确定", MONTH_REWARD_CONFIRM, self.guard("month_reward"))
        self.wait("月卡确认后的页面", self.month_received, timeout=BENEFIT_TIMEOUT)

    def missions(self, final):
        self.bridge("任务")
        to_claim = self.guard("tasks", "tasks_claim", (623, 63))
        no_claim = self.guard("tasks", "tasks_done")
        index, frame = self.wait("任务领取状态", to_claim, no_claim, self.guard("tasks_other"))
        if index == 2:
            target = self.v.task_tab_target(frame)
            self.tap("切换到作战任务", target, lambda image: self.v.task_tab_target(image) == target)
            index, _ = self.wait("作战任务领取状态", to_claim, no_claim)
        if index == 0:
            self.tap("作战任务一键领取", (623, 63), to_claim)
            self.tap("作战任务奖励确定", CONFIRM, self.guard("reward_high", point=CONFIRM))
            self.wait("任务一键领取已完成", no_claim)
        if final:
            for _ in range(5):
                _, frame = self.wait("每日历练值奖励", no_claim)
                if self.v.has(frame, "daily_done"):
                    break
                eligible = daily_reward_target(frame)
                if eligible is None:
                    print("没有识别到可领的每日历练值档位。", flush=True)
                    break
                self.tap("每日历练值档位", eligible,
                         lambda image: no_claim(image) and daily_reward_available(image, eligible))
                self.tap("每日历练值奖励确定", CONFIRM, self.guard("reward_high", point=CONFIRM))
                self.wait("历练奖励状态更新", lambda image: no_claim(image) and (
                    self.v.has(image, "daily_done") or not daily_reward_available(image, eligible)
                ))
        self.tap("任务主菜单", MAIN, self.guard("tasks"))

    def commissions(self):
        first_card = self.guard("recycle", "recycle_first_card")
        first_selected = self.guard("recycle", "recycle_first_selected")
        confirm = self.guard("recycle_confirm")

        def can_submit(image):
            return (first_selected(image) and self.v.has(image, "recycle_submit")
                    and yellow(image, RECYCLE_SUBMIT))

        for submitted in range(self.args.commissions):
            progress = f"已提交 {submitted}/{self.args.commissions} 次。"
            stopped = "部分完成" if submitted else "已跳过"
            _, before = self.wait("回收委托列表", self.guard("recycle"))
            if not first_card(before):
                self.report_result("commissions", "待核对", progress + "未识别到第一个材料。")
                return
            if not first_selected(before):
                self.tap("选中第一个回收材料", RECYCLE_FIRST, first_card)
                _, before = self.wait("第一个回收材料已选中", first_selected)
            if not can_submit(before):
                self.report_result("commissions", stopped, progress + "第一个材料不可提交，跳过剩余委托。")
                return
            self.tap("打开回收委托确认", RECYCLE_SUBMIT, can_submit)
            if not self.confirm_resource("提交当前委托", confirm, (429, 298), (248, 298)):
                self.wait("取消后的回收委托列表", self.guard("recycle"))
                self.report_result("commissions", stopped, progress + "单步调试中取消了后续提交。")
                return
            self.tap("放入舰团奖励池", (340, 292), self.guard("recycle_reward", point=(340, 292)))
            self.wait("委托剩余次数更新", lambda image: self.v.page(image, "recycle")
                      and changed_text(before, image, (624, 343, 31, 21)))
        self.report_result("commissions", "已完成", f"已提交 {self.args.commissions} 次。")

    def fleet(self):
        self.bridge("舰团")
        if self.selected & {"commissions", "fleet_pool"}:
            self.tap("委托回收入口", (266, 353), self.guard("hall"))
            if "commissions" in self.selected:
                self.execute_step("commissions", self.commissions)
            if "fleet_pool" in self.selected:
                self.execute_step("fleet_pool", self.fleet_pool)
            elif "fleet_contribution" in self.selected:
                self.tap("委托回收返回舰团大厅", BACK, self.guard("recycle"))
            else:
                self.tap("委托回收主菜单", MAIN, self.guard("recycle"))
                return
        if "fleet_contribution" in self.selected:
            self.tap("舰团贡献入口", (499, 353), self.guard("hall"))
            self.execute_step("fleet_contribution", self.contributions)
            self.tap("舰团主菜单", MAIN, self.guard("contribution"))
        else:
            self.tap("舰团主菜单", MAIN, self.guard("hall"))

    def fleet_pool(self):
        self.tap("舰团奖池入口", (636, 123), self.guard("recycle"))
        claim = self.guard("pool", "pool_claim", (485, 344))
        done = self.guard("pool", "pool_done")
        index, _ = self.wait("舰团奖池状态", claim, done)
        if index == 0:
            self.tap("领取舰团奖池", (485, 344), claim)
            self.tap("舰团奖池奖励确定", CONFIRM, self.guard("pool_reward", point=CONFIRM))
            self.wait("舰团奖池已领取", done)
        self.tap("返回舰团大厅", BACK, done)

    def contributions(self):
        reward = self.guard("contribution_reward", point=CONFIRM)
        for _ in range(5):
            _, frame = self.wait("舰团贡献档位", self.guard("contribution"))
            offset = next((dy for dy in TIER_OFFSETS if self.tier_available(frame, dy)), None)
            if offset is None:
                return
            self.tap("舰团贡献奖励档位", (39, 286 + offset),
                     lambda image: self.tier_available(image, offset))

            def claimed(image):
                return self.v.page(image, "contribution") and self.v.has(image, "tier_done", dy=offset)

            result, _ = self.wait("舰团贡献领取结果", reward, claimed)
            if result == 0:
                self.tap("舰团贡献奖励确定", CONFIRM, reward)
                self.wait("舰团贡献档位已领取", claimed)

    def tier_available(self, frame, dy):
        return (self.v.page(frame, "contribution") and self.v.has(frame, "tier_reached", dy=dy)
                and not self.v.has(frame, "tier_done", dy=dy))

    def home(self):
        self.bridge("家园")
        if "home_gold" in self.selected:
            self.execute_step("home_gold", self.home_gold)
        if self.selected & {"expedition_rewards", "expedition_dispatch"}:
            self.tap("家园远征入口", (430, 354), self.guard("home"))
            if "expedition_rewards" in self.selected:
                self.execute_step("expedition_rewards", self.expedition_rewards)
            if "expedition_dispatch" in self.selected:
                self.execute_step("expedition_dispatch", self.expedition_dispatch)
            self.return_from_expedition()
        if self.selected & {"work_rewards", "work_dispatch"}:
            self.tap("家园打工入口", (514, 354), self.guard("home"))
            if "work_rewards" in self.selected:
                self.execute_step("work_rewards", self.work_rewards)
            if "work_dispatch" in self.selected:
                self.execute_step("work_dispatch", self.work_dispatch)
            self.tap("打工返回家园", BACK, self.guard("work"))
        self.tap("家园返回舰桥", BACK, self.guard("home"))

    def return_from_expedition(self):
        # 「远征成功」提示存在时，游戏可能吞掉返回点击。
        back = self.guard("expedition", "expedition_notice_clear", point=BACK)
        home = self.guard("home")
        for label in ("远征返回家园", "重试远征返回家园"):
            self.tap(label, BACK, back)
            state, _ = self.wait("远征返回后的页面", home, back, timeout=8, stable_for=0.7)
            if state == 0:
                return
        raise RuntimeError("远征返回操作后仍停在远征列表。")

    def home_gold(self):
        gold = self.guard("home", "gold")
        absent = self.guard("home", "gold_absent")
        index, _ = self.wait("家园金币图标状态", gold, absent)
        if index == 0:
            self.tap("家园金币", HOME_GOLD_POINT, gold, hold=0.12)
            self.wait("金币图标消失", absent)
            self.wait("金币领取提示消失", self.guard("home", "home_notice_clear"))
        else:
            self.report_result("home_gold", "已跳过", "当前没有可领金币。")

    def expedition_rewards(self):
        for _ in range(12):
            _, frame = self.wait("远征列表", self.guard("expedition"))
            row = next((dy for dy in EXPEDITION_OFFSETS if self.v.has(frame, "expedition_claim", dy=dy)), None)
            if row is None:
                return
            point = EXPEDITION_CLAIM[0], EXPEDITION_CLAIM[1] + row
            self.tap("领取已完成远征", point, lambda image: self.v.page(image, "expedition")
                     and self.v.has(image, "expedition_claim", dy=row) and yellow(image, point))
            self.tap("远征奖励确定", CONFIRM, self.guard("reward_expedition"))
        raise RuntimeError("远征领奖次数达到单轮上限，请检查列表。")

    def expedition_dispatch(self):
        expedition = self.guard("expedition")
        dialog = self.guard("expedition_dispatch")

        def can_dispatch(image):
            return expedition(image) and yellow(image, (616, 353)) and any(
                self.v.has(image, "expedition_new", dy=offset) for offset in EXPEDITION_OFFSETS
            )

        def active_count(image):
            return sum(self.v.has(image, "expedition_active", dy=offset) for offset in EXPEDITION_OFFSETS)

        _, frame = self.wait("远征派遣状态", expedition)
        if not can_dispatch(frame):
            self.report_result("expedition_dispatch", "已跳过", "当前没有识别到可开始远征的状态。")
            return
        before = read_expedition(frame)
        if before is None:
            raise RuntimeError("无法读取派遣前的体力和远征额度，未点击一键远征。")
        active_before = active_count(frame)
        print(f"远征派遣前 · {before}，远征中 {active_before} 项。", flush=True)
        self.tap("一键远征", (616, 353), lambda image: can_dispatch(image) and read_expedition(image) == before)
        if not self.confirm_resource("远征派遣", dialog, (446, 336), (222, 336)):
            self.report_result("expedition_dispatch", "已跳过", "单步调试中取消了派遣。")
            return

        after = None
        active_after = None

        def confirmed(image):
            nonlocal after, active_after
            if not expedition(image) or dialog(image):
                after = active_after = None
                return False
            previous = after
            after = read_expedition(image)
            active_after = active_count(image)
            # 数字变化时重新计时，列表增加也不能覆盖消耗不一致。
            return (after is not None and before.spent(after) is not None
                    and (previous is None or before.spent(previous) is None or previous == after))

        def stability(image):
            # 新增项目佐证数字，未看到新增时多等两帧，防止过渡画面误判。
            return 0.45 if active_count(image) > active_before else 0.9

        def summary():
            counts = f"远征中 {active_before} → {active_after} 项。" if active_after is not None else ""
            return f"派遣前{before}。派遣后{after or '读数不完整'}。{counts}"

        try:
            self.wait("远征派遣结果", confirmed, stable_for=stability)
        except (RuntimeError, OSError) as error:
            reason = f"{error} {summary()}"
            if self.last is not None and dialog(self.last):
                reason += " 最后一张截图仍显示派遣确认框。"
            elif after is not None and before.spent(after) is None:
                reason += f" 体力差值 {before.stamina - after.stamina}，额度差值 {before.quota - after.quota}，未通过消耗校验。"
            self.report_result("expedition_dispatch", "待核对", reason)
            raise RuntimeError(f"远征派遣结果待核对。{reason}") from error
        reason = f"{summary()}体力和额度均消耗 {before.spent(after)} 点。"
        if active_after > active_before:
            reason += "列表也出现了新的远征中项目。"
        self.report_result("expedition_dispatch", "已完成", reason)

    def work_rewards(self):
        claim = self.guard("work", "work_claim", (625, 361))
        done = self.guard("work", "work_none")
        index, _ = self.wait("家园打工奖励状态", claim, done)
        if index == 0:
            self.tap("领取打工奖励", (625, 361), claim)
            self.tap("打工奖励确定", CONFIRM, self.guard("work_reward", point=CONFIRM))
            self.wait("打工奖励已领取", done)

    def work_dispatch(self):
        _, frame = self.wait("打工派遣状态", self.guard("work"))
        if not yellow(frame, (534, 361)):
            self.report_result("work_dispatch", "已跳过", "一键打工按钮当前不可用。")
            return
        self.tap("一键打工", (534, 361), self.guard("work", point=(534, 361)))
        x, y = WORK_DISPATCH_CONFIRM
        ready = self.guard("work_dispatch", point=(x + 35, y))
        unavailable = self.guard("work_dispatch_unavailable")
        state, _ = self.wait("打工确认状态", ready, unavailable, stable_for=0.45)
        if state == 1:
            self.cancel_unavailable_work()
        elif self.confirm_resource("派遣打工", ready, WORK_DISPATCH_CONFIRM, WORK_DISPATCH_CANCEL):
            self.wait("饭团余额更新", lambda image: self.v.page(image, "work")
                      and changed_text(frame, image, (286, 7, 34, 18)))
            self.wait("打工派遣提示消失", self.guard("work", "work_notice_clear"))
        else:
            self.report_result("work_dispatch", "已跳过", "单步调试中取消了派遣。")

    def cancel_unavailable_work(self):
        self.tap("无可派遣打工，取消", WORK_DISPATCH_CANCEL, self.guard("work_dispatch_unavailable"))
        self.wait("取消后的打工页", self.guard("work", point=BACK))
        self.report_result("work_dispatch", "已跳过", "当前没有可派遣的打工项目。")

    def reduce(self):
        self.bridge("出击")
        materials_entry = self.guard("recommend", "material_card")
        sortie_entry = self.guard("sortie_material_entry")
        state, _ = self.wait("推荐页入口状态", materials_entry, self.guard("recommend_no_material"),
                             sortie_entry, stable_for=1)
        if state == 1:
            self.leave_recommendation()
            return
        if state == 2:
            self.tap("出击页材料远征", SORTIE_MATERIAL_POINT, sortie_entry)
        else:
            self.tap("推荐页材料远征", RECOMMEND_MATERIAL_POINT, materials_entry)
        materials = self.guard("materials")
        ready = lambda image: materials(image) and self.v.reduce_available(image)
        state, frame = self.wait("材料活动", ready, materials, stable_for=0.65)
        if state == 0:
            self.tap("打开日常减负", (612, 351), ready)
            if self.confirm_resource("材料远征减负", self.guard("reduce_confirm"), (340, 281), (511, 81)):
                self.tap("减负奖励确定", CONFIRM, self.guard("reward_medium", point=CONFIRM))
                self.wait("减负后体力更新", lambda image: self.v.page(image, "materials")
                          and changed_text(frame, image, (344, 2, 42, 28)))
            else:
                self.report_result("material_sweep", "已跳过", "单步调试中取消了减负。")
        else:
            self.report_result("material_sweep", "已跳过", "未识别到可用的一键减负按钮。")
        self.tap("材料活动主菜单", MAIN, materials)

    def leave_recommendation(self):
        self.tap("推荐页返回舰桥", RECOMMEND_HOME, self.guard("recommend_no_material"))
        self.wait("推荐页返回后的舰桥", self.guard("bridge"))
        if "material_sweep" in self.selected:
            self.report_result("material_sweep", "已跳过", "推荐页没有材料远征入口。")

    def run(self):
        if not self.start():
            return
        if "early_tasks" in self.selected:
            self.execute_step("early_tasks", lambda: self.missions(final=False))
        if self.selected & FLEET_STEPS:
            self.fleet()
        if self.selected & HOME_STEPS:
            self.home()
        if "material_sweep" in self.selected:
            self.execute_step("material_sweep", self.reduce)
        if "daily_rewards" in self.selected:
            self.execute_step("daily_rewards", lambda: self.missions(final=True))
        self.wait("返回舰桥", self.guard("bridge"))
        print("已回到舰桥。本轮日常流程结束。", flush=True)
