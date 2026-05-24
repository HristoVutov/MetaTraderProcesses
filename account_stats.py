"""Account statistics collection and reporting to MongoDB.

This module handles:
- Fetching account statistics from MT5
- Updating MongoDB with account stats
- Refreshing MT5 settings from MongoDB
"""

import asyncio
import logging
from typing import Any, Dict, List, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    try:
        from MetaTraderProcesses.mt5.trader import MT5Trader
    except ModuleNotFoundError:
        from mt5.trader import MT5Trader

logger = logging.getLogger(__name__)


def _safe_float(value: Any) -> float:
    """Convert value to float, return 0 if None or invalid."""
    try:
        return float(value) if value is not None else 0.0
    except (TypeError, ValueError):
        return 0.0


async def check_and_refresh_settings(
    account_id: str,
    trader: "MT5Trader",
    mongodb_client: Any,
    loop: Optional[asyncio.AbstractEventLoop] = None
) -> tuple[List[str], Optional[str]]:
    """Check if settings need to be refreshed and update trader if needed.

    This checks the mt5_settings.refreshSettings field in MongoDB.
    If true, it reloads all MT5 settings and reconnects if needed.
    Also checks if account state has changed to "Inactive".

    Args:
        account_id: Account ID
        trader: MT5Trader instance to update
        mongodb_client: MongoDB client instance
        loop: Event loop for async operations (optional, will use current loop if not provided)

    Returns:
        Tuple of (list of changes made, new_state if changed to Inactive else None)
    """
    if loop is None:
        loop = asyncio.get_running_loop()

    try:
        # Fetch latest profile from MongoDB
        profile_data = await loop.run_in_executor(None, mongodb_client.get_profile, account_id)

        if not profile_data:
            logger.warning("Failed to fetch profile for account %s from MongoDB", account_id)
            return ([], None)

        # Check account state - if Inactive, signal to stop terminal
        account_state = profile_data.get("state", "Active")
        if account_state == "Inactive":
            logger.info("Account %s state is Inactive - signaling to stop terminal", account_id)
            return ([], "Inactive")

        # Check if refreshSettings is true
        mt5_settings_raw = profile_data.get("mt5_settings", {})
        refresh_settings = mt5_settings_raw.get("refreshSettings", False)

        if not refresh_settings:
            # No refresh needed
            return ([], None)

        logger.info("Refresh settings requested account=%s", account_id)

        # Extract MT5 settings from profile data
        mt5_login_raw = profile_data.get("mt5_login_info", {})
        mt5_settings_raw = profile_data.get("mt5_settings", {})

        if not mt5_login_raw and not mt5_settings_raw:
            logger.warning("No MT5 settings found in profile for account %s", account_id)
            return ([], None)

        # Track changes for logging
        changes: List[str] = []

        # Helper function to check and log changes
        def check_change(name: str, old_value, new_value) -> bool:
            if old_value != new_value:
                changes.append(f"{name}:{old_value}->{new_value}")
                return True
            return False

        # Check trading settings changes
        check_change("volume", trader.volume, float(mt5_settings_raw.get("volume", 0.01)))
        check_change("deviation", trader.deviation, int(mt5_settings_raw.get("deviation", 20)))
        check_change("magic", trader.magic, int(mt5_settings_raw.get("magic", 123456)))
        check_change("market_threshold_points", trader.market_threshold_points, float(mt5_settings_raw.get("market_threshold_points", 5.0)))
        check_change("entry_tolerance", trader.entry_tolerance, float(mt5_settings_raw.get("entry_tolerance", 0.5)))
        check_change("market_entry_abs_tolerance", trader.market_entry_abs_tolerance, float(mt5_settings_raw.get("market_entry_abs_tolerance", 2.0)))
        check_change("better_entry_max_ratio", trader.better_entry_max_ratio, float(mt5_settings_raw.get("better_entry_max_ratio", 0.5)))
        check_change("pending_order_expiration_minutes", trader.pending_order_expiration_minutes, mt5_settings_raw.get("pending_order_expiration_minutes", 60))
        check_change("trailing_threshold_buffer_points", trader.trailing_threshold_buffer_points, float(mt5_settings_raw.get("trailing_threshold_buffer_points", 5.0)))
        check_change("open_trailing_step", trader.open_trailing_step, float(mt5_settings_raw.get("open_trailing_step", 10.0)))

        # Update all MT5 settings
        trader.volume = float(mt5_settings_raw.get("volume", 0.01))
        trader.deviation = int(mt5_settings_raw.get("deviation", 20))
        trader.magic = int(mt5_settings_raw.get("magic", 123456))
        trader.market_threshold_points = float(mt5_settings_raw.get("market_threshold_points", 5.0))
        trader.entry_tolerance = float(mt5_settings_raw.get("entry_tolerance", 0.5))
        trader.market_entry_abs_tolerance = float(mt5_settings_raw.get("market_entry_abs_tolerance", 2.0))
        trader.better_entry_max_ratio = float(mt5_settings_raw.get("better_entry_max_ratio", 0.5))
        trader.pending_order_expiration_minutes = mt5_settings_raw.get("pending_order_expiration_minutes", 60)
        trader.trailing_threshold_buffer_points = float(mt5_settings_raw.get("trailing_threshold_buffer_points", 5.0))
        trader.open_trailing_step = float(mt5_settings_raw.get("open_trailing_step", 10.0))
        # Recalculate open_trailing_offset when open_trailing_step changes
        trader.open_trailing_offset = (
            trader.open_trailing_step / 2 if trader.open_trailing_step > 0 else 0.0
        )

        if changes:
            logger.info("Updated MT5 settings account=%s changes=%s", account_id, "; ".join(changes))

        # Check if login credentials changed (requires reconnection)
        login_changed = False
        if mt5_login_raw:
            new_login = int(mt5_login_raw.get("login", 0))
            new_password = str(mt5_login_raw.get("password", ""))
            new_server = mt5_login_raw.get("server")

            if new_login != trader.login or new_password != trader.password or new_server != trader.server:
                login_changed = True
                trader.login = new_login
                trader.password = new_password
                trader.server = new_server
                logger.info("MT5 credentials changed account=%s reconnecting...", account_id)

        # Reconnect if login changed
        if login_changed:
            await loop.run_in_executor(None, trader.connect)
            logger.info("Reconnected to MT5 with new credentials account=%s", account_id)

        return (changes, None)

    except Exception as error:
        logger.exception("Failed to refresh settings for account %s: %s", account_id, error)
        return ([], None)


