"""Utility helpers for MT5 market data."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Iterable, List, Optional

import MetaTrader5 as mt5


def latest_tick_time(symbols: Iterable[str]) -> Optional[datetime]:
    """Return the most recent tick timestamp for the given symbols."""

    candidates: List[datetime] = []

    for symbol in symbols:

        if not symbol:

            continue

        tick = mt5.symbol_info_tick(symbol)

        if tick is None:

            if not mt5.symbol_select(symbol, True):

                continue

            tick = mt5.symbol_info_tick(symbol)

        if tick is None:

            continue

        tick_time = getattr(tick, "time", 0)

        if not tick_time:

            continue

        candidates.append(datetime.fromtimestamp(int(tick_time), tz=UTC))

    return max(candidates) if candidates else None



