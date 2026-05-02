"""
Module B: Meeting Time Recommendation Algorithm

POST /api/meeting/suggest
Input:  List of participants (name, timezone, work_start, work_end)
Output: Top-5 time slots in next 7 days with utc_start/end, local_times, comfort_score

Scoring formula:
  comfort_score = (people_in_work_hours / total) * 0.7
                + (people_not_sleeping / total) * 0.3

Sleep window: 23:00–07:00 local time (exclusive of endpoints)
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, field_validator, model_validator


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

SLOT_DURATION_MINUTES = 60  # 1-hour slots
SLEEP_START_HOUR = 23       # 23:00 local
SLEEP_END_HOUR = 7          # 07:00 local (next day)
DAYS_AHEAD = 7
TOP_N = 5


# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------

class Participant(BaseModel):
    name: str
    timezone: str
    work_start: str  # "HH:MM" 24-hour format
    work_end: str    # "HH:MM" 24-hour format

    @field_validator("timezone")
    @classmethod
    def validate_iana(cls, v: str) -> str:
        v = v.strip()
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, KeyError):
            raise ValueError(f"Unknown timezone: {v!r}")
        return v

    @field_validator("work_start", "work_end", mode="before")
    @classmethod
    def validate_time_format(cls, v: str) -> str:
        v = str(v).strip()
        import re as _re
        if not _re.match(r"^\d{2}:\d{2}$", v):
            raise ValueError(f"Time must be HH:MM (two-digit hour and minute), got: {v!r}")
        h, m = map(int, v.split(":"))
        if not (0 <= h <= 23 and 0 <= m <= 59):
            raise ValueError(f"Time out of range: {v!r}")
        return v

    @model_validator(mode="after")
    def work_end_after_start(self) -> "Participant":
        sh, sm = map(int, self.work_start.split(":"))
        eh, em = map(int, self.work_end.split(":"))
        if (sh * 60 + sm) >= (eh * 60 + em):
            raise ValueError(
                f"work_end ({self.work_end}) must be after work_start ({self.work_start})"
            )
        return self


class MeetingSuggestRequest(BaseModel):
    participants: list[Participant]

    @field_validator("participants")
    @classmethod
    def at_least_one(cls, v: list[Participant]) -> list[Participant]:
        if not v:
            raise ValueError("participants list must not be empty")
        return v


class LocalTimeEntry(BaseModel):
    name: str
    timezone: str
    local_time: str  # ISO 8601 local datetime string
    in_work_hours: bool
    is_sleeping: bool


class TimeSlot(BaseModel):
    utc_start: str  # ISO 8601 UTC
    utc_end: str    # ISO 8601 UTC
    local_times: list[LocalTimeEntry]
    comfort_score: float
    participants_in_work: int
    participants_not_sleeping: int
    total_participants: int


class MeetingSuggestResponse(BaseModel):
    slots: list[TimeSlot]


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------

def _parse_work_minutes(time_str: str) -> int:
    """Convert 'HH:MM' to minutes since midnight."""
    h, m = map(int, time_str.split(":"))
    return h * 60 + m


def _is_in_work_hours(local_dt: datetime, work_start: str, work_end: str) -> bool:
    """True if local_dt falls within [work_start, work_end)."""
    current_minutes = local_dt.hour * 60 + local_dt.minute
    start_minutes = _parse_work_minutes(work_start)
    end_minutes = _parse_work_minutes(work_end)
    return start_minutes <= current_minutes < end_minutes


def _is_sleeping(local_dt: datetime) -> bool:
    """True if local_dt falls within the sleep window [23:00, 07:00) next day."""
    hour = local_dt.hour
    return hour >= SLEEP_START_HOUR or hour < SLEEP_END_HOUR


def _compute_slot(
    utc_start: datetime,
    participants: list[Participant],
) -> TimeSlot:
    """Compute scores and local times for a given UTC start time."""
    utc_end = utc_start + timedelta(minutes=SLOT_DURATION_MINUTES)
    total = len(participants)

    local_times: list[LocalTimeEntry] = []
    in_work_count = 0
    not_sleeping_count = 0

    for p in participants:
        zi = ZoneInfo(p.timezone)
        local_dt = utc_start.astimezone(zi)

        in_work = _is_in_work_hours(local_dt, p.work_start, p.work_end)
        sleeping = _is_sleeping(local_dt)

        if in_work:
            in_work_count += 1
        if not sleeping:
            not_sleeping_count += 1

        local_times.append(LocalTimeEntry(
            name=p.name,
            timezone=p.timezone,
            local_time=local_dt.isoformat(),
            in_work_hours=in_work,
            is_sleeping=sleeping,
        ))

    comfort_score = round(
        (in_work_count / total) * 0.7 + (not_sleeping_count / total) * 0.3,
        4,
    )

    return TimeSlot(
        utc_start=utc_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        utc_end=utc_end.strftime("%Y-%m-%dT%H:%M:%SZ"),
        local_times=local_times,
        comfort_score=comfort_score,
        participants_in_work=in_work_count,
        participants_not_sleeping=not_sleeping_count,
        total_participants=total,
    )


# ---------------------------------------------------------------------------
# Public API handler
# ---------------------------------------------------------------------------

def suggest_meeting_times(request: MeetingSuggestRequest) -> MeetingSuggestResponse:
    """
    Entry point for POST /api/meeting/suggest.

    Generates candidate 1-hour slots every 30 minutes for the next 7 days
    (starting from the next whole hour UTC), scores each, and returns the
    top-5 by comfort_score descending.

    Slots where ALL participants are sleeping (comfort_score == 0 and
    no one is in work hours) are pruned before final ranking.
    """
    now_utc = datetime.now(tz=timezone.utc)

    # Round up to next whole hour to avoid partial-hour slots
    if now_utc.minute > 0 or now_utc.second > 0:
        start_utc = now_utc.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    else:
        start_utc = now_utc.replace(second=0, microsecond=0)

    end_utc = start_utc + timedelta(days=DAYS_AHEAD)

    all_slots: list[TimeSlot] = []
    cursor = start_utc
    step = timedelta(minutes=30)

    while cursor < end_utc:
        slot = _compute_slot(cursor, request.participants)
        # Only include slots where at least someone is awake
        if slot.participants_not_sleeping > 0:
            all_slots.append(slot)
        cursor += step

    # Sort by comfort_score descending, then by utc_start ascending for ties
    all_slots.sort(key=lambda s: (-s.comfort_score, s.utc_start))

    return MeetingSuggestResponse(slots=all_slots[:TOP_N])
