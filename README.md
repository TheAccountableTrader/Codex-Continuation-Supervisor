# Codex Continuation Supervisor

Codex Continuation Supervisor is a Windows desktop helper that watches a Codex window for visual inactivity and nudges it with a continuation prompt when both Codex and the local machine have been idle long enough.

## Repository layout

- `codex_supervisor_app.py`: Tk desktop application.
- `src/codex_supervisor.py`: session timing and nudge rules.
- `src/codex_supervisor_profiles.py`: profile persistence.
- `tests/`: unit tests for supervisor logic and profile storage.
- `launch_codex_supervisor.cmd`: portable launcher that prefers a local virtual environment.

## Setup

```powershell
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Run

```powershell
launch_codex_supervisor.cmd
```

## GUI walkthrough

### Main window

![Codex Continuation Supervisor main window](docs/images/gui-overview.png)

### Highlighted areas

![Codex Continuation Supervisor highlighted interface](docs/images/gui-highlights.png)

## What the GUI does

- Session setup lets you choose the target window title, session duration, idle thresholds, monitor ratio, and cooldown timing.
- Profiles let you save and reload repeatable supervisor presets, including prompt text and the captured input point.
- Input capture records the click location for the Codex input box, with an inline 5-second visual countdown beside the capture button.
- Send mode controls whether prompts submit with `Enter` or `Ctrl+Enter`, and dry run lets you validate behavior without typing into Codex.
- Status and countdown panels show why the app is waiting, whether it is eligible to nudge, and how much time remains on each gating condition.
- Prompt and event log help you customize the continuation instruction and inspect what the supervisor is doing in real time.

## Test

```powershell
.venv\Scripts\python.exe -m pytest
```

## Notes

- Saved profiles live in `config/codex_supervisor_profiles.json`.
- The launcher and docs do not depend on user-specific absolute paths.

## Platform support

This project currently targets Windows desktop automation.

### Windows-specific pieces

- `codex_supervisor_app.py` uses `ctypes.windll` and `GetLastInputInfo` to detect local user idle time.
- The desktop window focus logic uses Windows `user32` calls such as `ShowWindow`, `BringWindowToTop`, and `SetWindowPos`.
- The tested runtime flow assumes Windows window management behavior for Codex desktop automation.

### Potentially portable pieces

- `src/codex_supervisor.py` contains the idle, cooldown, and session timing rules and is platform-neutral.
- `src/codex_supervisor_profiles.py` contains JSON profile persistence and is platform-neutral.
- The tests in `tests/` cover the portable logic and profile storage.

### What would be needed for macOS or Linux

- Replace the Windows idle-time implementation with a platform-specific adapter for each OS.
- Replace the window activation and focus code with macOS/Linux equivalents.
- Validate screenshot capture and input automation behavior for the Codex desktop app on those platforms.
- Keep the core supervisor logic unchanged and move OS-specific automation behind a small interface layer.
