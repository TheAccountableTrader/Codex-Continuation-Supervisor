# Platform Notes

## Current status

The repository is structured so that the supervision rules are portable, but the desktop automation app currently runs only on Windows.

## Windows-specific code

The following behavior is Windows-specific in `codex_supervisor_app.py`:

- Local user idle detection via `GetLastInputInfo`
- Window restore and focus management via `user32`
- Assumptions about Windows desktop window behavior during focus/click automation

## Portable code

The following modules are expected to work across platforms without change:

- `src/codex_supervisor.py`
- `src/codex_supervisor_profiles.py`
- `tests/test_codex_supervisor.py`
- `tests/test_codex_supervisor_profiles.py`

## Porting strategy

To support macOS or Linux, the recommended next step is to separate the desktop automation layer behind a small bridge interface:

1. Keep session and profile logic unchanged.
2. Move idle detection, window discovery, screenshot capture, and input dispatch into OS-specific implementations.
3. Select the correct implementation at startup based on the platform.
4. Add platform-targeted smoke tests for automation behavior.
