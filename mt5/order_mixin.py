
"""Order management mixin for MT5 trader."""

from __future__ import annotations

import logging
import math
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import MetaTrader5 as mt5

try:
    from MetaTraderProcesses.models import TradeExecution, TradeSignal
    from MetaTraderProcesses.mt5.constants import SUCCESS_RETCODES, SYMBOL_ALIASES
    from MetaTraderProcesses.utils.formatting import (
        format_float as _format_float,
        format_float_list as _format_float_list,
        format_money as _format_money,
        format_volume as _format_volume,
        normalize_price as _normalize_price,
        safe_float as _safe_float,
        serialize_datetime as _serialize_datetime,
    )
except ModuleNotFoundError:
    from models import TradeExecution, TradeSignal
    from mt5.constants import SUCCESS_RETCODES, SYMBOL_ALIASES
    from utils.formatting import (
        format_float as _format_float,
        format_float_list as _format_float_list,
        format_money as _format_money,
        format_volume as _format_volume,
        normalize_price as _normalize_price,
        safe_float as _safe_float,
        serialize_datetime as _serialize_datetime,
    )


logger = logging.getLogger(__name__)


class OrderCloseMixin:
    def close_position(self, ticket: int):

        self._ensure_connection()

        positions = mt5.positions_get(ticket=ticket)

        if not positions:

            raise RuntimeError(f"No open position with ticket {ticket}")

        position = positions[0]

        symbol = position.symbol

        if not mt5.symbol_select(symbol, True):

            raise RuntimeError(f"Unable to select symbol {symbol} for closing")

        tick = mt5.symbol_info_tick(symbol)

        if tick is None:

            raise RuntimeError(f"No market data for symbol {symbol}")

        is_buy = position.type == getattr(mt5, "ORDER_TYPE_BUY", 0)

        price = tick.bid if is_buy else tick.ask

        type_time = getattr(mt5, "ORDER_TIME_GTC", 0)

        request = {
            "action": getattr(mt5, "TRADE_ACTION_DEAL", 0),
            "symbol": symbol,
            "position": ticket,
            "volume": position.volume,
            "type": (
                getattr(mt5, "ORDER_TYPE_SELL", 1)
                if is_buy
                else getattr(mt5, "ORDER_TYPE_BUY", 0)
            ),
            "price": price,
            "deviation": self.deviation,
            "magic": self.magic,
            "comment": "close via telegram bot",
            "type_time": type_time,
        }

        info = mt5.symbol_info(symbol)

        if info is None:

            raise RuntimeError(f"Unable to fetch symbol info for {symbol} during close")

        fill_modes: List[Optional[int]] = []

        resolved_fill = self._resolve_type_filling(
            info, getattr(mt5, "TRADE_ACTION_DEAL", 0)
        )

        if resolved_fill is not None:

            fill_modes.append(resolved_fill)

        if self._type_filling is not None and self._type_filling not in fill_modes:

            fill_modes.append(self._type_filling)

        fill_modes.extend(
            [
                mode
                for mode in (
                    getattr(mt5, "ORDER_FILLING_FOK", None),
                    getattr(mt5, "ORDER_FILLING_IOC", None),
                    getattr(mt5, "ORDER_FILLING_RETURN", None),
                )
                if isinstance(mode, int) and mode not in fill_modes
            ]
        )

        fill_modes.append(None)

        last_error: Optional[str] = None

        for fill_mode in fill_modes:

            request_variant = dict(request)

            if fill_mode is None:

                request_variant.pop("type_filling", None)

            else:

                request_variant["type_filling"] = fill_mode

            result = mt5.order_send(request_variant)

            if result is None:

                code, message = mt5.last_error()

                last_error = (
                    f"MetaTrader5 order_send returned no result ({code}): {message}"
                )

                continue

            if result.retcode in SUCCESS_RETCODES:

                profit = getattr(result, "profit", None)

                if profit is None:

                    profit = getattr(position, "profit", 0.0)

                return position, result, float(profit)

            if int(result.retcode) == getattr(mt5, "TRADE_RETCODE_INVALID_FILL", 10030):

                last_error = f"MetaTrader5 order_send failed ({result.retcode}): {result.comment}"

                continue

            comment = getattr(result, "comment", "")

            raise RuntimeError(f"Close order failed ({result.retcode}): {comment}")

        if last_error:

            raise RuntimeError(last_error)

        raise RuntimeError(
            "Close order failed: unsupported filling mode for all attempts"
        )
    def close_all_positions(self):

        positions = list(self.list_open_positions())

        successes = []

        failures = []

        for position in positions:

            ticket = int(getattr(position, "ticket", 0) or 0)

            if ticket <= 0:

                continue

            try:

                successes.append(self.close_position(ticket))

            except Exception as error:  # noqa: BLE001

                logging.exception(
                    "Failed to close position %s via close_all_positions: %s",
                    ticket,
                    error,
                )

                failures.append((ticket, error))

        return successes, failures

    def close_position_partial(self, ticket: int, volume: float):
        """
        Close a partial position by ticket and volume.

        Args:
            ticket: Position ticket to partially close
            volume: Volume to close (must be less than or equal to position volume)

        Returns:
            Tuple of (position, result, profit)
        """
        self._ensure_connection()

        positions = mt5.positions_get(ticket=ticket)

        if not positions:
            raise RuntimeError(f"No open position with ticket {ticket}")

        position = positions[0]
        position_volume = getattr(position, "volume", 0.0)

        if volume > position_volume:
            raise RuntimeError(f"Close volume {volume} exceeds position volume {position_volume}")

        if volume <= 0:
            raise RuntimeError("Close volume must be positive")

        symbol = position.symbol

        if not mt5.symbol_select(symbol, True):
            raise RuntimeError(f"Unable to select symbol {symbol} for partial closing")

        tick = mt5.symbol_info_tick(symbol)

        if tick is None:
            raise RuntimeError(f"No market data for symbol {symbol}")

        is_buy = position.type == getattr(mt5, "ORDER_TYPE_BUY", 0)

        price = tick.bid if is_buy else tick.ask

        type_time = getattr(mt5, "ORDER_TIME_GTC", 0)

        request = {
            "action": getattr(mt5, "TRADE_ACTION_DEAL", 0),
            "symbol": symbol,
            "position": ticket,
            "volume": volume,
            "type": (
                getattr(mt5, "ORDER_TYPE_SELL", 1)
                if is_buy
                else getattr(mt5, "ORDER_TYPE_BUY", 0)
            ),
            "price": price,
            "deviation": self.deviation,
            "magic": self.magic,
            "comment": f"close {volume}",
            "type_time": type_time,
        }

        info = mt5.symbol_info(symbol)

        if info is None:
            raise RuntimeError(f"Unable to fetch symbol info for {symbol} during partial close")

        fill_modes: List[Optional[int]] = []

        resolved_fill = self._resolve_type_filling(
            info, getattr(mt5, "TRADE_ACTION_DEAL", 0)
        )

        if resolved_fill is not None:
            fill_modes.append(resolved_fill)

        if self._type_filling is not None and self._type_filling not in fill_modes:
            fill_modes.append(self._type_filling)

        fill_modes.extend(
            [
                mode
                for mode in (
                    getattr(mt5, "ORDER_FILLING_FOK", None),
                    getattr(mt5, "ORDER_FILLING_IOC", None),
                    getattr(mt5, "ORDER_FILLING_RETURN", None),
                )
                if isinstance(mode, int) and mode not in fill_modes
            ]
        )

        fill_modes.append(None)

        last_error: Optional[str] = None

        for fill_mode in fill_modes:
            request_variant = dict(request)

            if fill_mode is None:
                request_variant.pop("type_filling", None)
            else:
                request_variant["type_filling"] = fill_mode

            result = mt5.order_send(request_variant)

            if result is None:
                code, message = mt5.last_error()
                last_error = (
                    f"MetaTrader5 order_send returned no result ({code}): {message}"
                )
                continue

            if result.retcode in SUCCESS_RETCODES:
                profit = getattr(result, "profit", None)
                if profit is None:
                    profit = getattr(position, "profit", 0.0)
                return position, result, float(profit)

            if int(result.retcode) == getattr(mt5, "TRADE_RETCODE_INVALID_FILL", 10030):
                last_error = f"MetaTrader5 order_send failed ({result.retcode}): {result.comment}"
                continue

            comment = getattr(result, "comment", "")
            raise RuntimeError(f"Partial close order failed ({result.retcode}): {comment}")

        if last_error:
            raise RuntimeError(last_error)

        raise RuntimeError(
            "Partial close order failed: unsupported filling mode for all attempts"
        )

    def update_stop_loss(self, ticket: int, stop_loss: float):

        self._ensure_connection()

        positions = mt5.positions_get(ticket=ticket)

        if not positions:

            raise RuntimeError(f"No open position with ticket {ticket}")

        position = positions[0]

        symbol = position.symbol

        if not mt5.symbol_select(symbol, True):

            raise RuntimeError(f"Unable to select symbol {symbol} for stop-loss update")

        info = mt5.symbol_info(symbol)

        digits = int(getattr(info, "digits", 5)) if info is not None else 5

        normalized_sl = _normalize_price(stop_loss, digits)

        if normalized_sl is None:

            raise RuntimeError("Invalid stop loss value provided")

        current_tp = _normalize_price(getattr(position, "tp", None), digits)

        request = {
            "action": getattr(mt5, "TRADE_ACTION_SLTP", 2),
            "position": ticket,
            "symbol": symbol,
            "sl": normalized_sl,
        }

        if current_tp is not None:

            request["tp"] = current_tp

        result = mt5.order_send(request)

        if result is None:

            code, message = mt5.last_error()

            raise RuntimeError(f"MetaTrader5 order_send failed ({code}): {message}")

        if int(result.retcode) not in SUCCESS_RETCODES:

            comment = getattr(result, "comment", "")

            raise RuntimeError(f"Stop-loss update failed ({result.retcode}): {comment}")

        return position, result, float(normalized_sl)
    def update_stop_loss_all(self, stop_loss: float):

        positions = list(self.list_open_positions())

        successes = []

        failures = []

        for position in positions:

            ticket = int(getattr(position, "ticket", 0) or 0)

            if ticket <= 0:

                continue

            try:

                successes.append(self.update_stop_loss(ticket, stop_loss))

            except Exception as error:  # noqa: BLE001

                logging.exception(
                    "Failed to update stop loss for %s: %s", ticket, error
                )

                failures.append((ticket, error))

        return successes, failures
