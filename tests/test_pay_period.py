from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

from bot import ledger, pay_period as pp
from bot.settlement import settle_admin_balance
from bot.storage import Storage

ADMIN = 1


def span(period: pp.PayPeriod) -> tuple[date, date]:
    return period.date_from, period.date_to


class EarlyPayoutTest(unittest.TestCase):
    def test_december_closes_on_29th(self) -> None:
        period = pp.completed_pay_period(date(2026, 12, 29))
        self.assertEqual(span(period), (date(2026, 12, 16), date(2026, 12, 29)))
        self.assertEqual(period.next_payout, date(2026, 12, 30))
        self.assertEqual(period.half_label, "16–29.12.2026")
        self.assertIsNone(pp.completed_pay_period(date(2026, 12, 31)))
        self.assertFalse(pp.is_half_month_closing_day(date(2026, 12, 31)))

    def test_payroll_on_payout_day_shows_paid_period(self) -> None:
        period = pp.current_pay_period(date(2026, 12, 30))
        self.assertEqual(span(period), (date(2026, 12, 16), date(2026, 12, 29)))

    def test_january_starts_on_30_december(self) -> None:
        for today in (date(2026, 12, 31), date(2027, 1, 1), date(2027, 1, 15)):
            period = pp.current_pay_period(today)
            self.assertEqual(span(period), (date(2026, 12, 30), today))
            self.assertEqual(period.cycle_key, "2027-01-h1")
            self.assertEqual(period.next_payout, date(2027, 1, 16))
            self.assertEqual(period.half_label, "30.12–15.01.2027")
        unpaid = pp.unpaid_pay_period(date(2027, 1, 16))
        self.assertEqual(span(unpaid), (date(2026, 12, 30), date(2027, 1, 15)))

    def test_settlement_days(self) -> None:
        start = date(2026, 12, 1)
        days = [start + timedelta(days=n) for n in range(78)]
        self.assertEqual([day for day in days if pp.is_settlement_day(day)], [
            date(2026, 12, 1), date(2026, 12, 16), date(2026, 12, 30),
            date(2027, 1, 16), date(2027, 2, 1), date(2027, 2, 16),
        ])

    def test_regular_months_unchanged(self) -> None:
        period = pp.completed_pay_period(date(2027, 1, 31))
        self.assertEqual(span(period), (date(2027, 1, 16), date(2027, 1, 31)))
        self.assertEqual(period.next_payout, date(2027, 2, 1))
        first = pp.current_pay_period(date(2027, 2, 1))
        self.assertEqual(first.half_label, "1–15.02.2027")
        self.assertEqual(span(first), (date(2027, 2, 1), date(2027, 2, 1)))


class EarlyPayoutBalanceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        self.storage = Storage(Path(self.tmp.name) / "bot.db")
        self.settings = SimpleNamespace(
            settlement_timezone="Europe/Moscow", earnings_start_date=None
        )

    def tearDown(self) -> None:
        self.storage.close()
        self.tmp.cleanup()

    def add_shift(self, shift_id: int, start: str, gross: float) -> None:
        self.storage._conn.execute(
            """
            INSERT INTO shift_earnings (
                shift_id, telegram_id, langame_user_id, shift_start, shift_stop, bar_sales,
                bar_bonus, fixed_salary, gross_amount, synced_at
            ) VALUES (?, ?, 1, ?, ?, 0, 0, ?, ?, ?)
            """,
            (shift_id, ADMIN, start, start, gross, gross, start),
        )
        self.storage._conn.commit()

    def at(self, moment: datetime):
        moment = moment.replace(tzinfo=ZoneInfo("Europe/Moscow"))
        clock = SimpleNamespace(now=lambda tz=None: moment)
        return patch.multiple(
            ledger, datetime=clock, today_in_timezone=lambda _tz: moment.date()
        )

    def balance(self, moment: datetime) -> float:
        with self.at(moment):
            return ledger.get_admin_balance(self.storage, ADMIN, self.settings).balance

    def test_shift_opened_on_30th_survives_new_year(self) -> None:
        self.add_shift(1, "2026-12-16T14:00:00", 1000)
        self.add_shift(2, "2026-12-29T14:00:00", 2000)
        payout = datetime(2026, 12, 30, 13, 30)
        self.assertEqual(self.balance(payout), 3000)
        with self.at(payout):
            settled = settle_admin_balance(
                self.storage, ADMIN, self.settings,
                cycle_key="2026-12-30", settled_at=payout.isoformat(),
            )
        self.assertEqual(settled, 3000)
        self.assertEqual(self.balance(payout), 0)

        self.add_shift(3, "2026-12-30T14:00:00", 500)
        self.add_shift(4, "2026-12-31T14:00:00", 700)
        self.assertEqual(self.balance(datetime(2026, 12, 30, 23)), 500)
        self.assertEqual(self.balance(datetime(2027, 1, 1, 14)), 1200)
        self.assertEqual(self.balance(datetime(2027, 1, 16, 13)), 1200)


if __name__ == "__main__":
    unittest.main()
