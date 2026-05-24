"""Trade signal execution logic.

This module handles:
- Executing trade signals on MT5
- Tracking trade executions
- Persisting trade state to MongoDB
"""

import asyncio
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, TYPE_CHECKING

try:
    from MetaTraderProcesses.models import TradeSignal, TradeExecution, TrackedTrade
    from MetaTraderProcesses.utils.formatting import (
        format_float as _format_float,
        format_float_list as _format_float_list,
        format_volume as _format_volume,
        parse_datetime as _parse_datetime,
    )
except ModuleNotFoundError:
    from models import TradeSignal, TradeExecution, TrackedTrade
    from utils.formatting import (
        format_float as _format_float,
        format_float_list as _format_float_list,
        format_volume as _format_volume,
        parse_datetime as _parse_datetime,
    )

if TYPE_CHECKING:
    try:
        from MetaTraderProcesses.mt5.trader import MT5Trader
    except ModuleNotFoundError:
        from mt5.trader import MT5Trader

logger = logging.getLogger(__name__)


async def execute_trade_signal(
    account_id: str,
    trader: "MT5Trader",
    signal: TradeSignal,
    mongodb_client: Any,
    loop: Optional[asyncio.AbstractEventLoop] = None
) -> Dict[str, Any]:
    """
    Execute a trade signal on MT5 and track the execution.

    This function:
    - Executes the trade signal on MT5
    - Tracks the execution results
    - Persists trade state to MongoDB

    Args:
        account_id: Account ID
        trader: MT5Trader instance
        signal: Trade signal to execute
        mongodb_client: MongoDB client instance
        loop: Event loop for async operations (optional, will use current loop if not provided)

    Returns:
        Dictionary containing execution results and metadata
    """
    if loop is None:
        loop = asyncio.get_running_loop()

    try:
        # Infer signal direction
        signal_direction = signal.infer_direction()
        direction_display = (signal_direction or "unknown").upper()

        # Execute trade on MT5
        executions: List[TradeExecution] = await loop.run_in_executor(None, trader.place_trade, signal)

        if not executions:
            raise RuntimeError("MetaTrader5 returned no executions for this signal")

        # Aggregate take profit levels
        aggregated_take_profits = list(executions[0].take_profit_levels or signal.take_profit)

        # Get return codes
        retcodes = sorted({execution.retcode for execution in executions})
        retcode_text = ", ".join(str(code) for code in retcodes) if retcodes else "n/a"

        summary_parts = [
            f"account={account_id}",
            f"symbol={signal.pair}",
            f"direction={direction_display}",
            f"entry={_format_float(signal.entry)}",
            f"stop={_format_float(signal.stop_loss)}",
            f"tp={_format_float_list(aggregated_take_profits)}",
            f"retcodes={retcode_text}",
            f"orders={len(executions)}",
            f"action={executions[0].action_label()}",
            f"order_type={executions[0].order_type_label()}",
            f"price={_format_float(executions[0].price)}",
        ]
        logger.info("Signal executed | %s", " ".join(summary_parts))

        # Emit execution details for each order at debug level
        for idx, execution in enumerate(executions, 1):
            order_ticket = execution.order or execution.deal
            ticket_text = str(order_ticket) if order_ticket else "n/a"
            position_text = str(execution.position) if execution.position else "n/a"

            tp_index = (
                execution.take_profit_index + 1
                if execution.take_profit_index is not None
                else idx
            )

            tp_display = (
                _format_float(execution.take_profit)
                if execution.take_profit is not None
                else "n/a"
            )

            logger.debug(
                "order_detail account=%s symbol=%s tp_index=%s ticket=%s position=%s "
                "volume=%s entry=%s tp=%s",
                account_id,
                signal.pair,
                tp_index,
                ticket_text,
                position_text,
                _format_volume(execution.volume),
                _format_float(execution.price),
                tp_display,
            )

        # Add broker comments
        comments = sorted(
            {execution.comment for execution in executions if execution.comment}
        )

        for comment in comments:
            logger.debug(
                "broker_comment account=%s symbol=%s comment=%s",
                account_id,
                signal.pair,
                comment,
            )

        # Track trades
        tracked_records: List[TrackedTrade] = []

        for loop_index, execution in enumerate(executions, 1):
            order_ticket = execution.order or execution.deal

            if not order_ticket and execution.position is None:
                logger.warning(
                    "Unable to register trade monitoring for %s leg %s: missing order/deal id",
                    signal.pair,
                    loop_index,
                )
                continue

            # Parse expiration if present
            expiration_value = execution.request.get("expiration")
            if isinstance(expiration_value, datetime):
                pending_expiration = expiration_value
            elif expiration_value:
                pending_expiration = _parse_datetime(str(expiration_value))
            else:
                pending_expiration = None

            # Create tracked trade record
            tracked_trade = TrackedTrade(
                chat_id=None,  # No chat ID in standalone service
                symbol=signal.pair,
                direction=direction_display,
                created_at=datetime.now(UTC),
                order_ticket=order_ticket,
                position_id=execution.position if execution.position else None,
                start_message_id=None,  # No message ID in standalone service
                take_profit=list(execution.take_profit_levels or aggregated_take_profits),
                stop_loss=execution.request.get("sl", signal.stop_loss),
                entry=execution.price,
                volume=execution.volume,
                target_tp_index=execution.take_profit_index,
                target_tp_price=execution.take_profit,
                image_path=None,  # No image path in standalone service
                pending_expiration=pending_expiration,
            )

            logger.info(
                "Trade created ticket=%s position=%s account=%s symbol=%s direction=%s entry=%s",
                order_ticket or execution.deal,
                execution.position,
                account_id,
                signal.pair,
                direction_display,
                _format_float(execution.price),
            )

            tracked_records.append(tracked_trade)

            # Persist tracked trade to MongoDB or update existing record status
            await _persist_tracked_trade(
                account_id,
                tracked_trade,
                signal.raw if hasattr(signal, "raw") else {},
                mongodb_client,
                loop,
                execution,
            )

        return {
            "success": True,
            "account_id": account_id,
            "executions": executions,
            "direction": direction_display,
            "retcodes": retcodes,
            "action_label": executions[0].action_label(),
            "order_type_label": executions[0].order_type_label(),
            "entry": signal.entry,
            "stop_loss": signal.stop_loss,
            "aggregated_take_profits": aggregated_take_profits,
            "tracked_trades": tracked_records,
        }

    except Exception as error:
        logger.exception("Failed to execute trade signal for %s: %s", account_id, error)
        return {
            "success": False,
            "account_id": account_id,
            "error": str(error),
        }


