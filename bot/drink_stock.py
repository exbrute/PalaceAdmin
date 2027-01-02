from __future__ import annotations

import asyncio
import logging

from telegram.ext import ContextTypes

from bot.config import Settings
from bot.langame_api import LangameClient, StockItem, product_name_is_bar
from bot.shift_notify import notify_managers
from bot.storage import Storage
from bot.texts import drink_stock_alert

logger = logging.getLogger(__name__)

# Staff-purchase items («… закуп») are never restocked for guests.
STAFF_PURCHASE = "закуп"


def fetch_drink_stock(api: LangameClient, settings: Settings) -> list[StockItem]:
    club_ids = [settings.langame_club_id] if settings.langame_club_id else api.get_club_ids()
    active_ids = api.get_active_product_ids()
    items: list[StockItem] = []
    for club_id in club_ids:
        for item in api.get_stock(club_id):
            if (
                item.product_id in active_ids
                and product_name_is_bar(item.name)
                and STAFF_PURCHASE not in item.name.lower()
            ):
                items.append(item)
    return items


def update_drink_alerts(storage: Storage, items: list[StockItem], threshold: int) -> list[StockItem]:
    """Return low drinks not alerted yet; restocked drinks re-arm."""
    alerted = storage.list_drink_stock_alert_ids()
    fresh: list[StockItem] = []
    for item in items:
        if item.count <= threshold:
            if item.product_id not in alerted:
                fresh.append(item)
        elif item.product_id in alerted:
            storage.clear_drink_stock_alert(item.product_id)
    return fresh


async def poll_drink_stock(context: ContextTypes.DEFAULT_TYPE) -> None:
    settings: Settings = context.application.bot_data["settings"]
    api: LangameClient = context.application.bot_data["api"]
    storage: Storage = context.application.bot_data["storage"]
    try:
        items = await asyncio.to_thread(fetch_drink_stock, api, settings)
    except Exception as exc:
        logger.warning("Drink stock poll failed: %s", exc)
        return
    fresh = update_drink_alerts(storage, items, settings.drink_alert_threshold)
    if not fresh:
        return
    logger.info("Low drink stock alert: %s", ", ".join(item.name for item in fresh))
    if await notify_managers(context, drink_stock_alert(fresh, settings.drink_alert_threshold)):
        for item in fresh:
            storage.mark_drink_stock_alert(item.product_id, item.name, item.count)
