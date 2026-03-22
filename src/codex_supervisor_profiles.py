from __future__ import annotations

import json
from pathlib import Path


PROFILE_PATH = Path("config/codex_supervisor_profiles.json")


def load_profiles(path: Path = PROFILE_PATH) -> dict[str, dict[str, object]]:
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    profiles = data.get("profiles", {})
    if not isinstance(profiles, dict):
        return {}
    return {str(name): dict(value) for name, value in profiles.items() if isinstance(value, dict)}


def save_profiles(profiles: dict[str, dict[str, object]], path: Path = PROFILE_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"profiles": profiles}
    path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")

