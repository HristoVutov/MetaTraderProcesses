"""Shared MetaTrader 5 constants used across trader modules."""

from __future__ import annotations

from typing import Dict

import MetaTrader5 as mt5

SYMBOL_ALIASES: Dict[str, str] = {
    "XAUUSD": "XAUUSD",
    "XAUUSDS": "XAUUSD",
    "BTCUSDT": "BTCUSD",
    "ETHUSDT": "ETHUSD",
}

SUCCESS_RETCODES = {
    code
    for code in (
        getattr(mt5, "TRADE_RETCODE_DONE", None),
        getattr(mt5, "TRADE_RETCODE_DONE_PARTIAL", None),
        getattr(mt5, "TRADE_RETCODE_PLACED", None),
        getattr(mt5, "TRADE_RETCODE_ACCEPTED", None),
    )
    if isinstance(code, int)
}
