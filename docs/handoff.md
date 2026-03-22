# Handoff Notes

This repository contains a desktop automation tool for nudging Codex when the Codex desktop window appears idle for a configured amount of time.

## Primary files

- `codex_supervisor_app.py`
- `src/codex_supervisor.py`
- `src/codex_supervisor_profiles.py`
- `launch_codex_supervisor.cmd`
- `tests/test_codex_supervisor.py`
- `tests/test_codex_supervisor_profiles.py`

## Confirmed behavior

- Finds a desktop window whose title contains a configured Codex title string.
- Watches the upper portion of that window for visual inactivity using screenshots.
- Captures a relative click coordinate inside the Codex window for the input box.
- Waits for both Codex idle time and local user idle time thresholds.
- Pastes a configured continuation prompt.
- Sends with either `Enter` or `Ctrl+Enter`.
- Repeats at intervals, subject to cooldown.
- Stops automatically after a configured session duration.
- Supports dry-run mode and a test-send button.
