from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta


@dataclass(slots=True)
class SupervisorConfig:
    duration_minutes: int = 30
    idle_seconds: int = 180
    user_idle_seconds: int = 30
    poll_seconds: int = 10
    nudge_cooldown_seconds: int = 120


@dataclass(slots=True)
class SupervisorState:
    started_at: datetime
    last_activity_at: datetime
    last_observation_at: datetime
    last_nudge_at: datetime | None = None
    nudge_count: int = 0
    last_change_score: float = 0.0
    status: str = "idle"
    events: list[str] = field(default_factory=list)


def create_state(now: datetime) -> SupervisorState:
    return SupervisorState(
        started_at=now,
        last_activity_at=now,
        last_observation_at=now,
        status="monitoring",
    )


def record_observation(state: SupervisorState, now: datetime, *, changed: bool, change_score: float) -> None:
    state.last_observation_at = now
    state.last_change_score = change_score
    if changed:
        state.last_activity_at = now
        state.status = "active"
    elif state.status == "active":
        state.status = "monitoring"


def should_nudge(state: SupervisorState, config: SupervisorConfig, now: datetime, *, user_idle_seconds: float) -> bool:
    if session_complete(state, config, now):
        return False
    if idle_for(state, now).total_seconds() < config.idle_seconds:
        return False
    if user_idle_seconds < config.user_idle_seconds:
        return False
    if state.last_nudge_at is None:
        return True
    return (now - state.last_nudge_at).total_seconds() >= config.nudge_cooldown_seconds


def register_nudge(state: SupervisorState, now: datetime, *, reason: str) -> None:
    state.last_nudge_at = now
    state.last_activity_at = now
    state.nudge_count += 1
    state.status = "nudged"
    state.events.append(f"{now.isoformat(timespec='seconds')} {reason}")
    if len(state.events) > 50:
        del state.events[:-50]


def idle_for(state: SupervisorState, now: datetime) -> timedelta:
    return now - state.last_activity_at


def elapsed_for(state: SupervisorState, now: datetime) -> timedelta:
    return now - state.started_at


def remaining_for(state: SupervisorState, config: SupervisorConfig, now: datetime) -> timedelta:
    remaining = timedelta(minutes=config.duration_minutes) - elapsed_for(state, now)
    if remaining.total_seconds() < 0:
        return timedelta()
    return remaining


def session_complete(state: SupervisorState, config: SupervisorConfig, now: datetime) -> bool:
    return elapsed_for(state, now) >= timedelta(minutes=config.duration_minutes)

