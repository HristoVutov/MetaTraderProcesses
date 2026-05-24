#!/usr/bin/env python3
"""Script to close all open trades across all accounts."""

import asyncio
import logging
import sys
from pathlib import Path

# Add the current directory to Python path for imports
sys.path.insert(0, str(Path(__file__).parent))

try:
    from mt5.trader import MT5Trader
    from config import ServiceConfig, load_env_file
    from storage.mongodb_client import MongoDBClient
except ImportError as e:
    print(f"Import error: {e}")
    print("Make sure you're running this from the MetaTraderProcesses directory")
    sys.exit(1)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)s | %(name)s | %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)

logger = logging.getLogger(__name__)

async def close_all_trades():
    """Close all open trades across all accounts."""
    try:
        # Load environment
        load_env_file()
        config = ServiceConfig.from_env()

        # Connect to MongoDB
        logger.info("Connecting to MongoDB...")
        mongodb_client = MongoDBClient(config.mongodb_server_url)

        # Load trading accounts from MongoDB
        logger.info("Loading trading accounts from MongoDB...")
        profiles = mongodb_client.list_profiles()

        if not profiles:
            logger.warning("No trading accounts found in MongoDB")
            return

        logger.info("Found %d trading account(s)", len(profiles))

        total_closed = 0
        total_failed = 0

        # Process each account
        for profile in profiles:
            # Try 'id' first, fall back to '_id' (MongoDB default)
            account_id = profile.get("id") or profile.get("_id")
            if not account_id:
                logger.warning("Skipping profile without ID: %s", profile)
                continue

            # Check if account is enabled
            enabled = profile.get("enabled", True)
            if not enabled:
                logger.info("Skipping disabled account: %s", account_id)
                continue

            try:
                # Extract MT5 login info
                mt5_login_info = profile.get("mt5_login_info", {})
                mt5_settings = profile.get("mt5_settings", {})

                login = mt5_login_info.get("login")
                password = mt5_login_info.get("password")
                server = mt5_login_info.get("server")

                if not login or not password:
                    logger.warning("Skipping account %s: missing MT5 credentials", account_id)
                    continue

                # Get the assigned MT5 path for this account
                from mt5_manager import get_assigned_path
                mt5_path = get_assigned_path(account_id)

                if not mt5_path:
                    logger.warning("No MT5 terminal assigned for account %s, skipping", account_id)
                    continue

                # Create MT5 trader
                trader = MT5Trader(
                    login=int(login),
                    password=password,
                    server=server,
                    path=str(mt5_path),
                    volume=float(mt5_settings.get("volume", 0.01)),
                    deviation=int(mt5_settings.get("deviation", 20)),
                    magic=int(mt5_settings.get("magic", 123456)),
                    market_threshold_points=float(mt5_settings.get("market_threshold_points", 5.0)),
                    entry_tolerance=float(mt5_settings.get("entry_tolerance", 0.5)),
                    market_entry_abs_tolerance=float(mt5_settings.get("market_entry_abs_tolerance", 2.0)),
                    better_entry_max_ratio=float(mt5_settings.get("better_entry_max_ratio", 0.5)),
                    pending_order_expiration_minutes=mt5_settings.get("pending_order_expiration_minutes", 60),
                    trailing_threshold_buffer_points=float(mt5_settings.get("trailing_threshold_buffer_points", 5.0)),
                    open_trailing_step=float(mt5_settings.get("open_trailing_step", 10.0)),
                    symbol_aliases=mt5_settings.get("symbol_aliases"),
                )

                # Connect to MT5
                logger.info("Connecting to MT5 for account %s (login: %s)...", account_id, login)
                trader.connect()

                # Get open positions
                positions = trader.list_open_positions()
                logger.info("Account %s: Found %d open positions", account_id, len(positions))

                # Close all positions
                account_closed = 0
                account_failed = 0

                for position in positions:
                    ticket = getattr(position, 'ticket', 0)
                    symbol = getattr(position, 'symbol', 'N/A')
                    volume = getattr(position, 'volume', 0.0)
                    profit = getattr(position, 'profit', 0.0)

                    try:
                        logger.info("Closing position: ticket=%s, symbol=%s, volume=%.2f, profit=%.2f",
                                  ticket, symbol, volume, profit)

                        # Close the position
                        position_data, result, close_profit = trader.close_position(ticket)

                        logger.info("Successfully closed position ticket=%s, profit=%.2f",
                                  ticket, close_profit)
                        account_closed += 1
                        total_closed += 1

                    except Exception as close_error:
                        logger.error("Failed to close position ticket=%s: %s", ticket, close_error)
                        account_failed += 1
                        total_failed += 1

                logger.info("Account %s: Closed %d positions, %d failed",
                          account_id, account_closed, account_failed)

            except Exception as account_error:
                logger.exception("Failed to process account %s: %s", account_id, account_error)
                total_failed += 1

        logger.info("=== SUMMARY ===")
        logger.info("Total positions closed: %d", total_closed)
        logger.info("Total positions failed: %d", total_failed)

        if total_closed > 0:
            logger.info("✅ Successfully closed %d open trades", total_closed)
        else:
            logger.info("ℹ️  No open trades found to close")

        if total_failed > 0:
            logger.warning("❌ Failed to close %d positions", total_failed)

    except Exception as e:
        logger.exception(f"Script failed: {e}")
        return False

    return True

if __name__ == "__main__":
    logger.info("Starting close all trades script...")

    success = asyncio.run(close_all_trades())

    if success:
        logger.info("✅ Close all trades script completed!")
        sys.exit(0)
    else:
        logger.error("❌ Close all trades script failed!")
        sys.exit(1)