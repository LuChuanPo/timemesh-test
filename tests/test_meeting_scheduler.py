"""
Unit tests for Module B: Meeting Time Recommendation Algorithm
"""

from __future__ import annotations

import pytest
from datetime import datetime, timezone, timedelta
from unittest.mock import patch

from meeting_scheduler import (
    Participant,
    MeetingSuggestRequest,
    MeetingSuggestResponse,
    TimeSlot,
    _parse_work_minutes,
    _is_in_work_hours,
    _is_sleeping,
    _compute_slot,
    suggest_meeting_times,
    SLEEP_START_HOUR,
    SLEEP_END_HOUR,
    TOP_N,
)


# ---------------------------------------------------------------------------
# Helper factories
# ---------------------------------------------------------------------------

def make_participant(
    name: str = "Alice",
    timezone: str = "UTC",
    work_start: str = "09:00",
    work_end: str = "18:00",
) -> Participant:
    return Participant(name=name, timezone=timezone, work_start=work_start, work_end=work_end)


def fixed_utc(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# _parse_work_minutes
# ---------------------------------------------------------------------------

class TestParseWorkMinutes:
    def test_nine_am(self):
        assert _parse_work_minutes("09:00") == 540

    def test_six_pm(self):
        assert _parse_work_minutes("18:00") == 1080

    def test_midnight(self):
        assert _parse_work_minutes("00:00") == 0

    def test_end_of_day(self):
        assert _parse_work_minutes("23:59") == 1439

    def test_half_hour(self):
        assert _parse_work_minutes("10:30") == 630


# ---------------------------------------------------------------------------
# _is_in_work_hours
# ---------------------------------------------------------------------------

class TestIsInWorkHours:
    def _make_local(self, hour: int, minute: int = 0) -> datetime:
        return datetime(2026, 1, 15, hour, minute, tzinfo=timezone.utc)

    def test_within_work_hours(self):
        dt = self._make_local(10, 0)
        assert _is_in_work_hours(dt, "09:00", "18:00") is True

    def test_at_work_start(self):
        dt = self._make_local(9, 0)
        assert _is_in_work_hours(dt, "09:00", "18:00") is True

    def test_at_work_end_excluded(self):
        dt = self._make_local(18, 0)
        assert _is_in_work_hours(dt, "09:00", "18:00") is False

    def test_before_work_start(self):
        dt = self._make_local(8, 59)
        assert _is_in_work_hours(dt, "09:00", "18:00") is False

    def test_after_work_end(self):
        dt = self._make_local(18, 1)
        assert _is_in_work_hours(dt, "09:00", "18:00") is False


# ---------------------------------------------------------------------------
# _is_sleeping
# ---------------------------------------------------------------------------

class TestIsSleeping:
    def _make_local(self, hour: int) -> datetime:
        return datetime(2026, 1, 15, hour, 0, tzinfo=timezone.utc)

    def test_midnight_is_sleeping(self):
        assert _is_sleeping(self._make_local(0)) is True

    def test_3am_is_sleeping(self):
        assert _is_sleeping(self._make_local(3)) is True

    def test_6am_is_sleeping(self):
        assert _is_sleeping(self._make_local(6)) is True

    def test_7am_is_awake(self):
        assert _is_sleeping(self._make_local(7)) is False

    def test_noon_is_awake(self):
        assert _is_sleeping(self._make_local(12)) is False

    def test_22pm_is_awake(self):
        assert _is_sleeping(self._make_local(22)) is False

    def test_23pm_is_sleeping(self):
        assert _is_sleeping(self._make_local(23)) is True


# ---------------------------------------------------------------------------
# _compute_slot
# ---------------------------------------------------------------------------

class TestComputeSlot:
    def test_single_participant_in_work(self):
        # UTC slot = 09:00, participant UTC timezone 09:00-18:00
        utc_start = fixed_utc(2026, 1, 15, 9)
        p = make_participant(name="Alice", timezone="UTC", work_start="09:00", work_end="18:00")
        slot = _compute_slot(utc_start, [p])

        assert slot.participants_in_work == 1
        assert slot.participants_not_sleeping == 1
        assert slot.comfort_score == pytest.approx(1.0, abs=1e-4)

    def test_single_participant_sleeping(self):
        # UTC slot at 02:00 — participant in UTC is sleeping (02:00 < 07:00)
        utc_start = fixed_utc(2026, 1, 15, 2)
        p = make_participant(name="Alice", timezone="UTC", work_start="09:00", work_end="18:00")
        slot = _compute_slot(utc_start, [p])

        assert slot.participants_in_work == 0
        assert slot.participants_not_sleeping == 0
        assert slot.comfort_score == 0.0

    def test_two_participants_one_in_work(self):
        # UTC slot at 09:00
        # Alice: UTC, 09:00-18:00 → in work
        # Bob: Asia/Shanghai (UTC+8), local=17:00, work 09:00-18:00 → in work? 17:00 < 18:00 → yes
        utc_start = fixed_utc(2026, 1, 15, 9)
        participants = [
            make_participant("Alice", "UTC", "09:00", "18:00"),
            make_participant("Bob", "Asia/Shanghai", "09:00", "18:00"),
        ]
        slot = _compute_slot(utc_start, participants)
        assert slot.participants_in_work == 2
        assert slot.total_participants == 2

    def test_comfort_score_formula(self):
        # Manually verify the formula
        utc_start = fixed_utc(2026, 1, 15, 14)  # UTC 14:00
        # Alice UTC: in work (09-18), not sleeping
        # Bob: America/New_York (UTC-5), local=09:00, in work (09-18), not sleeping
        participants = [
            make_participant("Alice", "UTC", "09:00", "18:00"),
            make_participant("Bob", "America/New_York", "09:00", "18:00"),
        ]
        slot = _compute_slot(utc_start, participants)
        expected = (2 / 2) * 0.7 + (2 / 2) * 0.3
        assert slot.comfort_score == pytest.approx(expected, abs=1e-4)

    def test_utc_start_and_end_format(self):
        utc_start = fixed_utc(2026, 1, 15, 10)
        p = make_participant()
        slot = _compute_slot(utc_start, [p])
        assert slot.utc_start == "2026-01-15T10:00:00Z"
        assert slot.utc_end == "2026-01-15T11:00:00Z"

    def test_local_times_populated(self):
        utc_start = fixed_utc(2026, 1, 15, 8)
        p = make_participant("Alice", "Asia/Shanghai", "09:00", "18:00")
        slot = _compute_slot(utc_start, [p])
        assert len(slot.local_times) == 1
        entry = slot.local_times[0]
        assert entry.name == "Alice"
        assert entry.timezone == "Asia/Shanghai"
        # Shanghai is UTC+8, so 08:00 UTC = 16:00 local
        assert "16:00" in entry.local_time


# ---------------------------------------------------------------------------
# Participant validation
# ---------------------------------------------------------------------------

class TestParticipantValidation:
    def test_valid_participant(self):
        p = Participant(name="Alice", timezone="UTC", work_start="09:00", work_end="18:00")
        assert p.name == "Alice"

    def test_invalid_timezone(self):
        with pytest.raises(Exception, match="Unknown timezone"):
            Participant(name="X", timezone="Fake/Zone", work_start="09:00", work_end="18:00")

    def test_work_end_before_start_raises(self):
        with pytest.raises(Exception):
            Participant(name="X", timezone="UTC", work_start="18:00", work_end="09:00")

    def test_invalid_time_format(self):
        with pytest.raises(Exception):
            Participant(name="X", timezone="UTC", work_start="9:0", work_end="18:00")

    def test_extreme_utc_minus_12(self):
        p = Participant(name="Baker", timezone="Etc/GMT+12", work_start="08:00", work_end="17:00")
        assert p.timezone == "Etc/GMT+12"

    def test_extreme_utc_plus_14(self):
        p = Participant(name="Kiritimati", timezone="Pacific/Kiritimati", work_start="08:00", work_end="17:00")
        assert p.timezone == "Pacific/Kiritimati"


# ---------------------------------------------------------------------------
# MeetingSuggestRequest validation
# ---------------------------------------------------------------------------

class TestMeetingSuggestRequestValidation:
    def test_empty_participants_raises(self):
        with pytest.raises(Exception):
            MeetingSuggestRequest(participants=[])

    def test_single_participant_valid(self):
        req = MeetingSuggestRequest(participants=[make_participant()])
        assert len(req.participants) == 1


# ---------------------------------------------------------------------------
# suggest_meeting_times (main integration tests)
# ---------------------------------------------------------------------------

class TestSuggestMeetingTimes:
    def _fixed_now(self, hour: int = 6) -> datetime:
        """Return a fixed UTC datetime for deterministic testing."""
        return datetime(2026, 1, 15, hour, 0, tzinfo=timezone.utc)

    def test_returns_at_most_top_n(self):
        with patch("meeting_scheduler.datetime") as mock_dt:
            mock_dt.now.return_value = self._fixed_now()
            mock_dt.side_effect = lambda *a, **kw: datetime(*a, **kw)

            req = MeetingSuggestRequest(participants=[make_participant()])
            result = suggest_meeting_times(req)
            assert len(result.slots) <= TOP_N

    def test_returns_exactly_five_for_single_utc_participant(self):
        req = MeetingSuggestRequest(participants=[make_participant("Alice", "UTC", "09:00", "18:00")])
        result = suggest_meeting_times(req)
        assert len(result.slots) == TOP_N

    def test_slots_sorted_by_comfort_score_descending(self):
        req = MeetingSuggestRequest(participants=[make_participant("Alice", "UTC", "09:00", "18:00")])
        result = suggest_meeting_times(req)
        scores = [s.comfort_score for s in result.slots]
        assert scores == sorted(scores, reverse=True)

    def test_no_sleeping_slots_returned(self):
        """All returned slots should have at least one participant not sleeping."""
        req = MeetingSuggestRequest(participants=[make_participant("Alice", "UTC", "09:00", "18:00")])
        result = suggest_meeting_times(req)
        for slot in result.slots:
            assert slot.participants_not_sleeping > 0

    def test_no_working_hours_overlap_all_awake(self):
        """Two participants with zero work-hours overlap — best score is 0.3 (awake)."""
        participants = [
            make_participant("A", "UTC", "09:00", "12:00"),
            make_participant("B", "Pacific/Auckland", "09:00", "12:00"),  # UTC+13/+12
        ]
        req = MeetingSuggestRequest(participants=participants)
        result = suggest_meeting_times(req)
        assert len(result.slots) > 0
        # Top slot should have positive comfort_score (someone is awake)
        assert result.slots[0].comfort_score > 0

    def test_dst_timezone_handled(self):
        """America/New_York switches between -05:00 and -04:00; should not raise."""
        req = MeetingSuggestRequest(participants=[
            make_participant("A", "America/New_York", "09:00", "18:00"),
        ])
        result = suggest_meeting_times(req)
        assert len(result.slots) == TOP_N

    def test_multiple_participants_cross_timezone(self):
        """3 participants across UTC, Asia/Shanghai, America/Los_Angeles."""
        participants = [
            make_participant("London", "Europe/London", "09:00", "18:00"),
            make_participant("Shanghai", "Asia/Shanghai", "09:00", "18:00"),
            make_participant("LA", "America/Los_Angeles", "09:00", "18:00"),
        ]
        req = MeetingSuggestRequest(participants=participants)
        result = suggest_meeting_times(req)
        assert len(result.slots) == TOP_N
        for slot in result.slots:
            assert slot.total_participants == 3
            assert 0.0 <= slot.comfort_score <= 1.0

    def test_slot_fields_populated(self):
        req = MeetingSuggestRequest(participants=[make_participant()])
        result = suggest_meeting_times(req)
        slot = result.slots[0]
        assert slot.utc_start.endswith("Z")
        assert slot.utc_end.endswith("Z")
        assert len(slot.local_times) == 1
        assert slot.local_times[0].name == "Alice"

    def test_utc_participant_uses_utc_timezone(self):
        """A participant in UTC should have local_time == utc_start."""
        req = MeetingSuggestRequest(participants=[make_participant("X", "UTC", "09:00", "18:00")])
        result = suggest_meeting_times(req)
        slot = result.slots[0]
        # UTC local time should match UTC start (format differs slightly)
        utc_start_prefix = slot.utc_start[:13]  # "2026-01-15T10"
        local_time = slot.local_times[0].local_time
        assert utc_start_prefix in local_time
