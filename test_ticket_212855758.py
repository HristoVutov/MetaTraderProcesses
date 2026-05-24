#!/usr/bin/env python3
"""Test script to check ticket 212855758 in MT5."""

import sys
from pathlib import Path
from datetime import datetime, timedelta, UTC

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

import logging

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)s | %(name)s | %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)

logger = logging.getLogger(__name__)

def main():
    """Test ticket 212855758."""
    try:
        # Load environment
        load_env_file()
        config = ServiceConfig.from_env()

        # Connect to MongoDB
        logger.info("Connecting to MongoDB...")
        mongodb_client = MongoDBClient(config.mongodb_server_url)

        # Get the specific account
        account_id = "690e20bb62813ee5c7321280"
        logger.info("Loading account %s from MongoDB...", account_id)
        
        profile_data = mongodb_client.get_profile(account_id)
        if not profile_data:
            logger.error("Failed to load account %s", account_id)
            return False

        # Extract MT5 credentials
        mt5_login_raw = profile_data.get("mt5_login_info", {})
        mt5_settings_raw = profile_data.get("mt5_settings", {})

        login = mt5_login_raw.get("login")
        password = mt5_login_raw.get("password")
        server = mt5_login_raw.get("server")

        logger.info("MT5 settings from MongoDB:")
        logger.info("  magic: %s", mt5_settings_raw.get("magic", 123456))
        logger.info("  volume: %s", mt5_settings_raw.get("volume", 0.01))

        if not all([login, password, server]):
            logger.error("Missing MT5 credentials for account %s", account_id)
            return False

        # Get MT5 path
        mt5_path = Path(config.mt5_terminal_base_name)

        logger.info("Creating MT5 trader for account %s (login: %s)...", account_id, login)

        # Create MT5 trader
        trader = MT5Trader(
            login=int(login),
            password=password,
            server=server,
            path=str(mt5_path),
            volume=float(mt5_settings_raw.get("volume", 0.01)),
            deviation=int(mt5_settings_raw.get("deviation", 20)),
            magic=int(mt5_settings_raw.get("magic", 123456)),
            market_threshold_points=float(mt5_settings_raw.get("market_threshold_points", 5.0)),
            entry_tolerance=float(mt5_settings_raw.get("entry_tolerance", 0.5)),
            market_entry_abs_tolerance=float(mt5_settings_raw.get("market_entry_abs_tolerance", 2.0)),
            better_entry_max_ratio=float(mt5_settings_raw.get("better_entry_max_ratio", 0.5)),
            pending_order_expiration_minutes=mt5_settings_raw.get("pending_order_expiration_minutes", 60),
            trailing_threshold_buffer_points=float(mt5_settings_raw.get("trailing_threshold_buffer_points", 5.0)),
            open_trailing_step=float(mt5_settings_raw.get("open_trailing_step", 10.0)),
            symbol_aliases=mt5_settings_raw.get("symbol_aliases"),
        )

        # Connect to MT5
        logger.info("Connecting to MT5...")
        trader.connect()

        # Test ticket
        test_ticket = 212855758

        # Check if position exists
        logger.info("=" * 80)
        logger.info("Testing ticket %s", test_ticket)
        logger.info("Current magic number configured: %s", trader.magic)
        logger.info("=" * 80)

        exists = trader.position_exists(test_ticket)
        logger.info("Position exists: %s", exists)

        # Try to get position details
        import MetaTrader5 as mt5
        positions = mt5.positions_get(ticket=test_ticket)
        logger.info("positions_get result: %s", positions)

        if positions:
            for pos in positions:
                logger.info("Position details:")
                logger.info("  ticket: %s", getattr(pos, "ticket", "N/A"))
                logger.info("  magic: %s", getattr(pos, "magic", "N/A"))
                logger.info("  symbol: %s", getattr(pos, "symbol", "N/A"))
                logger.info("  volume: %s", getattr(pos, "volume", "N/A"))
                logger.info("  profit: %s", getattr(pos, "profit", "N/A"))

        # Also check all positions without magic filter
        logger.info("-" * 80)
        logger.info("Checking ALL positions (no magic filter)...")
        all_positions = mt5.positions_get()
        if all_positions:
            logger.info("Found %d total positions", len(all_positions))
            for pos in all_positions:
                pos_ticket = getattr(pos, "ticket", 0)
                pos_magic = getattr(pos, "magic", 0)
                if pos_ticket == test_ticket:
                    logger.info("FOUND ticket %s with magic %s!", pos_ticket, pos_magic)
                    logger.info("  symbol: %s", getattr(pos, "symbol", "N/A"))
                    logger.info("  volume: %s", getattr(pos, "volume", "N/A"))
                    logger.info("  profit: %s", getattr(pos, "profit", "N/A"))
        else:
            logger.info("No positions found at all")
        
        # Search in history for different time periods
        for days in [1, 7, 14, 30]:
            logger.info("-" * 80)
            logger.info("Searching last %d days of history...", days)
            time_from = datetime.now(UTC) - timedelta(days=days)
            
            deals = trader.history_deals(time_from, datetime.now(UTC))
            logger.info("Found %d total deals in last %d days", len(deals) if deals else 0, days)
            
            # Look for matching position_id
            matching_deals = []
            for deal in deals:
                deal_position_id = getattr(deal, "position_id", 0)
                if int(deal_position_id) == int(test_ticket):
                    matching_deals.append({
                        "ticket": getattr(deal, "ticket", 0),
                        "position_id": deal_position_id,
                        "entry": getattr(deal, "entry", 0),
                        "profit": getattr(deal, "profit", 0.0),
                        "commission": getattr(deal, "commission", 0.0),
                        "swap": getattr(deal, "swap", 0.0),
                        "time": getattr(deal, "time", 0),
                    })
            
            if matching_deals:
                logger.info("Found %d deals matching position_id %s:", len(matching_deals), test_ticket)
                for deal in matching_deals:
                    logger.info("  %s", deal)
                break
            else:
                logger.info("No deals found with position_id %s in last %d days", test_ticket, days)
        
        # Also search orders
        logger.info("-" * 80)
        logger.info("Searching for orders with position_id %s...", test_ticket)
        orders = mt5.history_orders_get(position=test_ticket)
        if orders:
            logger.info("Found %d orders:", len(orders))
            for order in orders:
                logger.info("  Order: ticket=%s, position_id=%s, type=%s, state=%s",
                           getattr(order, "ticket", "N/A"),
                           getattr(order, "position_id", "N/A"),
                           getattr(order, "type", "N/A"),
                           getattr(order, "state", "N/A"))
        else:
            logger.info("No orders found with position_id %s", test_ticket)
        
        logger.info("=" * 80)
        logger.info("Test completed")
        logger.info("=" * 80)
        
        return True

    except Exception as error:
        logger.exception("Test failed: %s", error)
        return False

if __name__ == "__main__":
    logger.info("Starting ticket test...")
    success = main()
    
    if success:
        logger.info("✅ Test completed!")
        sys.exit(0)
    else:
        logger.error("❌ Test failed!")
        sys.exit(1)

