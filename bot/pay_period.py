from __future__ import annotations

import calendar
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from bot.emojis import e

FIRST_HALF_LAST_DAY = 15
SECOND_HALF_FIRST_DAY = 16

# Months whose second half is paid out early: (year, month) -> last paid day.
# Shifts opened after that day belong to the next month's first half.
EARLY_SECOND_HALF_LAST_DAY = {
    (2026, 12): 29,
}


@dataclass(frozen=True)
class PayPeriod:
    date_from: date
    date_to: date
    title: str
    next_payout: date
    half_label: str
    cycle_key: str


def today_in_timezone(tz_name: str) -> date:
    return datetime.now(ZoneInfo(tz_name)).date()


def last_day_of_month(day: date) -> int:
    return calendar.monthrange(day.year, day.month)[1]


def second_half_last_day(day: date) -> int:
    return EARLY_SECOND_HALF_LAST_DAY.get((day.year, day.month), last_day_of_month(day))


def _first_half_start(year: int, month: int) -> date:
    previous = date(year, month, 1) - timedelta(days=1)
    return previous.replace(day=second_half_last_day(previous)) + timedelta(days=1)


def _is_second_half_payout_day(day: date) -> bool:
    previous = day - timedelta(days=1)
    return previous.day == second_half_last_day(previous)


def _is_early_payout_day(day: date) -> bool:
    return day.day != 1 and _is_second_half_payout_day(day)


def is_first_half_day(day: date) -> bool:
    return day.day < SECOND_HALF_FIRST_DAY


def is_settlement_day(day: date) -> bool:
    return day.day == SECOND_HALF_FIRST_DAY or _is_second_half_payout_day(day)


def is_half_month_closing_day(day: date) -> bool:
    return day.day == FIRST_HALF_LAST_DAY or day.day == second_half_last_day(day)


def _next_month_first(day: date) -> date:
    if day.month == 12:
        return date(day.year + 1, 1, 1)
    return date(day.year, day.month + 1, 1)


def _period_for_first_half(year: int, month: int, *, date_to: int | None = None) -> PayPeriod:
    last_to = date_to if date_to is not None else FIRST_HALF_LAST_DAY
    day = date(year, month, 1)
    date_from = _first_half_start(year, month)
    date_end = day.replace(day=last_to)
    first = "1" if date_from == day else date_from.strftime("%d.%m")
    half_label = f"{first}–15.{day.strftime('%m.%Y')}"
    return PayPeriod(
        date_from=date_from,
        date_to=date_end,
        title=f"{e('money_bag')} Зарплата за {half_label}",
        next_payout=day.replace(day=SECOND_HALF_FIRST_DAY),
        half_label=half_label,
        cycle_key=f"{year}-{month:02d}-h1",
    )


def _period_for_second_half(year: int, month: int, *, date_to: int | None = None) -> PayPeriod:
    last = second_half_last_day(date(year, month, 1))
    last_to = date_to if date_to is not None else last
    day = date(year, month, 1)
    date_from = day.replace(day=SECOND_HALF_FIRST_DAY)
    date_end = day.replace(day=last_to)
    half_label = f"16–{last}.{day.strftime('%m.%Y')}"
    return PayPeriod(
        date_from=date_from,
        date_to=date_end,
        title=f"{e('money_bag')} Зарплата за {half_label}",
        next_payout=day.replace(day=last) + timedelta(days=1),
        half_label=half_label,
        cycle_key=f"{year}-{month:02d}-h2",
    )


def unpaid_pay_period(today: date, *, settled: bool = False) -> PayPeriod:
    """Period that still counts toward the live balance.

    On a payout day, keep the just-finished half-month until settlement runs.
    After that (or on other days) use the current half-month.
    """
    if is_settlement_day(today) and not settled:
        if today.day == SECOND_HALF_FIRST_DAY:
            return _period_for_first_half(today.year, today.month)
        previous = today - timedelta(days=1)
        return _period_for_second_half(previous.year, previous.month)
    return _open_pay_period(today)


def _open_pay_period(today: date) -> PayPeriod:
    if is_first_half_day(today):
        period = _period_for_first_half(today.year, today.month)
    elif today.day > second_half_last_day(today):
        next_month = _next_month_first(today)
        period = _period_for_first_half(next_month.year, next_month.month)
    else:
        period = _period_for_second_half(today.year, today.month)
    return replace(period, date_to=today)


def current_pay_period(today: date) -> PayPeriod:
    # On an early payout day the payroll must still show the period being paid.
    if _is_early_payout_day(today):
        return _period_for_second_half(today.year, today.month)
    return _open_pay_period(today)


def completed_pay_period(closing_day: date) -> PayPeriod | None:
    if closing_day.day == FIRST_HALF_LAST_DAY:
        return _period_for_first_half(closing_day.year, closing_day.month)
    if closing_day.day == second_half_last_day(closing_day):
        return _period_for_second_half(closing_day.year, closing_day.month)
    return None


def format_pay_period_header(period: PayPeriod) -> str:
    return (
        f"{period.title}\n"
        f"{e('date')} Период: {period.date_from.strftime('%d.%m.%Y')} — "
        f"{period.date_to.strftime('%d.%m.%Y')}\n"
        f"{e('money')} Выплата: {period.next_payout.strftime('%d.%m.%Y')}"
    )
