from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from bot.config import Settings, get_settings
from bot.drink_stock import fetch_drink_stock, update_drink_alerts
from bot.langame_api import StockItem
from bot.storage import Storage
from bot.texts import drink_stock_alert


def _make_settings(tmp_path: Path, **overrides) -> Settings:
    defaults = dict(
        telegram_bot_token="test-token",
        langame_api_url="https://example.test",
        langame_api_token="api-token",
        fixed_salary=2500.0,
        fixed_shift_work=2000.0,
        fixed_cleaning=500.0,
        shift_standard_hours=12.0,
        bar_bonus_percent=20.0,
        database_path=tmp_path / "bot.db",
        manager_telegram_ids=frozenset({1}),
        developer_telegram_ids=frozenset(),
        settlement_timezone="Europe/Moscow",
        earnings_start_date=None,
    )
    defaults.update(overrides)
    return Settings(**defaults)


def test_default_threshold_is_8(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.delenv("DRINK_ALERT_THRESHOLD", raising=False)
    monkeypatch.delenv("DRINK_ALERTS_ENABLED", raising=False)
    settings = get_settings()
    assert settings.drink_alert_threshold == 8
    assert settings.drink_alerts_enabled is True


def test_update_drink_alerts_threshold_8_and_rearm(tmp_path: Path) -> None:
    storage = Storage(tmp_path / "bot.db")
    try:
        items = [
            StockItem(product_id=1, name="Липтон 0,5л", count=8, club_id=1),
            StockItem(product_id=2, name="Эвервесс 0,5л", count=9, club_id=1),
            StockItem(product_id=3, name="Добрый Кола 0,5л", count=0, club_id=1),
        ]
        fresh = update_drink_alerts(storage, items, threshold=8)
        assert [i.product_id for i in fresh] == [1, 3]

        for item in fresh:
            storage.mark_drink_stock_alert(item.product_id, item.name, item.count)

        # Already alerted items do not repeat.
        assert update_drink_alerts(storage, items, threshold=8) == []

        # Restocking above 8 re-arms the alert.
        restocked = [
            StockItem(product_id=1, name="Липтон 0,5л", count=20, club_id=1),
            StockItem(product_id=3, name="Добрый Кола 0,5л", count=5, club_id=1),
        ]
        assert update_drink_alerts(storage, restocked, threshold=8) == []
        assert storage.list_drink_stock_alert_ids() == {3}

        # Dropping back to 8 alerts again.
        dropped = [StockItem(product_id=1, name="Липтон 0,5л", count=8, club_id=1)]
        assert [i.product_id for i in update_drink_alerts(storage, dropped, threshold=8)] == [1]
    finally:
        storage.close()


def test_lowering_threshold_from_15_to_8_rearms_9_to_15(tmp_path: Path) -> None:
    storage = Storage(tmp_path / "bot.db")
    try:
        # Simulate items previously alerted at threshold=15.
        storage.mark_drink_stock_alert(10, "Липтон 0,5л", 15)
        storage.mark_drink_stock_alert(11, "Флэш 0,5л", 6)

        items = [
            StockItem(product_id=10, name="Липтон 0,5л", count=12, club_id=1),
            StockItem(product_id=11, name="Флэш 0,5л", count=6, club_id=1),
        ]
        # Item 10 (count=12 > 8) gets cleared; item 11 (count=6 <= 8) stays alerted without spam.
        assert update_drink_alerts(storage, items, threshold=8) == []
        assert storage.list_drink_stock_alert_ids() == {11}

        # When item 10 later drops to 8, it fires a fresh alert.
        later = [StockItem(product_id=10, name="Липтон 0,5л", count=8, club_id=1)]
        assert [i.product_id for i in update_drink_alerts(storage, later, threshold=8)] == [10]
    finally:
        storage.close()


def test_fetch_drink_stock_filters_inactive_and_staff_purchase(tmp_path: Path) -> None:
    api = MagicMock()
    api.get_club_ids.return_value = [1]
    api.get_active_product_ids.return_value = {1, 2, 3}
    api.get_stock.return_value = [
        StockItem(product_id=1, name="Добрый Кола 0,5л", count=8, club_id=1),
        StockItem(product_id=2, name="Липтон закуп", count=3, club_id=1),
        StockItem(product_id=3, name="Закупка для сотрудников", count=2, club_id=1),
        StockItem(product_id=4, name="Неактивный напиток", count=1, club_id=1),
    ]
    settings = _make_settings(tmp_path)
    items = fetch_drink_stock(api, settings)
    assert [i.product_id for i in items] == [1]


def test_drink_stock_alert_text() -> None:
    text = drink_stock_alert(
        [
            StockItem(product_id=1, name="Липтон 0,5л", count=8, club_id=1),
            StockItem(product_id=2, name="Адреналин 0,5л", count=0, club_id=1),
        ],
        threshold=8,
    )
    assert "остаток 8 шт. или меньше" in text
    assert "Адреналин 0,5л — осталось 0 шт." in text
    assert "Липтон 0,5л — осталось 8 шт." in text
