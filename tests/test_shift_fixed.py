from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

from bot.shift_fixed import billable_shift_hours, distribute_club_shift_fixed

SETTINGS = SimpleNamespace(
    settlement_timezone="Europe/Moscow",
    shift_standard_hours=12.0,
    fixed_shift_work=2000.0,
    fixed_cleaning=500.0,
)


def _shift(start: str, stop: str | None, shift_id: int = 1):
    return SimpleNamespace(
        id=shift_id,
        club_id=1,
        date_start=datetime.fromisoformat(start),
        date_stop=datetime.fromisoformat(stop) if stop else None,
    )


@pytest.mark.parametrize(
    ("start", "stop", "hours", "fixed_work"),
    [
        ("2027-01-02T14:00", "2027-01-03T08:00", 12.0, 2000.0),  # Saturday
        ("2027-01-03T14:20", "2027-01-04T04:30", 12.0, 2000.0),  # Sunday
        ("2027-01-05T14:20", "2027-01-06T03:25", 12.0, 2000.0),  # Tuesday
        ("2027-01-08T14:10", "2027-01-09T06:20", 12.0, 2000.0),  # Friday
        ("2027-01-08T16:00", "2027-01-09T05:00", 11.0, 1833.33),
        ("2027-01-08T15:00", "2027-01-09T02:00", 11.0, 1833.33),
        ("2026-12-19T14:01", "2026-12-20T06:20", 15.25, 2541.67),  # before the change
    ],
)
def test_paid_window(start: str, stop: str, hours: float, fixed_work: float) -> None:
    share = distribute_club_shift_fixed([_shift(start, stop)], SETTINGS)[1]
    assert share.worked_hours == hours
    assert share.fixed_work == fixed_work
    assert share.fixed_cleaning == 500.0


def test_shared_weekend_shift_never_exceeds_full_pay() -> None:
    shares = distribute_club_shift_fixed(
        [
            _shift("2027-01-08T14:00", "2027-01-08T21:00", 1),
            _shift("2027-01-08T21:00", "2027-01-09T07:00", 2),
        ],
        SETTINGS,
    )
    assert shares[1].fixed_work == 1000.0
    assert shares[2].fixed_work == 1000.0


def test_open_weekend_shift_stops_earning_at_three() -> None:
    shift = _shift("2027-01-08T14:00", None)
    until = datetime.fromisoformat("2027-01-09T06:00")
    assert billable_shift_hours(shift, SETTINGS, until=until) == 12.0
