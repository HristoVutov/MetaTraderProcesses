"""Core trading data structures."""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Dict, List, Optional

import MetaTrader5 as mt5

try:
    from MetaTraderProcesses.utils.formatting import safe_float, serialize_datetime, parse_datetime
except ModuleNotFoundError:
    from utils.formatting import safe_float, serialize_datetime, parse_datetime

logger = logging.getLogger(__name__)


@dataclass
class TradeSignal:
    pair: str
    entry: Optional[float]
    stop_loss: Optional[float]
    take_profit: List[Optional[float]] = field(default_factory=list)
    direction: Optional[str] = None
    raw: Dict[str, Any] = field(default_factory=dict)

    def infer_direction(self) -> str:
        preferred: Optional[str] = None
        if self.direction:
            text = self.direction.strip().lower()
            if "sell" in text and "buy" not in text:
                preferred = "sell"
            elif "buy" in text and "sell" not in text:
                preferred = "buy"
            elif text in {"buy", "sell"}:
                preferred = text

        numeric_guess = self._infer_direction_from_levels()
        if preferred and numeric_guess and preferred != numeric_guess:
            logger.warning(
                "Signal direction conflict: text=%s numbers=%s for %s",
                preferred.upper(),
                numeric_guess.upper(),
                self.pair,
            )
            return numeric_guess
        return preferred or numeric_guess or "buy"

    def _infer_direction_from_levels(self) -> Optional[str]:
        entry = self.entry
        stop_loss = self.stop_loss
        take_profits = [tp for tp in self.take_profit if tp is not None]
        votes: Counter[str] = Counter()

        if entry is not None and take_profits:
            higher = sum(1 for tp in take_profits if tp > entry)
            lower = sum(1 for tp in take_profits if tp < entry)
            if higher and not lower:
                votes["buy"] += 2
            elif lower and not higher:
                votes["sell"] += 2

        if entry is not None and stop_loss is not None:
            if stop_loss < entry:
                votes["buy"] += 1
            elif stop_loss > entry:
                votes["sell"] += 1

        if votes:
            return votes.most_common(1)[0][0]

        if entry is not None and take_profits:
            average_tp = sum(take_profits) / len(take_profits)
            if average_tp > entry:
                return "buy"
            if average_tp < entry:
                return "sell"
        return None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "pair": self.pair,
            "entry": self.entry,
            "stop_loss": self.stop_loss,
            "take_profit": list(self.take_profit),
            "direction": self.direction,
            "raw": self.raw,
        }

    @classmethod
    def from_dict(cls, payload: Dict[str, Any]) -> "TradeSignal":
        pair = str(payload.get("pair", "")).upper().replace(" ", "")
        entry = safe_float(payload.get("entry"))
        stop_loss = safe_float(payload.get("stop_loss"))
        direction = payload.get("direction")

        tp_raw = payload.get("take_profit") or payload.get("take_profits") or []
        if isinstance(tp_raw, (int, float, str)):
            tp_raw = [tp_raw]

        take_profit: List[Optional[float]] = []
        open_markers = {
            "open",
            "keep open",
            "leave open",
            "runner",
            "trailing",
            "trail",
            "let it run",
        }
        for item in tp_raw:
            if isinstance(item, str):
                lowered = item.strip().lower()
                if any(marker in lowered for marker in open_markers):
                    take_profit.append(None)
                    continue
            value = safe_float(item)
            if value is not None:
                take_profit.append(value)

        return cls(
            pair=pair,
            entry=entry,
            stop_loss=stop_loss,
            take_profit=take_profit,
            direction=direction,
            raw=payload,
        )


