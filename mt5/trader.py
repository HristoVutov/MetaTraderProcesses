"""MetaTrader 5 trader integration."""

from __future__ import annotations

import asyncio
import logging
import math
import os
import tempfile
import threading
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import MetaTrader5 as mt5

try:
    from MetaTraderProcesses.models import TradeExecution, TradeSignal
    from MetaTraderProcesses.utils.formatting import (
        format_float as _format_float,
        format_money as _format_money,
        format_volume as _format_volume,
        normalize_price as _normalize_price,
        safe_float as _safe_float,
        serialize_datetime as _serialize_datetime,
    )
    from MetaTraderProcesses.mt5.constants import SUCCESS_RETCODES, SYMBOL_ALIASES
    from MetaTraderProcesses.mt5.data_mixin import DataMixin
    from MetaTraderProcesses.mt5.order_mixin import OrderCloseMixin
    from MetaTraderProcesses.mt5.order_execution_mixin import OrderExecutionMixin
except ModuleNotFoundError:
    from models import TradeExecution, TradeSignal
    from utils.formatting import (
        format_float as _format_float,
        format_money as _format_money,
        format_volume as _format_volume,
        normalize_price as _normalize_price,
        safe_float as _safe_float,
        serialize_datetime as _serialize_datetime,
    )
    from mt5.constants import SUCCESS_RETCODES, SYMBOL_ALIASES
    from mt5.data_mixin import DataMixin
    from mt5.order_mixin import OrderCloseMixin
    from mt5.order_execution_mixin import OrderExecutionMixin

logger = logging.getLogger(__name__)

