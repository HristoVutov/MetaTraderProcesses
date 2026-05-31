"""MT5 history snapshot publishing for running trading accounts."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, Optional, TYPE_CHECKING

import MetaTrader5 as mt5

if TYPE_CHECKING:
    try:
        from MetaTraderProcesses.mt5.trader import MT5Trader
        from MetaTraderProcesses.storage.mongodb_client import MongoDBClient
    except ModuleNotFoundError:
        from mt5.trader import MT5Trader
        from storage.mongodb_client import MongoDBClient

logger = logging.getLogger(__name__)


def _to_jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat()
    if hasattr(value, "_asdict"):
        return {key: _to_jsonable(item) for key, item in value._asdict().items()}
    if isinstance(value, dict):
        return {str(key): _to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_to_jsonable(item) for item in value]
    return str(value)


def _time_from_epoch_fields(items: Iterable[Dict[str, Any]]) -> list[Dict[str, Any]]:
    payload = []
    for item in items:
        converted = dict(item)
        for key in ("time", "time_msc", "time_setup", "time_done"):
            raw = converted.get(key)
            if isinstance(raw, (int, float)) and raw > 0:
                divisor = 1000 if key.endswith("_msc") else 1
                converted[f"{key}_iso"] = datetime.fromtimestamp(raw / divisor, timezone.utc).isoformat()
        payload.append(converted)
    return payload


def _limit_recent(items: list[Dict[str, Any]], max_items: int) -> tuple[list[Dict[str, Any]], int]:
    if max_items <= 0 or len(items) <= max_items:
        return items, 0
    dropped_count = len(items) - max_items
    return items[-max_items:], dropped_count


def export_account_history_snapshot(
    account_id: str,
    trader: "MT5Trader",
    days: int,
    max_items: int = 2000,
) -> Dict[str, Any]:
    """Read account info, open state, and recent MT5 history from the active trader."""
    safe_days = max(1, int(days))
    safe_max_items = max(1, int(max_items))
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=safe_days)

    trader._ensure_connection()
    start_mt5 = trader._mt5_time(start)
    end_mt5 = trader._mt5_time(now)

    account_info = mt5.account_info()
    if account_info is None:
        code, message = mt5.last_error()
        raise RuntimeError(f"MetaTrader5 account_info failed ({code}): {message}")

    positions = _time_from_epoch_fields(_to_jsonable(mt5.positions_get() or ()))
    orders = _time_from_epoch_fields(_to_jsonable(mt5.orders_get() or ()))
    deals = _time_from_epoch_fields(_to_jsonable(mt5.history_deals_get(start_mt5, end_mt5) or ()))
    history_orders = _time_from_epoch_fields(_to_jsonable(mt5.history_orders_get(start_mt5, end_mt5) or ()))

    deals, dropped_deals = _limit_recent(deals, safe_max_items)
    history_orders, dropped_history_orders = _limit_recent(history_orders, safe_max_items)

    return {
        "captured_at": now.isoformat(),
        "account_id": account_id,
        "login": trader.login,
        "server": trader.server,
        "source": "mt5-service-history-loop",
        "range": {
            "from": start.isoformat(),
            "to": now.isoformat(),
            "days": safe_days,
        },
        "account_info": _to_jsonable(account_info),
        "positions": positions,
        "orders": orders,
        "deals": deals,
        "history_orders": history_orders,
        "metadata": {
            "exporter": "mt5-service-history-loop",
            "max_items": safe_max_items,
            "dropped_deals": dropped_deals,
            "dropped_history_orders": dropped_history_orders,
        },
    }


async def publish_account_history_snapshot(
    account_id: str,
    trader: "MT5Trader",
    mongodb_client: "MongoDBClient",
    days: int,
    max_items: int = 2000,
    loop: Optional[asyncio.AbstractEventLoop] = None,
) -> bool:
    """Export a snapshot and push it to the backend agent-history endpoint."""
    if loop is None:
        loop = asyncio.get_running_loop()

    snapshot = await loop.run_in_executor(
        None,
        export_account_history_snapshot,
        account_id,
        trader,
        days,
        max_items,
    )
    success = await loop.run_in_executor(
        None,
        mongodb_client.post_history_snapshot,
        account_id,
        snapshot,
    )

    if success:
        logger.info(
            "Published MT5 history snapshot account=%s deals=%d history_orders=%d positions=%d",
            account_id,
            len(snapshot.get("deals", [])),
            len(snapshot.get("history_orders", [])),
            len(snapshot.get("positions", [])),
        )

    return success


__all__ = [
    "export_account_history_snapshot",
    "publish_account_history_snapshot",
]
