from __future__ import annotations

import ctypes
import threading
import time
import tkinter as tk
from ctypes import Structure, byref, c_uint, sizeof, windll
from datetime import datetime
from tkinter import font as tkfont
from tkinter import messagebox, ttk
from typing import Any, Callable

from src.codex_supervisor import (
    SupervisorConfig,
    SupervisorState,
    create_state,
    idle_for,
    record_observation,
    register_nudge,
    remaining_for,
    should_nudge,
)
from src.codex_supervisor_profiles import load_profiles, save_profiles

try:
    import pyautogui
    import pygetwindow as gw
    import pyperclip
    from PIL import ImageChops, ImageGrab, ImageStat
except ImportError as exc:  # pragma: no cover - exercised manually in the app
    pyautogui = None
    gw = None
    pyperclip = None
    ImageChops = None
    ImageGrab = None
    ImageStat = None
    IMPORT_ERROR = exc
else:
    IMPORT_ERROR = None


if pyautogui is not None:
    pyautogui.FAILSAFE = True


SW_SHOW = 5
SW_RESTORE = 9
HWND_TOP = 0
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002


def _window_bounds(window: Any) -> tuple[int, int, int, int]:
    left = int(window.left)
    top = int(window.top)
    right = left + int(window.width)
    bottom = top + int(window.height)
    return left, top, right, bottom


def _monitor_bounds(window: Any, upper_ratio: float) -> tuple[int, int, int, int]:
    left, top, right, bottom = _window_bounds(window)
    height = max(1, bottom - top)
    monitor_bottom = top + max(1, int(height * upper_ratio))
    return left, top, right, monitor_bottom


