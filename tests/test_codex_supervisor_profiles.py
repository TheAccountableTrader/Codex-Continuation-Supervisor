from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.codex_supervisor_profiles import load_profiles, save_profiles


class CodexSupervisorProfileTests(unittest.TestCase):
    def test_missing_profile_file_returns_empty_dict(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "profiles.json"
            self.assertEqual(load_profiles(path), {})

    def test_save_and_load_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "profiles.json"
            profiles = {
                "default": {
                    "window_title": "Codex",
                    "duration_minutes": "30",
                    "user_idle_seconds": "30",
                    "dry_run": True,
                    "prompt": "Continue working.",
                    "input_offset": [120, 640],
                }
            }
            save_profiles(profiles, path)
            loaded = load_profiles(path)
            self.assertEqual(loaded, profiles)
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertIn("profiles", payload)


if __name__ == "__main__":
    unittest.main()