class MT5Trader(DataMixin, OrderCloseMixin, OrderExecutionMixin):

    def __init__(
        self,
        login: int,
        password: str,
        server: Optional[str],
        path: Optional[str],
        volume: float,
        deviation: int,
        magic: int,
        market_threshold_points: int,
        entry_tolerance: float,
        market_entry_abs_tolerance: float,
        better_entry_max_ratio: float,
        pending_order_expiration_minutes: Optional[float],
        trailing_threshold_buffer_points: float,
        open_trailing_step: float,
        symbol_aliases: Optional[Dict[str, str]] = None,
    ) -> None:

        self.login = int(login)

        self.password = password

        self.server = server

        self.path = path

        self._volume = float(volume)

        self.deviation = int(deviation)

        self.magic = int(magic)

        self.market_threshold_points = float(market_threshold_points)

        self.entry_tolerance = float(entry_tolerance)

        self.market_entry_abs_tolerance = float(market_entry_abs_tolerance)
        self.better_entry_max_ratio = float(better_entry_max_ratio)
        if pending_order_expiration_minutes is None:
            self.pending_order_expiration_minutes = None
        else:
            self.pending_order_expiration_minutes = max(
                float(pending_order_expiration_minutes), 0.0
            )
        self.trailing_threshold_buffer_points = max(
            float(trailing_threshold_buffer_points), 0.0
        )
        # Allow -1 to disable trailing, otherwise enforce minimum of 0
        self.open_trailing_step = float(open_trailing_step)
        if self.open_trailing_step < -1:
            self.open_trailing_step = -1
        self.open_trailing_offset = (
            self.open_trailing_step / 2 if self.open_trailing_step > 0 else 0.0
        )
        self._lock = threading.Lock()

        alias_map: Dict[str, str] = {
            str(key).upper(): value for key, value in SYMBOL_ALIASES.items()
        }
        if symbol_aliases:
            for key, value in symbol_aliases.items():
                alias_map[str(key).upper()] = value
        if self.server and "metaquotes" in str(self.server).lower():
            alias_map["XAUUSD"] = "XAUUSD"
            alias_map["XAUUSDS"] = "XAUUSD"
        self.symbol_aliases = alias_map

        self._connected = False

        self._type_filling = None

        for candidate in (
            "ORDER_FILLING_RETURN",
            "ORDER_FILLING_FOK",
            "ORDER_FILLING_IOC",
        ):

            if hasattr(mt5, candidate):

                self._type_filling = getattr(mt5, candidate)

                break

        # Track known positions for close detection
        self._known_positions: Dict[int, float] = {}  # ticket -> volume

    @property
    def volume(self) -> float:

        return self._volume

    @volume.setter
    def volume(self, value: float) -> None:

        new_value = _safe_float(value)

        if not new_value or new_value <= 0:

            raise ValueError("Lot size must be a positive number")

        self._volume = float(new_value)

    def resolve_symbol(self, symbol: str) -> str:

        key = str(symbol or "").strip().upper()

        if not key:

            return ""

        alias_map = getattr(self, "symbol_aliases", SYMBOL_ALIASES)

        return alias_map.get(key, key)

    def connect(self) -> None:

        with self._lock:

            if self._connected and mt5.terminal_info() is not None:

                return

            last_error: Optional[Tuple[int, str]] = None

            for attempt in range(1, 4):

                if mt5.terminal_info() is not None:

                    mt5.shutdown()

                    time.sleep(0.2)

                initialized = mt5.initialize(
                    self.path,
                    login=self.login,
                    password=self.password,
                    server=self.server,
                )

                if initialized:

                    self._connected = True

                    logger.info(
                        "Connected to MetaTrader 5 terminal (build %s)", mt5.version()
                    )

                    info = mt5.account_info()
                    if info is not None:
                        logger.info(
                            "MT5 login confirmed | login=%s server=%s name=%s company=%s",
                            getattr(info, "login", "unknown"),
                            getattr(info, "server", "unknown"),
                            getattr(info, "name", "unknown"),
                            getattr(info, "company", "unknown"),
                        )
                    else:
                        code, message = mt5.last_error()
                        logger.warning(
                            "Unable to fetch MT5 account_info() after login for account %s (error %s: %s)",
                            self.login, code, message,
                        )
                        # Retry once after a short delay
                        time.sleep(0.5)
                        info = mt5.account_info()
                        if info is not None:
                            logger.info(
                                "MT5 login confirmed on retry | login=%s server=%s name=%s company=%s",
                                getattr(info, "login", "unknown"),
                                getattr(info, "server", "unknown"),
                                getattr(info, "name", "unknown"),
                                getattr(info, "company", "unknown"),
                            )
                        else:
                            code2, message2 = mt5.last_error()
                            logger.warning(
                                "Still unable to fetch MT5 account_info() after retry for account %s (error %s: %s)",
                                self.login, code2, message2,
                            )

                    return

                code, message = mt5.last_error()

                last_error = (code, message)

                logger.warning(
                    "MetaTrader5 initialize attempt %s failed (%s): %s",
                    attempt,
                    code,
                    message,
                )

                mt5.shutdown()

                time.sleep(1.0)

            if last_error:

                code, message = last_error

                raise RuntimeError(
                    f"MetaTrader5 initialize failed ({code}): {message}"
                )

            raise RuntimeError("MetaTrader5 initialize failed: unknown error")

    def _ensure_connection(self) -> None:

        info = mt5.account_info()

        if (
            not self._connected
            or info is None
            or int(getattr(info, "login", 0) or 0) != self.login
        ):

            self._connected = False

            self.connect()

    @staticmethod
    def _mt5_time(value: datetime) -> datetime:

        if value.tzinfo is None:

            return value

        return datetime.fromtimestamp(value.timestamp())

    @staticmethod
    def _normalize_volume_value(value: float, info: Any) -> float:

        step = getattr(info, "volume_step", 0.01) or 0.01

        min_volume = getattr(info, "volume_min", step) or step

        max_volume = getattr(info, "volume_max", value) or value

        quantity = Decimal(str(value))

        min_quantity = Decimal(str(min_volume))

        max_quantity = Decimal(str(max_volume))

        step_quantity = Decimal(str(step))

        if quantity < min_quantity:

            quantity = min_quantity

        if quantity > max_quantity:

            quantity = max_quantity

        if step_quantity == 0:

            return float(quantity)

        steps = ((quantity - min_quantity) / step_quantity).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )

        normalized = min_quantity + steps * step_quantity

        if normalized < min_quantity:

            normalized = min_quantity

        if normalized > max_quantity:

            normalized = max_quantity

        return float(normalized)

    def _calculate_leg_volumes(self, leg_count: int, info: Any) -> List[float]:

        if leg_count <= 0:

            return []

        per_leg = self._normalize_volume_value(self._volume, info)

        return [per_leg for _ in range(leg_count)]

    def _resolve_type_filling(self, info: Any, action: int) -> Optional[int]:

        mapping = {
            0: getattr(mt5, "ORDER_FILLING_FOK", None),
            1: getattr(mt5, "ORDER_FILLING_IOC", None),
            2: getattr(mt5, "ORDER_FILLING_RETURN", None),
        }

        filling_mode = getattr(info, "filling_mode", None)

        resolved = None

        if filling_mode is not None:

            resolved = mapping.get(int(filling_mode))

        if action == getattr(mt5, "TRADE_ACTION_PENDING", 2):

            return mapping.get(2) or resolved

        return resolved if isinstance(resolved, int) else None

    def _validate_trade_levels(
        self,
        is_buy: bool,
        entry_price: float,
        stop_loss: Optional[float],
        take_profits: Iterable[Optional[float]],
    ) -> None:

        violations: List[str] = []

        if stop_loss is not None:

            if is_buy and stop_loss >= entry_price:

                violations.append("stop loss must be below entry price for buy orders")

            if not is_buy and stop_loss <= entry_price:

                violations.append("stop loss must be above entry price for sell orders")

        for index, tp in enumerate(take_profits, 1):

            if tp is None:

                continue

            if is_buy and tp <= entry_price:

                violations.append(
                    "take profit %d (%.5f) must be greater than entry price %.5f for buy orders"
                    % (index, tp, entry_price)
                )

            if not is_buy and tp >= entry_price:

                violations.append(
                    "take profit %d (%.5f) must be less than entry price %.5f for sell orders"
                    % (index, tp, entry_price)
                )

        if violations:

            raise RuntimeError(
                "Invalid stop/take profit levels: " + "; ".join(violations)
            )














