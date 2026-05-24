
"""Order execution mixin for MT5 trader."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import List, Optional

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
    )

logger = logging.getLogger(__name__)


class OrderExecutionMixin:
    def place_trade(self, signal: TradeSignal) -> List[TradeExecution]:

        self._ensure_connection()

        symbol = signal.pair

        if not symbol:

            raise RuntimeError("Missing symbol in trade signal")

        original_symbol = symbol.upper()

        resolve_fn = getattr(self, "resolve_symbol", None)
        if callable(resolve_fn):
            mapped_symbol = resolve_fn(original_symbol)
        else:
            mapped_symbol = SYMBOL_ALIASES.get(original_symbol, original_symbol)

        if mapped_symbol != original_symbol:

            logger.info(
                "Mapped signal symbol %s to broker symbol %s",
                original_symbol,
                mapped_symbol,
            )

        symbol = mapped_symbol

        signal.pair = symbol

        def _try_symbol(sym: str) -> bool:
            sym_info = mt5.symbol_info(sym)
            if sym_info is None and not mt5.symbol_select(sym, True):
                return False
            sym_info = mt5.symbol_info(sym)
            if sym_info is None or getattr(sym_info, "trade_mode", 0) == getattr(
                mt5, "SYMBOL_TRADE_MODE_DISABLED", -1
            ):
                return False
            sym_tick = mt5.symbol_info_tick(sym)
            return sym_tick is not None

        if not _try_symbol(symbol):
            if symbol != original_symbol:
                logger.warning(
                    "Unable to lookup or trade mapped symbol %s, trying original symbol %s",
                    symbol,
                    original_symbol,
                )
                symbol = original_symbol
                signal.pair = symbol
                if not _try_symbol(symbol):
                    raise RuntimeError(f"Unable to lookup or trade trading symbol {symbol}")
            else:
                raise RuntimeError(f"Unable to lookup or trade trading symbol {symbol}")

        info = mt5.symbol_info(symbol)
        tick = mt5.symbol_info_tick(symbol)

        direction = signal.infer_direction()

        is_buy = direction != "sell"

        market_price = tick.ask if is_buy else tick.bid

        digits = int(getattr(info, "digits", 5))

        normalized_entry = (
            _normalize_price(signal.entry, digits) if signal.entry is not None else None
        )

        normalized_market = _normalize_price(market_price, digits) or market_price

        allowed_diff = max(float(self.market_entry_abs_tolerance), 0.0)

        price_diff = abs((normalized_entry or normalized_market) - normalized_market)

        better_entry = False

        if normalized_entry not in (None, 0.0):

            price_delta = normalized_market - normalized_entry
            abs_delta = abs(price_delta)

            better_direction = (is_buy and price_delta <= 0) or (
                (not is_buy) and price_delta >= 0
            )

            if better_direction and abs_delta <= allowed_diff:

                base = abs(normalized_entry) if abs(normalized_entry) > 1e-9 else 1e-9

                diff_ratio = abs_delta / base

                if diff_ratio <= self.better_entry_max_ratio:

                    better_entry = True

        if (
            normalized_entry is not None
            and not better_entry
            and price_diff > allowed_diff
        ):
            raise RuntimeError(
                "Entry price %s is outside +/-%.4f of current market %s"
                % (
                    _format_float(normalized_entry),
                    allowed_diff,
                    _format_float(normalized_market),
                )
            )

        action = getattr(mt5, "TRADE_ACTION_DEAL", 0)
        order_type = (
            getattr(mt5, "ORDER_TYPE_BUY", 0)
            if is_buy
            else getattr(mt5, "ORDER_TYPE_SELL", 1)
        )
        entry_price = normalized_market
        type_time = getattr(mt5, "ORDER_TIME_GTC", 0)

        stop_loss = _normalize_price(signal.stop_loss, digits)

        normalized_take_profits = [
            _normalize_price(tp, digits) for tp in signal.take_profit if tp is not None
        ]

        has_open_take_profit = any(tp is None for tp in signal.take_profit)

        self._validate_trade_levels(
            is_buy, entry_price, stop_loss, normalized_take_profits or [None]
        )

        total_legs = len(normalized_take_profits) + (1 if has_open_take_profit else 0)

        leg_volumes = self._calculate_leg_volumes(max(total_legs, 1), info)

        executions: List[TradeExecution] = []

        take_profit_levels = list(normalized_take_profits)

        processing_take_profits: List[Optional[float]] = list(normalized_take_profits)

        if has_open_take_profit:
            processing_take_profits.append(None)

        if not processing_take_profits:
            processing_take_profits = [None]

        for index, take_profit in enumerate(processing_take_profits):

            volume = leg_volumes[min(index, len(leg_volumes) - 1)]

            if volume <= 0:

                continue

            request = {
                "action": action,
                "symbol": symbol,
                "volume": volume,
                "type": order_type,
                "price": entry_price,
                "deviation": self.deviation,
                "magic": self.magic,
                "comment": f"telegram auto trader tp{index + 1}",
                "type_time": type_time,
            }

            if stop_loss is not None:

                request["sl"] = stop_loss

            if take_profit is not None:

                request["tp"] = take_profit

            fill_modes: List[Optional[int]] = []

            resolved_fill = self._resolve_type_filling(info, action)

            if resolved_fill is not None:

                fill_modes.append(resolved_fill)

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

                    # Convert MT5 result to dictionary for logging
                    result_dict = result._asdict() if hasattr(result, "_asdict") else {}

                    # Extract all result data
                    result_data = {
                        "retcode": getattr(result, "retcode", None),
                        "deal": getattr(result, "deal", None),
                        "order": getattr(result, "order", None),
                        "volume": getattr(result, "volume", None),
                        "price": getattr(result, "price", None),
                        "bid": getattr(result, "bid", None),
                        "ask": getattr(result, "ask", None),
                        "comment": getattr(result, "comment", None),
                        "request_id": getattr(result, "request_id", None),
                        "retcode_external": getattr(result, "retcode_external", None),
                    }

                    # Convert request to serializable format (remove request from result_dict if present)
                    log_dict = dict(result_dict)
                    if "request" in log_dict:
                        request_obj = log_dict["request"]
                        if hasattr(request_obj, "_asdict"):
                            log_dict["request"] = request_obj._asdict()

                    # Log as JSON string
                    try:
                        result_json = json.dumps(log_dict, default=str)
                        logger.info("MT5 order_send result JSON | %s", result_json)
                    except Exception as e:
                        logger.warning("Failed to serialize MT5 result to JSON: %s", e)

                    # Also log in structured format
                    logger.info(
                        "MT5 order_send result | retcode=%s deal=%s order=%s volume=%s price=%s "
                        "bid=%s ask=%s comment=%s request_id=%s retcode_external=%s",
                        result_data["retcode"],
                        result_data["deal"],
                        result_data["order"],
                        result_data["volume"],
                        result_data["price"],
                        result_data["bid"],
                        result_data["ask"],
                        result_data["comment"],
                        result_data["request_id"],
                        result_data["retcode_external"],
                    )

                    execution = TradeExecution(
                        retcode=int(result.retcode),
                        comment=str(result.comment),
                        price=float(result.price),
                        order=getattr(result, "order", None),
                        deal=getattr(result, "deal", None),
                        volume=float(request_variant["volume"]),
                        take_profit=take_profit,
                        take_profit_index=index,
                        take_profit_levels=take_profit_levels,
                        request=request_variant,
                        position=getattr(
                            result, "position", getattr(result, "deal", None)
                        ),
                        request_id=getattr(result, "request_id", None),
                    )
                    logger.info(
                        "Execution %s ",
                        execution.position,
                    )
                    executions.append(execution)

                    break

                if int(result.retcode) == getattr(
                    mt5, "TRADE_RETCODE_INVALID_FILL", 10030
                ):

                    last_error = f"MetaTrader5 order_send failed ({result.retcode}): {result.comment}"

                    continue

                raise RuntimeError(
                    f"MetaTrader5 order_send failed ({result.retcode}): {result.comment}"
                )

            else:

                if last_error:

                    raise RuntimeError(last_error)

                raise RuntimeError(
                    "MetaTrader5 order_send failed: unsupported filling mode for all attempts"
                )

        if not executions:

            raise RuntimeError("No MetaTrader5 executions were produced for the signal")

        return executions


