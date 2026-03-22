from __future__ import annotations

from datetime import datetime, timedelta
import unittest

from src.codex_supervisor import (
    SupervisorConfig,
    create_state,
    idle_for,
    record_observation,
    register_nudge,
    remaining_for,
    session_complete,
    should_nudge,
)


class CodexSupervisorTests(unittest.TestCase):
    def test_observation_updates_last_activity_when_changed(self) -> None:
        start = datetime(2026, 3, 6, 12, 0, 0)
        state = create_state(start)
        now = start + timedelta(seconds=45)
        record_observation(state, now, changed=True, change_score=4.2)
        self.assertEqual(state.last_activity_at, now)
        self.assertEqual(state.last_change_score, 4.2)
        self.assertEqual(state.status, "active")

    def test_nudge_requires_idle_threshold(self) -> None:
        start = datetime(2026, 3, 6, 12, 0, 0)
        config = SupervisorConfig(duration_minutes=30, idle_seconds=180, user_idle_seconds=30, poll_seconds=10, nudge_cooldown_seconds=120)
        state = create_state(start)
        record_observation(state, start + timedelta(seconds=60), changed=False, change_score=0.1)
        self.assertFalse(should_nudge(state, config, start + timedelta(seconds=120), user_idle_seconds=45))
        self.assertTrue(should_nudge(state, config, start + timedelta(seconds=181), user_idle_seconds=45))

    def test_nudge_requires_user_idle_threshold(self) -> None:
        start = datetime(2026, 3, 6, 12, 0, 0)
        config = SupervisorConfig(duration_minutes=30, idle_seconds=60, user_idle_seconds=30, poll_seconds=10, nudge_cooldown_seconds=120)
        state = create_state(start)
        self.assertFalse(should_nudge(state, config, start + timedelta(seconds=61), user_idle_seconds=10))
        self.assertTrue(should_nudge(state, config, start + timedelta(seconds=61), user_idle_seconds=31))

    def test_nudge_respects_cooldown(self) -> None:
        start = datetime(2026, 3, 6, 12, 0, 0)
        config = SupervisorConfig(duration_minutes=30, idle_seconds=30, user_idle_seconds=20, poll_seconds=10, nudge_cooldown_seconds=120)
        state = create_state(start)
        register_nudge(state, start + timedelta(seconds=45), reason="test")
        self.assertFalse(should_nudge(state, config, start + timedelta(seconds=100), user_idle_seconds=25))
        self.assertTrue(should_nudge(state, config, start + timedelta(seconds=166), user_idle_seconds=25))

    def test_session_stops_after_duration(self) -> None:
        start = datetime(2026, 3, 6, 12, 0, 0)
        config = SupervisorConfig(duration_minutes=1, idle_seconds=30, user_idle_seconds=20, poll_seconds=10, nudge_cooldown_seconds=120)
        state = create_state(start)
        self.assertFalse(session_complete(state, config, start + timedelta(seconds=59)))
        self.assertTrue(session_complete(state, config, start + timedelta(seconds=60)))
        self.assertEqual(remaining_for(state, config, start + timedelta(seconds=90)), timedelta())

    def test_idle_for_uses_last_activity_timestamp(self) -> None:
        start = datetime(2026, 3, 6, 12, 0, 0)
        state = create_state(start)
        register_nudge(state, start + timedelta(seconds=15), reason="test")
        self.assertEqual(idle_for(state, start + timedelta(seconds=45)), timedelta(seconds=30))


if __name__ == "__main__":
    unittest.main()