@dataclass
class TradeExecution:
    retcode: int
    comment: str
    price: float
    order: Optional[int]
    deal: Optional[int]
    volume: float
    take_profit: Optional[float]
    take_profit_index: Optional[int]
    take_profit_levels: Optional[List[float]]
    request: Dict[str, Any]
    position: Optional[int] = None
    request_id: Optional[int] = None

    def action_label(self) -> str:
        action = self.request.get("action")
        mapping: Dict[int, str] = {}
        for name, label in [
            ("TRADE_ACTION_DEAL", "market execution"),
            ("TRADE_ACTION_PENDING", "pending order"),
            ("TRADE_ACTION_SLTP", "modify stop/take profit"),
            ("TRADE_ACTION_REMOVE", "cancel order"),
        ]:
            if hasattr(mt5, name):
                mapping[getattr(mt5, name)] = label
        return mapping.get(action, "unknown action")

    def order_type_label(self) -> str:
        order_type = self.request.get("type")
        mapping: Dict[int, str] = {}
        for name, label in [
            ("ORDER_TYPE_BUY", "buy"),
            ("ORDER_TYPE_SELL", "sell"),
            ("ORDER_TYPE_BUY_LIMIT", "buy limit"),
            ("ORDER_TYPE_SELL_LIMIT", "sell limit"),
            ("ORDER_TYPE_BUY_STOP", "buy stop"),
            ("ORDER_TYPE_SELL_STOP", "sell stop"),
        ]:
            if hasattr(mt5, name):
                mapping[getattr(mt5, name)] = label
        return mapping.get(order_type, "unknown")


@dataclass
class TrackedTrade:
    chat_id: int
    symbol: str
    direction: str
    created_at: datetime
    order_ticket: Optional[int] = None
    position_id: Optional[int] = None
    start_message_id: Optional[int] = None
    take_profit: List[float] = field(default_factory=list)
    stop_loss: Optional[float] = None
    entry: Optional[float] = None
    volume: Optional[float] = None
    target_tp_index: Optional[int] = None
    target_tp_price: Optional[float] = None
    image_path: Optional[str] = None
    pending_expiration: Optional[datetime] = None
    trailing_stage: int = 0
    trailing_anchor: Optional[float] = None

    def to_record(self) -> Dict[str, Any]:
        return {
            "chat_id": self.chat_id,
            "symbol": self.symbol,
            "direction": self.direction,
            "created_at": serialize_datetime(self.created_at),
            "order_ticket": self.order_ticket,
            "position_id": self.position_id,
            "start_message_id": self.start_message_id,
            "take_profit": list(self.take_profit),
            "stop_loss": self.stop_loss,
            "entry": self.entry,
            "volume": self.volume,
            "target_tp_index": self.target_tp_index,
            "target_tp_price": self.target_tp_price,
            "image_path": self.image_path,
            "pending_expiration": (
                serialize_datetime(self.pending_expiration)
                if self.pending_expiration
                else None
            ),
            "trailing_stage": self.trailing_stage,
            "trailing_anchor": self.trailing_anchor,
        }

    @classmethod
    def from_record(cls, payload: Dict[str, Any]) -> "TrackedTrade":
        order_ticket = payload.get("order_ticket")
        position_id = payload.get("position_id")
        take_profit_values = [
            tp for tp in (safe_float(value) for value in payload.get("take_profit", []))
            if tp is not None
        ]
        pending_expiration_raw = payload.get("pending_expiration")
        pending_expiration = (
            parse_datetime(pending_expiration_raw) if pending_expiration_raw else None
        )

        return cls(
            chat_id=int(payload["chat_id"]),
            symbol=str(payload.get("symbol", "")),
            direction=str(payload.get("direction", "UNKNOWN")),
            created_at=parse_datetime(payload.get("created_at")),
            order_ticket=int(order_ticket) if order_ticket is not None else None,
            position_id=int(position_id) if position_id is not None else None,
            start_message_id=payload.get("start_message_id"),
            take_profit=take_profit_values,
            stop_loss=safe_float(payload.get("stop_loss")),
            entry=safe_float(payload.get("entry")),
            volume=safe_float(payload.get("volume")),
            target_tp_index=payload.get("target_tp_index"),
            target_tp_price=safe_float(payload.get("target_tp_price")),
            image_path=payload.get("image_path"),
            pending_expiration=pending_expiration,
            trailing_stage=int(payload.get("trailing_stage", 0) or 0),
            trailing_anchor=safe_float(payload.get("trailing_anchor")),
        )