async def update_account_stats(
    account_id: str,
    trader: "MT5Trader",
    mongodb_client: Any,
    loop: Optional[asyncio.AbstractEventLoop] = None
) -> tuple[Optional[Dict[str, float]], Optional[str]]:
    """
    Fetch account info from MT5 and update MongoDB server.

    This function:
    - Fetches account statistics from MT5
    - Updates MongoDB with the stats
    - Checks and refreshes settings if needed
    - Detects automatically closed positions
    - Checks if account state changed to Inactive

    Args:
        account_id: Account ID
        trader: MT5Trader instance
        mongodb_client: MongoDB client instance
        loop: Event loop for async operations (optional, will use current loop if not provided)

    Returns:
        Tuple of (dictionary of stats if successful or None, state if "Inactive" else None)
    """
    if loop is None:
        loop = asyncio.get_running_loop()

    try:
        # Check and refresh settings if needed (before updating stats)
        changes, account_state = await check_and_refresh_settings(account_id, trader, mongodb_client, loop)

        # If account is Inactive, return early to signal the caller
        if account_state == "Inactive":
            return (None, "Inactive")

        # Brief sync delay before detecting closed positions
        await asyncio.sleep(1.0)

        # Detect closed positions
        try:
            closed_tickets = await loop.run_in_executor(None, trader.detect_closed_positions)
            if closed_tickets:
                logger.info("Detected %d closed positions for account %s: %s", len(closed_tickets), account_id, closed_tickets)
            else:
                logger.debug("No closed positions detected for account %s", account_id)
        except Exception as detect_error:
            logger.warning("Failed to detect closed positions for account %s: %s", account_id, detect_error)
            closed_tickets = []

        # Handle closed positions
        for ticket in closed_tickets:
            logger.info("Detected automatic close of position ticket=%s account=%s", ticket, account_id)

            # Log account history for debugging
            try:
                trader.log_account_history(days_back=1)
            except Exception as log_error:
                logger.warning("Failed to log account history: %s", log_error)

            # Also log MT5 positions for comparison
            try:
                positions = trader.list_open_positions()
                logger.info("Current MT5 positions for account %s: %d positions", account_id, len(positions))
                for pos in positions[:3]:  # Show first 3 positions
                    logger.info("  MT5 Position: ticket=%s, symbol=%s, volume=%.2f, profit=%.2f",
                               getattr(pos, 'ticket', 'N/A'),
                               getattr(pos, 'symbol', 'N/A'),
                               getattr(pos, 'volume', 0.0),
                               getattr(pos, 'profit', 0.0))
                if len(positions) > 3:
                    logger.info("  ... and %d more MT5 positions", len(positions) - 3)
            except Exception as pos_error:
                logger.debug("Failed to log MT5 positions: %s", pos_error)

            # Enhanced trade_id lookup
            try:
                open_trades = await loop.run_in_executor(None, mongodb_client.get_open_trades, account_id)
                trade_id = None
                for trade in open_trades:
                    if trade.get("ticket") == ticket:
                        trade_id = trade.get("_id") or trade.get("id")
                        break
                if not trade_id:
                    logger.warning("Could not find trade_id for ticket %s, but proceeding with close", ticket)
            except Exception as lookup_error:
                logger.warning("Error finding trade_id for ticket %s: %s", ticket, lookup_error)
                trade_id = None

            # Get deal information for profit/commission/swap details
            try:
                # Get the trade data
                open_trades = await loop.run_in_executor(None, mongodb_client.get_open_trades, account_id)
                trade = next((t for t in open_trades if t.get("ticket") == ticket), None)
                if not trade:
                    logger.warning("Could not find trade for ticket %s, skipping close", ticket)
                    continue

                partial_closes = trade.get('payload', {}).get('partial_closes', [])

                # Try the new method to get closed position data
                close_data_list = await loop.run_in_executor(None, trader.get_closed_position_profit, ticket)

                if close_data_list:
                    for close_data in close_data_list:
                        item_time = close_data['time']
                        if not any(pc.get('time') == item_time for pc in partial_closes):
                            profit = close_data["profit"]
                            commission = close_data["commission"]
                            swap = close_data["swap"]
                            close_price = close_data.get("close_price", 0.0)
                            closing_volume = close_data.get("closing_volume", 0.0)

                            # Send close trade request to MongoDB
                            await loop.run_in_executor(
                                None,
                                mongodb_client.close_trade,
                                ticket,
                                profit,
                                commission,
                                swap,
                                close_price,
                                closing_volume,
                                account_id,
                                None  # account_object_id will be fetched internally
                            )
                            logger.info("Closed partial trade ticket=%s account=%s profit=%.2f commission=%.2f swap=%.2f volume=%.2f",
                                       ticket, account_id, profit, commission, swap, closing_volume)
                        else:
                            logger.debug("Partial close already recorded for ticket=%s time=%s", ticket, item_time)
                else:
                    logger.warning("Could not find close data for ticket=%s account=%s, skipping close to avoid incorrect data", ticket, account_id)
                    # Skip closing the trade instead of using zero values
                    continue

            except Exception as update_error:
                logger.warning("Failed to close trade ticket=%s account=%s: %s",
                              ticket, account_id, update_error)

        # Fetch account info from MT5 in executor to avoid blocking
        try:
            account_info = await loop.run_in_executor(None, trader.account_info)
        except Exception as account_error:
            logger.warning("Failed to fetch account info for %s: %s", account_id, account_error)
            account_info = None

        if account_info is None:
            logger.warning("Failed to fetch account info for %s", account_id)
            return (None, None)

        # Extract statistics from account_info
        stats = {
            "balance": _safe_float(getattr(account_info, "balance", None)),
            "equity": _safe_float(getattr(account_info, "equity", None)),
            "margin": _safe_float(getattr(account_info, "margin", None)),
            "free_margin": _safe_float(getattr(account_info, "margin_free", None)),
            "margin_level": _safe_float(getattr(account_info, "margin_level", None)),
        }

        # Update MongoDB via the client (stats only, no status update)
        await loop.run_in_executor(
            None,
            mongodb_client.update_account_stats,
            account_id,
            stats
        )

        logger.debug(
            "Account stats updated account=%s balance=%.2f equity=%.2f margin=%.2f free_margin=%.2f margin_level=%.2f",
            account_id,
            stats["balance"],
            stats["equity"],
            stats["margin"],
            stats["free_margin"],
            stats["margin_level"],
        )

        return (stats, None)

    except Exception as error:
        logger.exception("Failed to update account stats for %s: %s", account_id, error)

        # Report error to backend
        try:
            await loop.run_in_executor(
                None,
                mongodb_client.report_error,
                account_id,
                str(error),
                "ACCOUNT_STATS_UPDATE_FAILED"
            )
        except Exception as report_error:
            logger.warning("Failed to report error for account %s: %s", account_id, report_error)

        return (None, None)