class DesktopCodexBridge:
    def __init__(
        self,
        title_filter: str,
        input_offset: tuple[int, int],
        monitor_ratio: float,
        excluded_titles: tuple[str, ...] = (),
    ) -> None:
        self.title_filter = title_filter
        self.input_offset = input_offset
        self.monitor_ratio = monitor_ratio
        self.excluded_titles = tuple(title.lower() for title in excluded_titles if title)

    def find_window(self) -> Any:
        if gw is None:
            raise RuntimeError(f"Desktop automation dependencies are missing: {IMPORT_ERROR}")
        matches = [
            window
            for window in gw.getAllWindows()
            if window.title
            and self.title_filter.lower() in window.title.lower()
            and window.title.lower() not in self.excluded_titles
            and window.width > 300
            and window.height > 300
        ]
        if not matches:
            excluded = ", ".join(self.excluded_titles)
            if excluded:
                raise RuntimeError(f"No visible window matches '{self.title_filter}' after excluding: {excluded}.")
            raise RuntimeError(f"No visible window matches '{self.title_filter}'.")
        matches.sort(key=lambda window: (window.title.lower() == self.title_filter.lower(), window.width * window.height), reverse=True)
        return matches[0]

    def capture_change_score(self, previous_image: Any | None) -> tuple[Any, float, bool]:
        if ImageGrab is None or ImageChops is None or ImageStat is None:
            raise RuntimeError(f"Desktop automation dependencies are missing: {IMPORT_ERROR}")
        window = self.find_window()
        bounds = _monitor_bounds(window, self.monitor_ratio)
        image = ImageGrab.grab(bbox=bounds, all_screens=True).convert("L").resize((64, 64))
        if previous_image is None:
            return image, 100.0, True
        diff = ImageChops.difference(previous_image, image)
        mean_delta = float(ImageStat.Stat(diff).mean[0]) / 255.0 * 100.0
        return image, mean_delta, mean_delta >= 1.2

    def send_prompt(self, prompt: str, *, send_mode: str) -> None:
        if pyautogui is None or pyperclip is None:
            raise RuntimeError(f"Desktop automation dependencies are missing: {IMPORT_ERROR}")
        window = self.find_window()
        self._prepare_window_for_input(window)
        left, top, _, _ = _window_bounds(window)
        target_x = left + self.input_offset[0]
        target_y = top + self.input_offset[1]
        pyautogui.click(target_x, target_y)
        time.sleep(0.25)
        pyperclip.copy(prompt)
        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.15)
        if send_mode == "ctrl_enter":
            pyautogui.hotkey("ctrl", "enter")
        else:
            pyautogui.press("enter")

    def _prepare_window_for_input(self, window: Any) -> None:
        hwnd = getattr(window, "_hWnd", None)
        if hwnd is None:
            raise RuntimeError("Target window handle is unavailable.")
        if getattr(window, "isMinimized", False):
            ctypes.windll.user32.ShowWindow(hwnd, SW_RESTORE)
            time.sleep(0.2)
        else:
            ctypes.windll.user32.ShowWindow(hwnd, SW_SHOW)
        ctypes.windll.user32.BringWindowToTop(hwnd)
        ctypes.windll.user32.SetWindowPos(hwnd, HWND_TOP, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE)
        try:
            window.activate()
            time.sleep(0.2)
            return
        except Exception:
            pass

        left, top, right, _ = _window_bounds(window)
        title_focus_x = left + max(40, (right - left) // 2)
        title_focus_y = top + 16
        pyautogui.click(title_focus_x, title_focus_y)
        time.sleep(0.2)

    def capture_relative_mouse_position(self) -> tuple[int, int]:
        if pyautogui is None:
            raise RuntimeError(f"Desktop automation dependencies are missing: {IMPORT_ERROR}")
        window = self.find_window()
        x, y = pyautogui.position()
        left, top, right, bottom = _window_bounds(window)
        if not (left <= x <= right and top <= y <= bottom):
            raise RuntimeError("Mouse is not inside the target window.")
        return int(x - left), int(y - top)

    def input_screen_point(self) -> tuple[int, int]:
        window = self.find_window()
        left, top, _, _ = _window_bounds(window)
        return left + self.input_offset[0], top + self.input_offset[1]

    def focus_input(self) -> None:
        if pyautogui is None:
            raise RuntimeError(f"Desktop automation dependencies are missing: {IMPORT_ERROR}")
        window = self.find_window()
        self._prepare_window_for_input(window)
        x, y = self.input_screen_point()
        pyautogui.click(x, y)
        time.sleep(0.2)


class LASTINPUTINFO(Structure):
    _fields_ = [("cbSize", c_uint), ("dwTime", c_uint)]


class WindowsUserActivity:
    @staticmethod
    def idle_seconds() -> float:
        info = LASTINPUTINFO()
        info.cbSize = sizeof(LASTINPUTINFO)
        if not windll.user32.GetLastInputInfo(byref(info)):
            raise RuntimeError("GetLastInputInfo failed.")
        elapsed_ms = windll.kernel32.GetTickCount64() - info.dwTime
        return max(0.0, float(elapsed_ms) / 1000.0)


class ToolTip:
    def __init__(self, widget: tk.Widget, text: str) -> None:
        self.widget = widget
        self.text = text
        self.tip_window: tk.Toplevel | None = None
        widget.bind("<Enter>", self._show, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _show(self, _event: tk.Event[tk.Misc]) -> None:
        if self.tip_window is not None:
            return
        x = self.widget.winfo_rootx() + 18
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        self.tip_window = tw = tk.Toplevel(self.widget)
        tw.wm_overrideredirect(True)
        tw.wm_geometry(f"+{x}+{y}")
        label = tk.Label(
            tw,
            text=self.text,
            justify="left",
            background="#fff8dc",
            relief="solid",
            borderwidth=1,
            padx=8,
            pady=4,
            wraplength=320,
        )
        label.pack()

    def _hide(self, _event: tk.Event[tk.Misc] | None = None) -> None:
        if self.tip_window is not None:
            self.tip_window.destroy()
            self.tip_window = None


class SupervisorWorker(threading.Thread):
    def __init__(
        self,
        *,
        config: SupervisorConfig,
        bridge: DesktopCodexBridge,
        prompt: str,
        send_mode: str,
        dry_run: bool,
        user_activity: WindowsUserActivity,
        log_fn: Callable[[str], None],
        status_fn: Callable[[SupervisorState], None],
    ) -> None:
        super().__init__(daemon=True)
        self._config = config
        self._bridge = bridge
        self._prompt = prompt
        self._send_mode = send_mode
        self._dry_run = dry_run
        self._user_activity = user_activity
        self._log = log_fn
        self._status = status_fn
        self._stop_event = threading.Event()
        self._consecutive_errors = 0

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        state = create_state(datetime.now())
        image = None
        self._status(state)
        self._log("Supervisor session started.")
        while not self._stop_event.is_set():
            now = datetime.now()
            if remaining_for(state, self._config, now).total_seconds() <= 0:
                state.status = "complete"
                self._status(state)
                self._log("Session duration elapsed. Monitoring stopped.")
                return

            try:
                user_idle = self._user_activity.idle_seconds()
                image, change_score, changed = self._bridge.capture_change_score(image)
                self._consecutive_errors = 0
                record_observation(state, now, changed=changed, change_score=change_score)
                state.events.append(f"poll:{now.isoformat(timespec='seconds')} change={change_score:.2f} user_idle={user_idle:.1f}")
                if len(state.events) > 50:
                    del state.events[:-50]
                if changed:
                    self._log(f"Activity detected ({change_score:.2f}% change).")
                elif should_nudge(state, self._config, now, user_idle_seconds=user_idle):
                    if self._dry_run:
                        register_nudge(state, now, reason="Dry run: would send continuation prompt after idle threshold.")
                        self._log("Dry run: continuation prompt would be sent now.")
                        state.events.append(f"action:{now.isoformat(timespec='seconds')} dry run nudge")
                    else:
                        self._bridge.send_prompt(self._prompt, send_mode=self._send_mode)
                        register_nudge(state, now, reason="Sent continuation prompt after idle threshold.")
                        self._log("Continuation prompt sent.")
                        state.events.append(f"action:{now.isoformat(timespec='seconds')} continuation prompt sent")
            except Exception as exc:
                self._consecutive_errors += 1
                state.status = "retrying" if self._consecutive_errors < 3 else "error"
                state.events.append(f"error:{now.isoformat(timespec='seconds')} {exc}")
                if len(state.events) > 50:
                    del state.events[:-50]
                self._status(state)
                self._log(f"Monitor issue ({self._consecutive_errors}/3): {exc}")
                if self._consecutive_errors >= 3:
                    self._log("Monitoring stopped after repeated errors.")
                    return
                self._stop_event.wait(min(self._config.poll_seconds, 2))
                continue

            self._status(state)
            self._stop_event.wait(self._config.poll_seconds)

        state.status = "stopped"
        self._status(state)
        self._log("Supervisor stopped by user.")


class CodexSupervisorApp:
    CAPTURE_DELAY_SECONDS = 5
    DEFAULT_PROMPT = (
        "Continue executing the next unblocked item from the current plan. "
        "Do not stop after one chunk of work. Only stop for a real blocker, "
        "and state the blocker and remaining work clearly."
    )

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Codex Continuation Supervisor")
        self.root.geometry("1280x840")
        self.root.minsize(1180, 760)

        self.window_title_var = tk.StringVar(value="Codex")
        self.duration_var = tk.StringVar(value="30")
        self.idle_var = tk.StringVar(value="180")
        self.user_idle_var = tk.StringVar(value="30")
        self.poll_var = tk.StringVar(value="10")
        self.cooldown_var = tk.StringVar(value="120")
        self.monitor_ratio_var = tk.StringVar(value="0.82")
        self.input_point_var = tk.StringVar(value="Not captured")
        self.send_mode_var = tk.StringVar(value="enter")
        self.profile_name_var = tk.StringVar(value="")
        self.selected_profile_var = tk.StringVar(value="")
        self.status_var = tk.StringVar(value="Idle")
        self.mode_var = tk.StringVar(value="Live send")
        self.last_check_var = tk.StringVar(value="Waiting to start")
        self.change_score_var = tk.StringVar(value="Waiting to start")
        self.gate_var = tk.StringVar(value="Waiting to start")
        self.last_error_var = tk.StringVar(value="None")
        self.last_action_var = tk.StringVar(value="None")
        self.nudges_var = tk.StringVar(value="0")
        self.session_countdown_var = tk.StringVar(value="Waiting to start")
        self.codex_countdown_var = tk.StringVar(value="Waiting to start")
        self.user_countdown_var = tk.StringVar(value="Waiting to start")
        self.cooldown_countdown_var = tk.StringVar(value="Waiting to start")
        self.capture_countdown_var = tk.StringVar(value="Ready")
        self.dry_run_var = tk.BooleanVar(value=False)
        self.prompt_text: tk.Text | None = None

        self._input_offset: tuple[int, int] | None = None
        self._active_config: SupervisorConfig | None = None
        self._worker: SupervisorWorker | None = None
        self._latest_state: SupervisorState | None = None
        self._capture_countdown_active = False
        self._capture_deadline_monotonic = 0.0
        self._status_row = 0
        self._status_col = 0
        self._profiles = load_profiles()
        self._label_font = tkfont.nametofont("TkDefaultFont").copy()
        self._label_font.configure(weight="bold")

        self._build_layout()
        self._refresh_profile_list()
        self.root.after(1000, self._tick_status)

    def _build_layout(self) -> None:
        main = ttk.Frame(self.root, padding=16)
        main.pack(fill="both", expand=True)
        main.columnconfigure(0, weight=1)

        form = ttk.LabelFrame(main, text="Session")
        form.pack(fill="x")
        form.columnconfigure(0, weight=1)
        form.columnconfigure(1, weight=1)

        session_left = ttk.Frame(form)
        session_left.grid(row=0, column=0, sticky="nsew", padx=(0, 12), pady=8)
        session_left.columnconfigure(1, weight=1)
        session_right = ttk.Frame(form)
        session_right.grid(row=0, column=1, sticky="nsew", padx=(12, 0), pady=8)
        session_right.columnconfigure(1, weight=1)

        self._add_field(session_left, "Window title contains", self.window_title_var, 0, "Substring used to find the Codex desktop window to monitor.")
        self._add_field(session_left, "Duration (minutes)", self.duration_var, 1, "Total session length before the supervisor stops itself.")
        self._add_field(session_left, "Idle threshold (seconds)", self.idle_var, 2, "How long the Codex window must look unchanged before a nudge is considered.")
        self._add_field(session_left, "Your idle before send (seconds)", self.user_idle_var, 3, "Minimum keyboard and mouse idle time before the app is allowed to steal focus and send.")
        self._add_field(session_right, "Poll interval (seconds)", self.poll_var, 0, "How often the app samples the Codex window for visible changes.")
        self._add_field(session_right, "Nudge cooldown (seconds)", self.cooldown_var, 1, "Minimum time between repeated continuation prompts.")
        self._add_field(session_right, "Monitor upper ratio", self.monitor_ratio_var, 2, "Fraction of the window height to watch. Lower this if the input area causes false activity.")

        profile_frame = ttk.Frame(form)
        profile_frame.grid(row=1, column=0, columnspan=2, sticky="ew", padx=8, pady=8)
        profile_label = ttk.Label(profile_frame, text="Profile")
        profile_label.pack(side="left")
        self.profile_combo = ttk.Combobox(profile_frame, textvariable=self.selected_profile_var, state="readonly", width=28)
        self.profile_combo.pack(side="left", padx=(12, 8))
        load_button = ttk.Button(profile_frame, text="Load", command=self.load_selected_profile)
        load_button.pack(side="left")
        save_as_label = ttk.Label(profile_frame, text="Save as")
        save_as_label.pack(side="left", padx=(14, 8))
        profile_name_entry = ttk.Entry(profile_frame, textvariable=self.profile_name_var, width=18)
        profile_name_entry.pack(side="left")
        save_button = ttk.Button(profile_frame, text="Save", command=self.save_current_profile)
        save_button.pack(side="left", padx=(8, 0))

        input_frame = ttk.Frame(form)
        input_frame.grid(row=2, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 8))
        input_label = ttk.Label(input_frame, text="Input point")
        input_label.pack(side="left")
        input_value_label = ttk.Label(input_frame, textvariable=self.input_point_var, width=24)
        input_value_label.pack(side="left", padx=(12, 8))
        capture_button = ttk.Button(input_frame, text="Capture in 5s", command=self.capture_input_point)
        capture_button.pack(side="left")
        self.capture_progress = ttk.Progressbar(input_frame, mode="determinate", maximum=100, length=120)
        self.capture_progress.pack(side="left", padx=(10, 8))
        capture_countdown_label = ttk.Label(input_frame, textvariable=self.capture_countdown_var, width=8)
        capture_countdown_label.pack(side="left")
        enter_radio = ttk.Radiobutton(input_frame, text="Enter sends", variable=self.send_mode_var, value="enter")
        enter_radio.pack(side="left", padx=(14, 0))
        ctrl_enter_radio = ttk.Radiobutton(input_frame, text="Ctrl+Enter sends", variable=self.send_mode_var, value="ctrl_enter")
        ctrl_enter_radio.pack(side="left")
        dry_run_check = ttk.Checkbutton(input_frame, text="Dry run only", variable=self.dry_run_var)
        dry_run_check.pack(side="left", padx=(14, 0))

        prompt_frame = ttk.LabelFrame(main, text="Continuation prompt")
        prompt_frame.pack(fill="both", expand=False, pady=(16, 0))
        prompt_frame.columnconfigure(0, weight=1)
        self.prompt_text = tk.Text(prompt_frame, height=6, wrap="word")
        self.prompt_text.insert("1.0", self.DEFAULT_PROMPT)
        self.prompt_text.grid(row=0, column=0, sticky="nsew", padx=8, pady=8)

        button_row = ttk.Frame(main)
        button_row.pack(fill="x", pady=(16, 0))
        start_button = ttk.Button(button_row, text="Start", command=self.start_session)
        start_button.pack(side="left")
        stop_button = ttk.Button(button_row, text="Stop", command=self.stop_session)
        stop_button.pack(side="left", padx=(8, 0))
        preview_button = ttk.Button(button_row, text="Preview Target", command=self.preview_target_point)
        preview_button.pack(side="left", padx=(8, 0))
        focus_button = ttk.Button(button_row, text="Focus Test", command=self.focus_test)
        focus_button.pack(side="left", padx=(8, 0))
        test_button = ttk.Button(button_row, text="Send Test Nudge", command=self.send_test_nudge)
        test_button.pack(side="left", padx=(8, 0))

        lower = ttk.Frame(main)
        lower.pack(fill="both", expand=True, pady=(16, 0))
        lower.columnconfigure(0, weight=1)
        lower.columnconfigure(1, weight=1)
        lower.rowconfigure(0, weight=1)

        status = ttk.LabelFrame(lower, text="Status")
        status.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        status.columnconfigure(1, weight=1)
        status.columnconfigure(3, weight=1)
        self._add_status_row(status, "State", self.status_var, "Current supervisor state such as idle, active, monitoring, nudged, stopped, or error.")
        self._add_status_row(status, "Mode", self.mode_var, "Whether the current configuration is in live-send mode or dry-run mode.")
        self._add_status_row(status, "Last poll", self.last_check_var, "Time of the most recent screen observation against the target Codex window.")
        self._add_status_row(status, "Change score", self.change_score_var, "Visual difference score from the latest screen sample in the monitored part of the Codex window.")
        self._add_status_row(status, "Gate", self.gate_var, "The main reason a nudge is waiting, or whether the current session is eligible to send now.")
        self._add_status_row(status, "Last error", self.last_error_var, "Most recent monitoring or automation error encountered by the app.")
        self._add_status_row(status, "Last action", self.last_action_var, "Most recent meaningful action taken, such as a sent nudge, preview, focus test, or capture.")
        self._add_status_row(status, "Nudges sent", self.nudges_var, "How many continuation nudges have been sent or simulated in the current session.")

        timers = ttk.LabelFrame(lower, text="Countdown Timers")
        timers.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        timers.columnconfigure(1, weight=1)
        self.session_progress = self._add_timer_row(
            timers,
            0,
            "Session remaining",
            self.session_countdown_var,
            "Time left before the supervisor stops automatically.",
        )
        self.codex_progress = self._add_timer_row(
            timers,
            1,
            "Codex idle threshold",
            self.codex_countdown_var,
            "Time until the Codex inactivity threshold is satisfied.",
        )
        self.user_progress = self._add_timer_row(
            timers,
            2,
            "Your idle threshold",
            self.user_countdown_var,
            "Time until your local keyboard/mouse idle threshold is satisfied.",
        )
        self.cooldown_progress = self._add_timer_row(
            timers,
            3,
            "Nudge cooldown",
            self.cooldown_countdown_var,
            "Time until the app is allowed to send another nudge after the last one.",
        )

        log_frame = ttk.LabelFrame(main, text="Event log")
        log_frame.pack(fill="x", expand=False, pady=(16, 0))
        self.log_text = tk.Text(log_frame, height=8, wrap="word", state="disabled")
        self.log_text.pack(fill="both", expand=True, padx=8, pady=8)

        ToolTip(form, "Configuration section for window targeting, timing thresholds, profiles, and input capture settings.")
        ToolTip(prompt_frame, "Prompt editor for the text that will be pasted into Codex when a continuation nudge is sent.")
        ToolTip(status, "Live status summary showing what the supervisor is doing and why it may or may not be ready to nudge.")
        ToolTip(timers, "Live countdown bars for session duration, idle thresholds, and nudge cooldown timing.")
        ToolTip(log_frame, "Scrollable event log of the app's recent polling, capture, and send activity.")
        ToolTip(self.profile_combo, "Choose a saved preset of timings, prompt text, and input-point settings.")
        ToolTip(profile_label, "Choose a saved preset of timings, prompt text, and input-point settings.")
        ToolTip(load_button, "Load the selected profile into the form.")
        ToolTip(save_as_label, "Name to use when saving the current settings as a profile.")
        ToolTip(profile_name_entry, "Name to use when saving the current settings as a profile.")
        ToolTip(save_button, "Save the current settings as a reusable profile.")
        ToolTip(input_label, "Relative screen position inside the Codex window where the prompt should be pasted.")
        ToolTip(input_value_label, "Relative screen position inside the Codex window where the prompt should be pasted.")
        ToolTip(capture_button, "Waits five seconds, then records the current mouse position relative to the Codex window.")
        ToolTip(self.capture_progress, "Visual countdown showing how long remains before the current input-point capture is sampled.")
        ToolTip(capture_countdown_label, "Visual countdown showing how long remains before the current input-point capture is sampled.")
        ToolTip(enter_radio, "Use Enter to submit the continuation prompt.")
        ToolTip(ctrl_enter_radio, "Use Ctrl+Enter to submit the continuation prompt.")
        ToolTip(dry_run_check, "Monitor and log would-be nudges without actually typing into Codex.")
        ToolTip(self.prompt_text, "Prompt text that will be pasted into Codex when a continuation nudge is sent.")
        ToolTip(start_button, "Start monitoring the Codex window using the current settings.")
        ToolTip(stop_button, "Stop the current monitoring session.")
        ToolTip(preview_button, "Flash the exact on-screen point where the app will click inside the Codex window.")
        ToolTip(focus_button, "Bring the Codex window forward and click the saved input point without pasting or sending.")
        ToolTip(test_button, "Immediately send the current continuation prompt once, ignoring timers. Useful for verifying the input-point and send mode.")
        ToolTip(self.log_text, "Live event log showing polling, activity detection, nudges, and errors.")

    def _add_field(self, parent: ttk.LabelFrame, label: str, variable: tk.StringVar, row: int, tooltip: str) -> None:
        field_label = ttk.Label(parent, text=label)
        field_label.grid(row=row, column=0, sticky="w", padx=8, pady=6)
        entry = ttk.Entry(parent, textvariable=variable, width=20)
        entry.grid(row=row, column=1, sticky="ew", padx=8, pady=6)
        ToolTip(field_label, tooltip)
        ToolTip(entry, tooltip)

    def _add_status_row(self, parent: ttk.LabelFrame, label: str, variable: tk.StringVar, tooltip: str) -> None:
        row = self._status_row
        col = self._status_col * 2
        status_label = ttk.Label(parent, text=f"{label}:", font=self._label_font)
        status_label.grid(row=row, column=col, sticky="w", padx=8, pady=4)
        value_label = ttk.Label(parent, textvariable=variable)
        value_label.grid(row=row, column=col + 1, sticky="w", padx=8, pady=4)
        ToolTip(status_label, tooltip)
        ToolTip(value_label, tooltip)
        if self._status_col == 0:
            self._status_col = 1
        else:
            self._status_col = 0
            self._status_row += 1

    def _add_timer_row(
        self,
        parent: ttk.LabelFrame,
        row: int,
        label: str,
        variable: tk.StringVar,
        tooltip: str,
    ) -> ttk.Progressbar:
        timer_label = ttk.Label(parent, text=label)
        timer_label.grid(row=row, column=0, sticky="w", padx=8, pady=6)
        progress = ttk.Progressbar(parent, mode="determinate", maximum=100)
        progress.grid(row=row, column=1, sticky="ew", padx=8, pady=6)
        value_label = ttk.Label(parent, textvariable=variable, width=18)
        value_label.grid(row=row, column=2, sticky="w", padx=8, pady=6)
        ToolTip(timer_label, tooltip)
        ToolTip(progress, tooltip)
        ToolTip(value_label, tooltip)
        return progress

    def _append_log(self, message: str) -> None:
        def apply() -> None:
            self.log_text.configure(state="normal")
            self.log_text.insert("end", f"[{datetime.now().strftime('%H:%M:%S')}] {message}\n")
            self.log_text.see("end")
            self.log_text.configure(state="disabled")

        self.root.after(0, apply)

    def _refresh_profile_list(self) -> None:
        names = sorted(self._profiles.keys())
        self.profile_combo["values"] = names
        current = self.selected_profile_var.get()
        if current in self._profiles:
            return
        self.selected_profile_var.set(names[0] if names else "")

    def _get_prompt(self) -> str:
        if self.prompt_text is None:
            return ""
        return self.prompt_text.get("1.0", "end").strip()

    @staticmethod
    def _format_seconds(value: float) -> str:
        seconds = max(0, int(round(value)))
        return f"{seconds}s"

    @staticmethod
    def _nudge_gate_summary(state: SupervisorState, config: SupervisorConfig, now: datetime, user_idle_seconds: float) -> tuple[str, str]:
        if state.status in {"error", "stopped"}:
            return "stopped", state.status
        remaining_session = remaining_for(state, config, now).total_seconds()
        if remaining_session <= 0:
            return "0s", "session complete"

        codex_wait = max(0.0, config.idle_seconds - idle_for(state, now).total_seconds())
        user_wait = max(0.0, config.user_idle_seconds - user_idle_seconds)
        cooldown_wait = 0.0
        if state.last_nudge_at is not None:
            cooldown_wait = max(0.0, config.nudge_cooldown_seconds - (now - state.last_nudge_at).total_seconds())

        blockers = [
            ("waiting for Codex idle", codex_wait),
            ("waiting for your idle", user_wait),
            ("cooldown active", cooldown_wait),
        ]
        reason, seconds = max(blockers, key=lambda item: item[1])
        if seconds <= 0:
            return "0s", "eligible now"
        return CodexSupervisorApp._format_seconds(seconds), reason

    @staticmethod
    def _progress_value(remaining_seconds: float, total_seconds: float) -> float:
        if total_seconds <= 0:
            return 0.0
        completed = max(0.0, min(total_seconds, total_seconds - remaining_seconds))
        return completed / total_seconds * 100.0

    def _update_timer_visuals(self, state: SupervisorState, config: SupervisorConfig, now: datetime, user_idle_seconds: float | None) -> None:
        session_remaining = remaining_for(state, config, now).total_seconds()
        session_total = max(1.0, config.duration_minutes * 60.0)
        self.session_countdown_var.set(self._format_seconds(session_remaining))
        self.session_progress["value"] = self._progress_value(session_remaining, session_total)

        codex_remaining = max(0.0, config.idle_seconds - idle_for(state, now).total_seconds())
        self.codex_countdown_var.set(self._format_seconds(codex_remaining))
        self.codex_progress["value"] = self._progress_value(codex_remaining, float(config.idle_seconds))

        if user_idle_seconds is None:
            self.user_countdown_var.set("Unavailable")
            self.user_progress["value"] = 0.0
        else:
            user_remaining = max(0.0, config.user_idle_seconds - user_idle_seconds)
            self.user_countdown_var.set(self._format_seconds(user_remaining))
            self.user_progress["value"] = self._progress_value(user_remaining, float(config.user_idle_seconds))

        cooldown_remaining = 0.0
        if state.last_nudge_at is not None:
            cooldown_remaining = max(0.0, config.nudge_cooldown_seconds - (now - state.last_nudge_at).total_seconds())
        self.cooldown_countdown_var.set(self._format_seconds(cooldown_remaining))
        self.cooldown_progress["value"] = self._progress_value(cooldown_remaining, float(config.nudge_cooldown_seconds))

    def _update_idle_ui_defaults(self) -> None:
        try:
            config = self._read_config()
        except Exception:
            return
        self.mode_var.set("Dry run" if self.dry_run_var.get() else "Live send")
        self.session_countdown_var.set(self._format_seconds(config.duration_minutes * 60.0))
        self.session_progress["value"] = 0.0
        self.codex_countdown_var.set(self._format_seconds(float(config.idle_seconds)))
        self.codex_progress["value"] = 0.0
        self.cooldown_countdown_var.set("0s")
        self.cooldown_progress["value"] = 100.0
        if not self._capture_countdown_active:
            self.capture_countdown_var.set("Ready")
            self.capture_progress["value"] = 0.0
        try:
            user_idle_seconds = WindowsUserActivity.idle_seconds()
            user_remaining = max(0.0, config.user_idle_seconds - user_idle_seconds)
            self.user_countdown_var.set(self._format_seconds(user_remaining))
            self.user_progress["value"] = self._progress_value(user_remaining, float(config.user_idle_seconds))
        except Exception:
            self.user_countdown_var.set("Unavailable")
            self.user_progress["value"] = 0.0
        self.status_var.set("Idle")
        self.last_check_var.set("Not started")
        self.change_score_var.set("0.00%")
        self.gate_var.set("waiting for start")
        self.last_action_var.set("None")

    def _snapshot_profile(self) -> dict[str, object]:
        return {
            "window_title": self.window_title_var.get().strip(),
            "duration_minutes": self.duration_var.get().strip(),
            "idle_seconds": self.idle_var.get().strip(),
            "user_idle_seconds": self.user_idle_var.get().strip(),
            "poll_seconds": self.poll_var.get().strip(),
            "cooldown_seconds": self.cooldown_var.get().strip(),
            "monitor_ratio": self.monitor_ratio_var.get().strip(),
            "send_mode": self.send_mode_var.get(),
            "dry_run": bool(self.dry_run_var.get()),
            "prompt": self._get_prompt(),
            "input_offset": list(self._input_offset) if self._input_offset is not None else None,
        }

    def _apply_profile(self, profile: dict[str, object]) -> None:
        self.window_title_var.set(str(profile.get("window_title", "Codex")))
        self.duration_var.set(str(profile.get("duration_minutes", "30")))
        self.idle_var.set(str(profile.get("idle_seconds", "180")))
        self.user_idle_var.set(str(profile.get("user_idle_seconds", "30")))
        self.poll_var.set(str(profile.get("poll_seconds", "10")))
        self.cooldown_var.set(str(profile.get("cooldown_seconds", "120")))
        self.monitor_ratio_var.set(str(profile.get("monitor_ratio", "0.82")))
        self.send_mode_var.set(str(profile.get("send_mode", "enter")))
        self.dry_run_var.set(bool(profile.get("dry_run", True)))
        prompt = str(profile.get("prompt", self.DEFAULT_PROMPT))
        if self.prompt_text is not None:
            self.prompt_text.delete("1.0", "end")
            self.prompt_text.insert("1.0", prompt)
        raw_offset = profile.get("input_offset")
        if isinstance(raw_offset, list) and len(raw_offset) == 2:
            self._input_offset = (int(raw_offset[0]), int(raw_offset[1]))
            self.input_point_var.set(f"{self._input_offset[0]}, {self._input_offset[1]}")
        else:
            self._input_offset = None
            self.input_point_var.set("Not captured")

    def save_current_profile(self) -> None:
        name = self.profile_name_var.get().strip()
        if not name:
            messagebox.showerror("Cannot save", "Enter a profile name first.")
            return
        self._profiles[name] = self._snapshot_profile()
        save_profiles(self._profiles)
        self._refresh_profile_list()
        self.selected_profile_var.set(name)
        self._append_log(f"Saved profile '{name}'.")

    def load_selected_profile(self) -> None:
        name = self.selected_profile_var.get().strip()
        if not name:
            messagebox.showerror("Cannot load", "Select a profile first.")
            return
        profile = self._profiles.get(name)
        if profile is None:
            messagebox.showerror("Cannot load", f"Profile '{name}' was not found.")
            return
        self._apply_profile(profile)
        self.profile_name_var.set(name)
        self._append_log(f"Loaded profile '{name}'.")

    def send_test_nudge(self) -> None:
        try:
            bridge = self._read_bridge()
            prompt = self._get_prompt()
            if not prompt:
                raise RuntimeError("Continuation prompt cannot be empty.")
            if not self.dry_run_var.get() and self._input_offset is None:
                raise RuntimeError("Capture the input point first, or enable dry run mode.")
            target_window = bridge.find_window()
            if self.dry_run_var.get():
                self.last_action_var.set("test nudge skipped in dry run mode")
                self._append_log(f"Dry run: test nudge skipped for window '{target_window.title}'.")
            else:
                bridge.send_prompt(prompt, send_mode=self.send_mode_var.get())
                self.last_action_var.set("test nudge sent")
                self._append_log(f"Test nudge sent to window '{target_window.title}'.")
        except Exception as exc:
            self.last_error_var.set(str(exc))
            self._append_log(f"Test nudge failed: {exc}")
            messagebox.showerror("Test nudge failed", str(exc))

    def preview_target_point(self) -> None:
        try:
            if self._input_offset is None:
                raise RuntimeError("Capture the input point first.")
            bridge = self._read_bridge()
            target_window = bridge.find_window()
            x, y = bridge.input_screen_point()
            self._flash_target_marker(x, y)
            self.last_action_var.set(f"previewed target at {x}, {y}")
            self._append_log(f"Previewed target point at absolute position {x}, {y} in window '{target_window.title}'.")
        except Exception as exc:
            self.last_error_var.set(str(exc))
            self._append_log(f"Preview target failed: {exc}")
            messagebox.showerror("Preview target failed", str(exc))

    def focus_test(self) -> None:
        try:
            if self._input_offset is None:
                raise RuntimeError("Capture the input point first.")
            bridge = self._read_bridge()
            target_window = bridge.find_window()
            bridge.focus_input()
            self.last_action_var.set("focus test clicked input point")
            self._append_log(f"Focus test clicked the saved input point in window '{target_window.title}'.")
        except Exception as exc:
            self.last_error_var.set(str(exc))
            self._append_log(f"Focus test failed: {exc}")
            messagebox.showerror("Focus test failed", str(exc))

    def _flash_target_marker(self, x: int, y: int) -> None:
        marker = tk.Toplevel(self.root)
        marker.overrideredirect(True)
        marker.attributes("-topmost", True)
        marker.configure(background="magenta")
        size = 24
        marker.geometry(f"{size}x{size}+{x - size // 2}+{y - size // 2}")
        canvas = tk.Canvas(marker, width=size, height=size, highlightthickness=0, bg="magenta")
        canvas.pack(fill="both", expand=True)
        canvas.create_oval(2, 2, size - 2, size - 2, outline="#ff2d55", width=3, fill="#ffd6de")
        canvas.create_line(size // 2, 0, size // 2, size, fill="#ff2d55", width=2)
        canvas.create_line(0, size // 2, size, size // 2, fill="#ff2d55", width=2)
        marker.wm_attributes("-transparentcolor", "magenta")
        marker.after(1200, marker.destroy)

    def _update_status(self, state: SupervisorState) -> None:
        def apply() -> None:
            self._latest_state = state
            now = datetime.now()
            config = self._active_config or self._read_config()
            self.status_var.set(state.status.title())
            self.mode_var.set("Dry run" if self.dry_run_var.get() else "Live send")
            user_idle_seconds = None
            try:
                user_idle_seconds = WindowsUserActivity.idle_seconds()
            except Exception:
                pass
            if user_idle_seconds is not None:
                _, gate = self._nudge_gate_summary(state, config, now, user_idle_seconds)
                self.gate_var.set(gate)
            else:
                self.gate_var.set("user idle unavailable")
            last_error = "None"
            for event in reversed(state.events):
                if event.startswith("error:"):
                    last_error = event.split(" ", 1)[1] if " " in event else event
                    break
            self.last_error_var.set(last_error)
            last_action = "None"
            for event in reversed(state.events):
                if event.startswith("action:"):
                    last_action = event.split(" ", 1)[1] if " " in event else event
                    break
            self.last_action_var.set(last_action)
            self.last_check_var.set(state.last_observation_at.strftime("%H:%M:%S"))
            self.change_score_var.set(f"{state.last_change_score:.2f}%")
            self.nudges_var.set(str(state.nudge_count))
            self._update_timer_visuals(state, config, now, user_idle_seconds)
            if state.status in {"complete", "error", "stopped"}:
                self._active_config = None

        self.root.after(0, apply)

    def _tick_status(self) -> None:
        try:
            if self._latest_state is not None:
                now = datetime.now()
                config = self._active_config or self._read_config()
                user_idle_seconds: float | None
                self.mode_var.set("Dry run" if self.dry_run_var.get() else "Live send")
                try:
                    user_idle_seconds = WindowsUserActivity.idle_seconds()
                except Exception:
                    user_idle_seconds = None
                self.status_var.set(self._latest_state.status.title())
                if user_idle_seconds is None:
                    self.gate_var.set("user idle unavailable")
                else:
                    _, gate = self._nudge_gate_summary(self._latest_state, config, now, user_idle_seconds)
                    self.gate_var.set(gate)
                self.last_check_var.set(self._latest_state.last_observation_at.strftime("%H:%M:%S"))
                self.change_score_var.set(f"{self._latest_state.last_change_score:.2f}%")
                self.nudges_var.set(str(self._latest_state.nudge_count))
                last_error = "None"
                for event in reversed(self._latest_state.events):
                    if event.startswith("error:"):
                        last_error = event.split(" ", 1)[1] if " " in event else event
                        break
                self.last_error_var.set(last_error)
                last_action = "None"
                for event in reversed(self._latest_state.events):
                    if event.startswith("action:"):
                        last_action = event.split(" ", 1)[1] if " " in event else event
                        break
                self.last_action_var.set(last_action)
                self._update_timer_visuals(self._latest_state, config, now, user_idle_seconds)
            else:
                self._update_idle_ui_defaults()
        finally:
            self.root.after(1000, self._tick_status)

    def _read_config(self) -> SupervisorConfig:
        duration_minutes = int(self.duration_var.get())
        idle_seconds = int(self.idle_var.get())
        user_idle_seconds = int(self.user_idle_var.get())
        poll_seconds = int(self.poll_var.get())
        cooldown_seconds = int(self.cooldown_var.get())
        if duration_minutes <= 0 or idle_seconds <= 0 or user_idle_seconds <= 0 or poll_seconds <= 0 or cooldown_seconds <= 0:
            raise RuntimeError("Duration, idle thresholds, poll interval, and cooldown must be positive integers.")
        return SupervisorConfig(
            duration_minutes=duration_minutes,
            idle_seconds=idle_seconds,
            user_idle_seconds=user_idle_seconds,
            poll_seconds=poll_seconds,
            nudge_cooldown_seconds=cooldown_seconds,
        )

    def _read_bridge(self) -> DesktopCodexBridge:
        title_filter = self.window_title_var.get().strip()
        if not title_filter:
            raise RuntimeError("Window title filter cannot be empty.")
        monitor_ratio = float(self.monitor_ratio_var.get())
        if not 0.2 <= monitor_ratio <= 0.95:
            raise RuntimeError("Monitor upper ratio must be between 0.20 and 0.95.")
        input_offset = self._input_offset if self._input_offset is not None else (0, 0)
        return DesktopCodexBridge(
            title_filter=title_filter,
            input_offset=input_offset,
            monitor_ratio=monitor_ratio,
            excluded_titles=(self.root.title(),),
        )

    def _start_capture_countdown(self) -> None:
        self._capture_countdown_active = True
        self._capture_deadline_monotonic = time.monotonic() + self.CAPTURE_DELAY_SECONDS
        self._update_capture_countdown()

    def _update_capture_countdown(self) -> None:
        if not self._capture_countdown_active:
            self.capture_countdown_var.set("Ready")
            self.capture_progress["value"] = 0.0
            return
        remaining = max(0.0, self._capture_deadline_monotonic - time.monotonic())
        self.capture_countdown_var.set(self._format_seconds(remaining))
        self.capture_progress["value"] = self._progress_value(remaining, float(self.CAPTURE_DELAY_SECONDS))
        if remaining > 0:
            self.root.after(100, self._update_capture_countdown)

    def _finish_capture_countdown(self) -> None:
        self._capture_countdown_active = False
        self.capture_countdown_var.set("Ready")
        self.capture_progress["value"] = 0.0

    def capture_input_point(self) -> None:
        if IMPORT_ERROR is not None:
            messagebox.showerror("Missing dependency", f"Install requirements first: {IMPORT_ERROR}")
            return
        if self._capture_countdown_active:
            messagebox.showinfo("Capture running", "An input-point capture countdown is already in progress.")
            return
        self._append_log("Capture armed. Put the mouse over the Codex input box; sampling in 5 seconds.")
        self._start_capture_countdown()

        def worker() -> None:
            try:
                time.sleep(self.CAPTURE_DELAY_SECONDS)
                title_filter = self.window_title_var.get().strip()
                if not title_filter:
                    raise RuntimeError("Window title filter cannot be empty.")
                bridge = DesktopCodexBridge(title_filter, (0, 0), float(self.monitor_ratio_var.get()))
                offset = bridge.capture_relative_mouse_position()
            except Exception as exc:
                self.root.after(0, self._finish_capture_countdown)
                self.root.after(0, lambda: messagebox.showerror("Capture failed", str(exc)))
                return

            def apply() -> None:
                self._finish_capture_countdown()
                self._input_offset = offset
                self.input_point_var.set(f"{offset[0]}, {offset[1]}")
                self._append_log(f"Captured input point at relative offset {offset[0]}, {offset[1]}.")

            self.root.after(0, apply)

        threading.Thread(target=worker, daemon=True).start()

    def start_session(self) -> None:
        if self._worker is not None and self._worker.is_alive():
            messagebox.showinfo("Running", "A session is already active.")
            return
        try:
            config = self._read_config()
            bridge = self._read_bridge()
            prompt = self._get_prompt()
            if not prompt:
                raise RuntimeError("Continuation prompt cannot be empty.")
            if not self.dry_run_var.get() and self._input_offset is None:
                raise RuntimeError("Capture the input point first, or enable dry run mode.")
            target_window = bridge.find_window()
        except Exception as exc:
            messagebox.showerror("Cannot start", str(exc))
            return

        self._worker = SupervisorWorker(
            config=config,
            bridge=bridge,
            prompt=prompt,
            send_mode=self.send_mode_var.get(),
            dry_run=bool(self.dry_run_var.get()),
            user_activity=WindowsUserActivity(),
            log_fn=self._append_log,
            status_fn=self._update_status,
        )
        self._active_config = config
        mode_label = "dry run" if self.dry_run_var.get() else "live send"
        self._append_log(f"Starting session in {mode_label} mode against window '{target_window.title}'.")
        self._worker.start()

    def stop_session(self) -> None:
        if self._worker is None:
            return
        self._worker.stop()
        self._active_config = None


def main() -> None:
    root = tk.Tk()
    app = CodexSupervisorApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
