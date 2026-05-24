
"""Data retrieval mixin for MT5 trader."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple, Union

import MetaTrader5 as mt5

try:
    from MetaTraderProcesses.utils.formatting import safe_float as _safe_float
except ModuleNotFoundError:
    from utils.formatting import safe_float as _safe_float

logger = logging.getLogger(__name__)


class DataMixin:
    def account_info(self):

        self._ensure_connection()

        info = mt5.account_info()

        if info is None:

            code, message = mt5.last_error()

            raise RuntimeError(f"MetaTrader5 account_info failed ({code}): {message}")

        return info
    def get_rates(
        self, symbol: str, timeframe: Union[str, int] = "M5", count: int = 300
    ) -> List[Dict[str, Any]]:

        self._ensure_connection()

        if not symbol:

            raise ValueError("Symbol must be provided to fetch rates.")

        resolve_fn = getattr(self, "resolve_symbol", None)
        if callable(resolve_fn):
            resolved_symbol = resolve_fn(symbol)
        else:
            resolved_symbol = symbol

        if not mt5.symbol_select(resolved_symbol, True):

            raise RuntimeError(f"Unable to select symbol {resolved_symbol} for market data.")

        resolved_tf: Optional[int] = None

        if isinstance(timeframe, int):

            resolved_tf = timeframe

        elif isinstance(timeframe, str):

            normalized = timeframe.strip().upper()

            if normalized.startswith("TIMEFRAME_"):

                attr_name = normalized

            else:

                attr_name = f"TIMEFRAME_{normalized}"

            resolved_tf = getattr(mt5, attr_name, None)

        if not isinstance(resolved_tf, int):

            resolved_tf = getattr(mt5, "TIMEFRAME_M5", None)

        if not isinstance(resolved_tf, int):

            raise RuntimeError("Unable to resolve MetaTrader 5 timeframe value.")

        safe_count = max(1, min(int(count), 2000))

        rates = mt5.copy_rates_from_pos(resolved_symbol, resolved_tf, 0, safe_count)

        if rates is None:

            code, message = mt5.last_error()

            raise RuntimeError(

                f"MetaTrader5 copy_rates_from_pos failed ({code}): {message}"

            )

        payload: List[Dict[str, Any]] = []

        for entry in rates:

            raw_time = entry["time"]

            timestamp: Optional[int] = None

            if isinstance(raw_time, (int, float)):

                timestamp = int(raw_time)

            elif hasattr(raw_time, "timestamp"):

                timestamp = int(raw_time.timestamp())

            elif hasattr(raw_time, "tolist"):

                value = raw_time.tolist()

                if isinstance(value, (int, float)):

                    timestamp = int(value)

            if timestamp is None:

                continue

            payload.append(

                {

                    "time": timestamp,

                    "open": float(entry["open"]),

                    "high": float(entry["high"]),

                    "low": float(entry["low"]),

                    "close": float(entry["close"]),

                    "tick_volume": float(entry["tick_volume"]),

                    "spread": float(entry["spread"]),

                    "real_volume": float(entry["real_volume"]),

                }

            )

        payload.sort(key=lambda item: item["time"])

        return payload
    def list_open_positions(self):

        self._ensure_connection()

        positions = mt5.positions_get()

        if positions is None:

            code, message = mt5.last_error()

            raise RuntimeError(f"MetaTrader5 positions_get failed ({code}): {message}")

        if self.magic:

            positions = [
                position
                for position in positions
                if getattr(position, "magic", 0) == self.magic
            ]

        # Update known positions tracking
        current_tickets = {getattr(pos, "ticket", 0): getattr(pos, "volume", 0.0) for pos in positions}
        self._known_positions = current_tickets

        return positions

    def position_exists(self, ticket: int) -> bool:
        """
        Check if a position exists in MT5 (ignores magic number filter).

        Args:
            ticket: Position ticket to check

        Returns:
            True if position exists and is open, False otherwise
        """
        try:
            self._ensure_connection()

            # Log which account we're checking
            info = mt5.account_info()
            current_login = getattr(info, "login", "unknown") if info else "unknown"
            logger.debug("Checking position_exists for ticket=%s on MT5 account login=%s", ticket, current_login)

            positions = mt5.positions_get(ticket=ticket)
            return bool(positions)
        except Exception as e:
            logger.debug("Error checking position_exists for ticket=%s: %s", ticket, e)
            return False

    def get_position_magic(self, ticket: int) -> Optional[int]:
        """
        Get the magic number of a position.

        Args:
            ticket: Position ticket to check

        Returns:
            Magic number if position exists, None otherwise
        """
        try:
            self._ensure_connection()

            # Log which account we're checking
            info = mt5.account_info()
            current_login = getattr(info, "login", "unknown") if info else "unknown"
            logger.debug("Checking position magic for ticket=%s on MT5 account login=%s", ticket, current_login)

            positions = mt5.positions_get(ticket=ticket)
            if positions:
                magic = getattr(positions[0], "magic", None)
                logger.debug("Position ticket=%s has magic=%s on MT5 account login=%s", ticket, magic, current_login)
                return magic
            return None
        except Exception as e:
            logger.debug("Error checking position magic for ticket=%s: %s", ticket, e)
            return None

    def get_order(self, ticket: int):
        self._ensure_connection()
        orders = mt5.orders_get(ticket=ticket)
        if orders is None:
            code, message = mt5.last_error()
            if code and code != getattr(mt5, "RES_OK", 0):
                raise RuntimeError(f"MetaTrader5 orders_get failed ({code}): {message}")
            return None
        if isinstance(orders, (list, tuple)):
            return orders[0] if orders else None
        return orders
    def cancel_order(self, ticket: int):
        self._ensure_connection()
        request = {
            "action": getattr(mt5, "TRADE_ACTION_REMOVE", 3),
            "order": ticket,
        }
        result = mt5.order_send(request)
        if result is None:
            code, message = mt5.last_error()
            raise RuntimeError(f"MetaTrader5 order_send failed ({code}): {message}")
        if int(getattr(result, "retcode", 0)) not in SUCCESS_RETCODES:
            comment = getattr(result, "comment", "")
            raise RuntimeError(f"Order cancel failed ({result.retcode}): {comment}")
        return result
    def history_deals(self, time_from: datetime, time_to: datetime):

        try:
            self._ensure_connection()
        except Exception:
            # Return empty tuple if connection fails
            return tuple()

        start = self._mt5_time(time_from)

        end = self._mt5_time(time_to)

        deals = mt5.history_deals_get(start, end)

        if deals is None:
            # Return empty tuple instead of raising exception
            return tuple()

        return tuple(deals)

    def log_account_history(self, days_back: int = 1) -> None:
        """
        Log recent account history for debugging purposes.

        Args:
            days_back: Number of days to look back
        """
        try:
            self._ensure_connection()
        except Exception:
            logger.info("Cannot log account history - MT5 connection failed")
            return

        from datetime import datetime, timedelta, UTC
        time_from = datetime.now(UTC) - timedelta(days=days_back)
        time_to = datetime.now(UTC)

        logger.info(f"=== MT5 Account History (last {days_back} days) ===")

        try:
            deals = self.history_deals(time_from, time_to)
            logger.info(f"Found {len(deals)} deals in history")

            # Log ALL deals with detailed information
            for i, deal in enumerate(deals, 1):
                deal_ticket = getattr(deal, 'ticket', 'N/A')
                position_id = getattr(deal, 'position_id', 'N/A')
                entry = getattr(deal, 'entry', 'N/A')
                profit = getattr(deal, 'profit', 'N/A')
                commission = getattr(deal, 'commission', 'N/A')
                swap = getattr(deal, 'swap', 'N/A')
                time_val = getattr(deal, 'time', None)
                symbol = getattr(deal, 'symbol', 'N/A')
                volume = getattr(deal, 'volume', 'N/A')
                deal_type = getattr(deal, 'type', 'N/A')
                magic = getattr(deal, 'magic', 'N/A')

                # Convert time to readable datetime
                if time_val is not None:
                    try:
                        time_dt = datetime.fromtimestamp(time_val, UTC)
                        time_str = time_dt.strftime('%Y-%m-%d %H:%M:%S UTC')
                    except:
                        time_str = str(time_val)
                else:
                    time_str = 'N/A'

                # Determine entry type label
                entry_label = "UNKNOWN"
                if entry == 0:
                    entry_label = "ENTRY_IN"
                elif entry == 1:
                    entry_label = "ENTRY_OUT"
                elif entry == 2:
                    entry_label = "ENTRY_INOUT"
                elif entry == 3:
                    entry_label = "ENTRY_OUT_BY"

                logger.info(
                    f"Deal {i}: ticket={deal_ticket}, position_id={position_id}, "
                    f"entry={entry} ({entry_label}), symbol={symbol}, volume={volume}, "
                    f"type={deal_type}, magic={magic}, profit={profit}, "
                    f"commission={commission}, swap={swap}, time={time_str}"
                )

        except Exception as e:
            logger.info(f"Failed to get deal history: {e}")

        # Order logging removed as requested

        # Also log current positions for comparison
        try:
            positions = self.list_open_positions()
            logger.info(f"Current open positions: {len(positions)}")
            # Log ALL positions with detailed information
            for i, pos in enumerate(positions, 1):
                ticket = getattr(pos, 'ticket', 'N/A')
                symbol = getattr(pos, 'symbol', 'N/A')
                volume = getattr(pos, 'volume', 'N/A')
                profit = getattr(pos, 'profit', 'N/A')
                magic = getattr(pos, 'magic', 'N/A')
                pos_type = getattr(pos, 'type', 'N/A')
                price_open = getattr(pos, 'price_open', 'N/A')
                price_current = getattr(pos, 'price_current', 'N/A')
                sl = getattr(pos, 'sl', 'N/A')
                tp = getattr(pos, 'tp', 'N/A')
                time_val = getattr(pos, 'time', None)

                # Convert time to readable datetime
                if time_val is not None:
                    try:
                        time_dt = datetime.fromtimestamp(time_val, UTC)
                        time_str = time_dt.strftime('%Y-%m-%d %H:%M:%S UTC')
                    except:
                        time_str = str(time_val)
                else:
                    time_str = 'N/A'

                logger.info(
                    f"Position {i}: ticket={ticket}, symbol={symbol}, type={pos_type}, "
                    f"volume={volume}, magic={magic}, price_open={price_open}, "
                    f"price_current={price_current}, sl={sl}, tp={tp}, "
                    f"profit={profit}, time={time_str}"
                )
        except Exception as e:
            logger.info(f"Failed to get current positions: {e}")

        logger.info("=== End MT5 Account History ===")

    def get_closed_position_profit(self, ticket: int) -> Optional[List[Dict[str, Any]]]:
        """
        Get profit/commission/swap data for all closing deals of a position.

        Args:
            ticket: Position ticket to get data for

        Returns:
            List of dictionaries with profit, commission, swap data for each ENTRY_OUT deal, or None if not found
        """
        try:
            self._ensure_connection()
        except Exception:
            return None

        # Method 1: Get all deals and filter by position_id (position parameter doesn't work reliably)
        try:
            logger.info(f"Trying Method 1 (history_deals_get) for ticket {ticket}")
            from datetime import datetime, timedelta, timezone
            time_from = datetime.now(timezone.utc) - timedelta(days=7)
            time_to = datetime.now(timezone.utc) + timedelta(hours=6)
            start = self._mt5_time(time_from)
            end = self._mt5_time(time_to)

            # Get all deals and filter manually (position parameter in MT5 doesn't filter correctly)
            all_deals = mt5.history_deals_get(start, end)
            deals = [d for d in (all_deals or []) if getattr(d, "position_id", 0) == ticket]
            logger.info(f"Filtered {len(deals)} deals for position_id={ticket} from {len(all_deals) if all_deals else 0} total deals")

            if deals:
                logger.info(f"Method 1 found {len(deals)} deals for ticket {ticket}")
                entry_out_deals = []
                for deal in deals:
                    deal_ticket = getattr(deal, 'ticket', 'N/A')
                    position_id = getattr(deal, 'position_id', 'N/A')
                    entry = getattr(deal, 'entry', 'N/A')
                    profit = getattr(deal, 'profit', 'N/A')
                    commission = getattr(deal, 'commission', 'N/A')
                    swap = getattr(deal, 'swap', 'N/A')
                    time_val = getattr(deal, 'time', None)
                    symbol = getattr(deal, 'symbol', 'N/A')
                    volume = getattr(deal, 'volume', 'N/A')
                    deal_type = getattr(deal, 'type', 'N/A')
                    magic = getattr(deal, 'magic', 'N/A')

                    # Convert time to readable datetime
                    if time_val is not None:
                        try:
                            from datetime import datetime, UTC
                            time_dt = datetime.fromtimestamp(time_val, UTC)
                            time_str = time_dt.strftime('%Y-%m-%d %H:%M:%S UTC')
                        except:
                            time_str = str(time_val)
                    else:
                        time_str = 'N/A'

                    # Determine entry type label
                    entry_label = "UNKNOWN"
                    if entry == 0:
                        entry_label = "ENTRY_IN"
                    elif entry == 1:
                        entry_label = "ENTRY_OUT"
                    elif entry == 2:
                        entry_label = "ENTRY_INOUT"
                    elif entry == 3:
                        entry_label = "ENTRY_OUT_BY"

                    logger.info(f"Deal data: ticket={deal_ticket}, position_id={position_id}, entry={entry} ({entry_label}), symbol={symbol}, volume={volume}, type={deal_type}, magic={magic}, profit={profit}, commission={commission}, swap={swap}, time={time_str}")
                    if getattr(deal, "entry", 1) == 1:  # DEAL_ENTRY_OUT
                        profit_val = _safe_float(getattr(deal, "profit", 0.0))
                        commission_val = _safe_float(getattr(deal, "commission", 0.0))
                        swap_val = _safe_float(getattr(deal, "swap", 0.0))
                        close_price = _safe_float(getattr(deal, "price", 0.0))
                        closing_volume = _safe_float(getattr(deal, "volume", 0.0))
                        entry_out_deals.append({
                            "profit": profit_val,
                            "commission": commission_val,
                            "swap": swap_val,
                            "close_price": close_price,
                            "closing_volume": closing_volume,
                            "deal_ticket": deal_ticket,
                            "time": time_str,
                        })
                if entry_out_deals:
                    logger.info(f"Method 1 SUCCESS for ticket {ticket}: found {len(entry_out_deals)} closing deals")
                    return entry_out_deals
                else:
                    logger.info(f"Method 1 found no closing deals for ticket {ticket}")
            else:
                logger.info(f"Method 1 found no deals for ticket {ticket}")
        except Exception as e:
            logger.info(f"Method 1 failed for ticket {ticket}: {e}")

        # Method 2: Skip - orders don't have profit data, only deals do
        logger.info(f"Skipping Method 2 for ticket {ticket} - orders don't contain profit data")

        # Method 3: Try getting position info before it was closed (if available in history)
        try:
            logger.info(f"Trying Method 3 (position existence check) for ticket {ticket}")
            # This is a fallback - MT5 doesn't keep historical position data
            # But we can try to get any available data
            positions = mt5.positions_get(ticket=ticket)
            if positions:
                # Position still exists, not closed
                logger.info(f"Method 3: Position {ticket} still exists, not closed")
                return None
            else:
                logger.info(f"Method 3: Position {ticket} confirmed closed (not in current positions)")
        except Exception as e:
            logger.info(f"Method 3 failed for ticket {ticket}: {e}")

        # If all methods fail, return None - will use zero values
        logger.info(f"All methods failed to get close data for ticket {ticket}")
        return None

    def detect_closed_positions(self) -> List[int]:
        """
        Detect positions that have been closed since last check.

        Returns:
            List of ticket numbers that were closed
        """
        try:
            self._ensure_connection()
        except Exception as conn_error:
            # If connection fails, we can't detect closures
            # Return empty list to avoid breaking the system
            return []

        positions = mt5.positions_get()

        if positions is None:
            code, message = mt5.last_error()
            # Instead of raising an exception, log and return empty list
            # This allows the system to continue running even with MT5 connection issues
            return []

        if self.magic:
            positions = [
                position
                for position in positions
                if getattr(position, "magic", 0) == self.magic
            ]

        # Get current tickets
        current_tickets = {getattr(pos, "ticket", 0) for pos in positions}

        # Find closed positions (were in known_positions but not in current)
        closed_tickets = []
        for ticket in self._known_positions.keys():
            if ticket not in current_tickets:
                closed_tickets.append(ticket)

        # Update known positions
        self._known_positions = {getattr(pos, "ticket", 0): getattr(pos, "volume", 0.0) for pos in positions}

        return closed_tickets
