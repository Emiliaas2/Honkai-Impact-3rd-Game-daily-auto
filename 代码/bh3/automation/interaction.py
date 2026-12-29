"""实机等待、点击、单步控制和任务结果记录。"""

import time
from random import uniform

from bh3.windows.win32 import PointerNotReady, PromptKeys, WindowNotReady, pressed, write_preview

from .steps import STEP_BY_KEY, check_cancel, selected_steps
from .targets import BRIDGE, CONFIRM, ESC, F7, F8, F9, LEFT_MOUSE
from .vision import login_preview, yellow


class WaitTimeout(RuntimeError):
    """等待界面超时，与用户停止、窗口关闭等中断区分。"""


class Interaction:
    log = staticmethod(print)

    def __init__(self, vision, window, output, args, trace=None):
        self.v = vision
        self.window = window
        self.output = output
        self.args = args
        self.selected = selected_steps(args)
        self.results = {}
        self.sign_already_claimed = False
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
        self.log(f"已暂停 · {self.stage} · 请切回崩坏3窗口。", flush=True)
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
        self.log(f"已恢复 · {self.stage}", flush=True)

    def read(self, *, remember=True):
        self.check_stop()
        frame = self.window.capture()
        if remember:
            self.last = frame
        return frame

    def record_frame(self, frame):
        """意外回到登录页时，取样与中止截图也只保留登录入口。"""
        if isinstance(frame, (bytes, bytearray)) and self.v is not None and self.v.page(frame, "login"):
            return login_preview(frame)
        return frame

    def wait(self, label, *conditions, timeout=10, stable_for=0, during_login=False, sample_at=()):
        self.stage = label
        if self.trace:
            self.trace.record("等待界面", label)
        started = since = self.running_time()
        deadline = started + timeout
        sample_index = 0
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
            if self.trace and sample_index < len(sample_at) and now - started >= sample_at[sample_index]:
                self.trace.record("结果取样", label, self.record_frame(frame))
                sample_index += 1
            if current != previous:
                since = now
            elif current is not None and now - since >= (stable_for(frame) if callable(stable_for) else stable_for):
                self.last = self.record_frame(frame)
                if self.trace:
                    self.trace.record("界面匹配", label, self.last, 匹配分支=current + 1)
                return current, self.last if during_login else frame
            previous = current
            time.sleep(0.22)
        self.last = self.record_frame(self.last)
        raise WaitTimeout(f"等待{label}超时。")

    def tap(self, label, point, condition, *, confirmed=False, hold=0, spends=False, during_login=False,
            already_there=None, observe=None, free_claim=False):
        guards = (condition, already_there) if already_there is not None else (condition,)
        branch, frame = self.wait(label, *guards, during_login=during_login)
        if branch == 1:
            return
        if self.single_step and not confirmed:
            if self.trace:
                self.trace.record("等待单步", label, frame, point)
            self.log(f"下一步 {label} {point}。F7 指向目标，F8 点击，Esc 中止。", flush=True)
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
                if (spends or free_claim) and self.current_step and not self.resource_attempted:
                    if self.trace:
                        event = "准备免费领取" if free_claim else "准备确认资源"
                        self.trace.record(event, label, point=point, 任务键=self.current_step)
                    self.resource_attempted = True
                self.window.click(point, hold=hold, check_stop=self.check_stop)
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
        delay = uniform(1, 2)
        if self.trace:
            detail = {"按压毫秒": round(hold * 1000)} if hold else {}
            self.trace.record("已点击", label, point=point, 点击后等待毫秒=round(delay * 1000), **detail)
        self.log(f"点击 {label}", flush=True)
        deadline = self.running_time() + delay
        if observe is not None:
            # 从点击后立即等待短暂的结果提示。即使提前匹配，也要等满点击间隔。
            observe(delay)
        while (remaining := deadline - self.running_time()) > 0:
            self.check_stop()
            try:
                self.window.checked_bounds()
            except WindowNotReady as error:
                self.wait_for_game_window(error)
                continue
            time.sleep(min(remaining, 0.15))

    def wait_key(self, label, condition, point, *, keys, timeout, during_login=False, can_confirm=None):
        deadline = self.running_time() + timeout
        while self.running_time() < deadline:
            try:
                self.window.checked_bounds()
                with PromptKeys(keys) as keyboard:
                    unmatched_since = None
                    while self.running_time() < deadline:
                        frame = self.read(remember=not during_login)
                        new = keyboard.poll()
                        if new:
                            # 热键是全局的。截图后若已切出游戏，丢弃按键，恢复后重新等待。
                            self.window.checked_bounds()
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
                            if can_confirm is None or can_confirm(frame):
                                return F8
                            self.log("按钮不可用或读数已变化，请等待或按 F9 取消。", flush=True)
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
            self.log(str(error), flush=True)
        else:
            if self.trace:
                self.trace.record("指向目标", label, frame, point)
            self.log(f"鼠标已移到 {label}，按 F8 点击。", flush=True)

    def confirm_resource(self, label, condition, point, cancel, *, observe=None):
        def ready(image):
            # 没有确认框的直接消耗按钮由调用方校验其启用状态。
            return condition(image) and (cancel is None or yellow(image, (point[0] + 35, point[1])))

        if not self.single_step:
            self.tap("自动确认 " + label, point, ready, spends=True, observe=observe)
            return True

        _, frame = self.wait(label, condition)
        if self.trace:
            self.trace.record("等待资源确认", label, frame, point)
        elif not getattr(self.args, "no_history", False):
            self.output.mkdir(parents=True, exist_ok=True)
            write_preview(self.output / "当前资源确认.png", frame, point)
        self.log(f"{label}。F7 指向目标，F8 确认消耗，F9 跳过，Esc 中止。", flush=True)
        key = self.wait_key(label, condition, point, keys=(F7, F8, F9), timeout=300, can_confirm=ready)
        if key == F9:
            if cancel is not None:
                self.tap("取消 " + label, cancel, condition, confirmed=True)
            elif self.trace:
                self.trace.record("取消资源操作", label, frame)
            return False
        self.tap(label, point, ready, confirmed=True, spends=True, observe=observe)
        return True

    def bridge(self, entry):
        self.tap("舰桥 " + entry, BRIDGE[entry], self.guard("bridge"))

    def dismiss_reward(self, page, label):
        point = (340, 292) if page == "recycle_reward" else CONFIRM
        # 远征和作战任务奖励页已各自校验确认按钮。
        check = self.guard(page, point=None if page in {"reward_expedition", "reward_high"} else point)
        self.tap(label, point, check)

    def execute_step(self, key, action):
        self.current_step = key
        self.step_reported = False
        self.resource_attempted = False
        label = STEP_BY_KEY[key].label
        self.log(f"执行 {label}", flush=True)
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
        self.results[key] = result
        if self.trace:
            self.trace.record("任务结果", label, 任务键=key, 结果=result, 原因=reason)
        if key == self.current_step:
            self.step_reported = True
        self.log(f"{label} · {result}" + (f" · {reason}" if reason else ""), flush=True)