async def reconcile_open_trades(
    account_id: str,
    trader: "MT5Trader",
    mongodb_client: Any,
    loop: Optional[asyncio.AbstractEventLoop] = None
) -> None:
    """
    Reconcile open trades between MT5 and MongoDB at startup.

    This function:
    - Fetches open trades from MongoDB
    - Compares with current MT5 positions
    - Logs discrepancies and handles reconciliation
    - Marks trades as open in MongoDB if they exist in MT5 but not in DB

    Args:
        account_id: Account ID
        trader: MT5Trader instance
        mongodb_client: MongoDB client instance
        loop: Event loop for async operations (optional, will use current loop if not provided)
    """
    if loop is None:
        loop = asyncio.get_running_loop()

    try:
        logger.info("Starting trade reconciliation for account %s", account_id)

        # Get open trades from MongoDB
        mongodb_trades = await loop.run_in_executor(None, mongodb_client.get_open_trades, account_id)

        if mongodb_trades is None:
            logger.warning("Failed to fetch open trades from MongoDB for account %s", account_id)
            return

        # Log open trades for debugging
        logger.info("Account %s: Open trades in MongoDB (%d total):", account_id, len(mongodb_trades))
        for i, trade in enumerate(mongodb_trades[:3]):  # Show first 3 trades with full details
            logger.info("  Trade %d: %s", i+1, trade)
        if len(mongodb_trades) > 3:
            logger.info("  ... and %d more trades", len(mongodb_trades) - 3)

        # Only check MT5 if there are open trades in MongoDB
        if mongodb_trades:
            # Log MT5 account history at startup for debugging
            try:
                trader.log_account_history(days_back=1)
            except Exception as history_error:
                logger.warning("Failed to log MT5 account history at startup: %s", history_error)

            # Get current MT5 positions
            mt5_positions = await loop.run_in_executor(None, trader.list_open_positions)
        else:
            logger.info("Account %s: Skipping MT5 checks - no open trades in MongoDB", account_id)
            mt5_positions = []

        # Create lookup dictionaries
        mongodb_tickets = {trade.get("ticket"): trade for trade in mongodb_trades if trade.get("ticket")}
        mt5_tickets = {getattr(pos, "ticket", 0): pos for pos in mt5_positions}

        logger.info("Account %s: Found %d open trades in MongoDB, %d positions in MT5",
                   account_id, len(mongodb_trades), len(mt5_positions))

        # Check if we need deal history for reconciliation
        trades_needing_check = [ticket for ticket in mongodb_tickets.keys() if ticket not in mt5_tickets]
        deals_by_position = {}

        if trades_needing_check:
            # Fetch all deal history once for efficient reconciliation
            logger.info("Account %s: Fetching deal history for %d trades needing reconciliation...",
                       account_id, len(trades_needing_check))
            from datetime import datetime, timedelta, timezone
            time_from = datetime.now(timezone.utc) - timedelta(days=7)
            time_to = datetime.now(timezone.utc) + timedelta(hours=6)
            all_deals = await loop.run_in_executor(None, trader.history_deals, time_from, time_to)

            # Create lookup dictionary of deals by position_id
            for deal in all_deals:
                pos_id = getattr(deal, "position_id", 0)
                if pos_id not in deals_by_position:
                    deals_by_position[pos_id] = []
                deals_by_position[pos_id].append(deal)

            logger.info("Account %s: Loaded %d deals for %d positions", account_id, len(all_deals), len(deals_by_position))
        else:
            logger.info("Account %s: No trades need reconciliation - skipping deal history fetch", account_id)

        closed_count = 0

        # Check for trades that exist in MongoDB but not in MT5 (might be closed)
        for ticket, trade in mongodb_tickets.items():
            if ticket not in mt5_tickets:
                logger.warning("Account %s: Trade ticket %s exists in MongoDB but not in MT5 - checking if closed",
                             account_id, ticket)
                logger.debug("Trade details: %s", trade)

                # First, verify the position truly doesn't exist in MT5
                try:
                    # Log which MT5 account we're checking
                    logger.info("Account %s: Checking if ticket %s exists in MT5 (login=%s)...",
                               account_id, ticket, trader.login)

                    position_exists = await loop.run_in_executor(None, trader.position_exists, ticket)
                    logger.info("Account %s: Position existence check for ticket %s: %s",
                               account_id, ticket, "EXISTS" if position_exists else "NOT FOUND")

                    if position_exists:
                        # Position exists - check if it has a different magic number
                        position_magic = await loop.run_in_executor(None, trader.get_position_magic, ticket)
                        logger.info("Account %s: Position ticket %s still exists in MT5 (login=%s) with magic=%s (configured magic=%s) - skipping",
                                   account_id, ticket, trader.login, position_magic, trader.magic)
                        continue
                except Exception as exists_error:
                    logger.warning("Account %s: Error checking if position %s exists: %s",
                                 account_id, ticket, exists_error)
                    # Continue to check deal history anyway

                # Position confirmed not to exist - check if it was closed by using get_closed_position_profit
                try:
                    # Get the trade data
                    trade = next((t for t in mongodb_trades if t.get("ticket") == ticket), None)
                    if not trade:
                        logger.warning("Account %s: Could not find trade for ticket %s, skipping close", account_id, ticket)
                        continue

                    partial_closes = trade.get('payload', {}).get('partial_closes', [])

                    # Use pre-fetched deals instead of individual API call
                    position_deals = deals_by_position.get(ticket, [])
                    close_data_list = []

                    for deal in position_deals:
                        deal_ticket = getattr(deal, 'ticket', 'N/A')
                        entry = getattr(deal, 'entry', 'N/A')

                        # Only process DEAL_ENTRY_OUT (closing deals)
                        if getattr(deal, "entry", 1) == 1:  # DEAL_ENTRY_OUT
                            profit_val = _safe_float(getattr(deal, "profit", 0.0))
                            commission_val = _safe_float(getattr(deal, "commission", 0.0))
                            swap_val = _safe_float(getattr(deal, "swap", 0.0))
                            close_price = _safe_float(getattr(deal, "price", 0.0))
                            closing_volume = _safe_float(getattr(deal, "volume", 0.0))
                            deal_time = getattr(deal, "time", None)

                            close_data_list.append({
                                "profit": profit_val,
                                "commission": commission_val,
                                "swap": swap_val,
                                "close_price": close_price,
                                "closing_volume": closing_volume,
                                "deal_ticket": deal_ticket,
                                "time": deal_time,
                            })

                    if close_data_list:
                        for close_data in close_data_list:
                            item_time = close_data['time']
                            if not any(pc.get('time') == item_time for pc in partial_closes):
                                # Position was closed - send close trade request
                                profit = close_data["profit"]
                                commission = close_data["commission"]
                                swap = close_data["swap"]
                                close_price = close_data.get("close_price", 0.0)
                                closing_volume = close_data.get("closing_volume", 0.0)

                                await loop.run_in_executor(
                                    None,
                                    mongodb_client.close_trade,
                                    ticket,
                                    profit,
                                    commission,
                                    swap,
                                    close_price,
                                    closing_volume,
                                    account_id,
                                    None  # account_object_id will be fetched internally
                                )
                                logger.info("Closed partial trade ticket=%s account=%s profit=%.2f commission=%.2f swap=%.2f volume=%.2f (from reconciliation)",
                                           ticket, account_id, profit, commission, swap, closing_volume)
                                closed_count += 1
                            else:
                                logger.debug("Partial close already recorded for ticket=%s time=%s", ticket, item_time)
                    else:
                        logger.warning("Account %s: Could not find close data for ticket %s - skipping close to avoid incorrect data",
                                       account_id, ticket)
                        # Skip closing the trade instead of using zero values
                        continue

                except Exception as close_check_error:
                    logger.warning("Account %s: Error checking if trade %s was closed: %s",
                                 account_id, ticket, close_check_error)

        if closed_count > 0:
            logger.info("Account %s: Closed %d out of %d trades during reconciliation",
                       account_id, closed_count, len(mongodb_trades))
        else:
            logger.info("Account %s: No trades were closed during reconciliation (%d trades checked)",
                       account_id, len(mongodb_trades))

        logger.info("Completed trade reconciliation for account %s", account_id)

    except Exception as error:
        logger.exception("Failed to reconcile trades for account %s: %s", account_id, error)


__all__ = [
    "update_account_stats",
    "check_and_refresh_settings",
    "reconcile_open_trades",
]