def _extract_trade_id(raw_signal: Dict[str, Any]) -> Optional[str]:
    """
    Extract a trade identifier from a raw signal payload.

    Args:
        raw_signal: Raw signal dictionary received from the WebSocket.

    Returns:
        String trade identifier if present, otherwise None.
    """
    if not isinstance(raw_signal, dict):
        return None

    payloads: List[Dict[str, Any]] = [raw_signal]
    for nested_key in ("trade", "data"):
        nested_value = raw_signal.get(nested_key)
        if isinstance(nested_value, dict):
            payloads.append(nested_value)

    candidate_keys = ("_id", "id", "trade_id", "tradeId")

    for payload in payloads:
        for key in candidate_keys:
            if key not in payload:
                continue

            value = payload[key]
            if isinstance(value, dict):
                for inner_key in ("$oid", "$uuid", "oid", "value"):
                    inner_value = value.get(inner_key)
                    if inner_value:
                        return str(inner_value)
            elif value is not None:
                return str(value)

    return None


async def _persist_tracked_trade(
    account_id: str,
    tracked_trade: TrackedTrade,
    raw_signal: Dict[str, Any],
    mongodb_client: Any,
    loop: Optional[asyncio.AbstractEventLoop] = None,
    execution: Optional[TradeExecution] = None
) -> None:
    """
    Persist a tracked trade to MongoDB.

    Args:
        account_id: Account ID
        tracked_trade: Tracked trade to persist
        raw_signal: Raw signal payload associated with the trade
        mongodb_client: MongoDB client instance
        loop: Event loop for async operations (optional, will use current loop if not provided)
        execution: Trade execution object containing deal, order, and request_id
    """
    if loop is None:
        loop = asyncio.get_running_loop()

    try:
        # Convert tracked trade to dictionary for MongoDB
        trade_data = {
            "account_id": account_id,
            "symbol": tracked_trade.symbol,
            "direction": tracked_trade.direction,
            "created_at": tracked_trade.created_at.isoformat() if tracked_trade.created_at else None,
            "order_ticket": tracked_trade.order_ticket,
            "position_id": tracked_trade.position_id,
            "take_profit": tracked_trade.take_profit,
            "stop_loss": tracked_trade.stop_loss,
            "entry": tracked_trade.entry,
            "status": "Open",
            "volume": tracked_trade.volume,
            "target_tp_index": tracked_trade.target_tp_index,
            "target_tp_price": tracked_trade.target_tp_price,
            "pending_expiration": tracked_trade.pending_expiration.isoformat() if tracked_trade.pending_expiration else None,
        }

        trade_id = _extract_trade_id(raw_signal)
        ticket = tracked_trade.order_ticket

        if trade_id and ticket is not None:
            # Extract deal, order, and request_id from execution
            deal = execution.deal if execution else None
            order = execution.order if execution else None
            request_id = execution.request_id if execution else None

            was_updated = await loop.run_in_executor(
                None,
                mongodb_client.update_tracked_trade_ticket,
                account_id,
                trade_id,
                ticket,
                tracked_trade.volume,
                deal,
                order,
                request_id,
                tracked_trade.entry,
            )

            if was_updated:
                logger.debug(
                    "Updated tracked trade ticket for account %s trade %s: ticket=%s position=%s",
                    account_id,
                    trade_id,
                    ticket,
                    tracked_trade.position_id,
                )
            else:
                logger.warning(
                    "Failed to update tracked trade ticket for account %s trade %s",
                    account_id,
                    trade_id,
                )
            return

        if trade_id and ticket is None:
            logger.warning(
                "Tracked trade %s for account %s missing order ticket; ticket update skipped",
                trade_id,
                account_id,
            )
            return

        logger.warning(
            "Missing trade identifier for account %s; ticket update skipped",
            account_id,
        )
        return

    except Exception as error:
        logger.exception("Failed to persist tracked trade for %s: %s", account_id, error)


__all__ = [
    "execute_trade_signal",
]
